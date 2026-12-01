import { useCallback, useEffect, useMemo, useState } from 'react'
import BrandMark from '../components/BrandMark.jsx'
import { apiBlobRequest, apiRequest } from '../services/api.js'

const money = (minor) => new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN', maximumFractionDigits: 2 }).format(Number(minor || 0) / 100)
const localDate = (value) => value ? new Date(value).toLocaleString() : '—'
const editableTiers = (tiers = []) => tiers.map(({ min_credits, max_credits, unit_price_minor }) => ({ min_credits: String(min_credits), max_credits: max_credits == null ? '' : String(max_credits), unit_price_naira: String(Number(unit_price_minor) / 100) }))

function toMinor(value) {
  const amount = Number(value)
  return Number.isFinite(amount) ? Math.round(amount * 100) : 0
}

export default function PlatformCreditPricingPage({ navigate }) {
  const [data, setData] = useState({ tiers: [], schools: [], eligibilities: [], sessions: [], audit_events: [] })
  const [tiers, setTiers] = useState([])
  const [discount, setDiscount] = useState('3')
  const [configReason, setConfigReason] = useState('')
  const [school, setSchool] = useState('')
  const [category, setCategory] = useState('grandfathered')
  const [approvalReason, setApprovalReason] = useState('')
  const [expiry, setExpiry] = useState('')
  const [revokeReason, setRevokeReason] = useState({})
  const [filters, setFilters] = useState({ school: '', academic_session: '', purchase_type: '', date_from: '', date_to: '' })
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(true)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  const loadSettings = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await apiRequest('platform/billing/pricing/')
      setData(result)
      setTiers(editableTiers(result.tiers))
      setDiscount(String((Number(result.full_session_discount_basis_points || 0) / 100).toFixed(2)).replace(/\.00$/, ''))
      setSchool((current) => current || String(result.schools?.[0]?.id || ''))
    } catch (requestError) {
      setError(requestError.message || 'Credit pricing settings could not be loaded.')
    } finally {
      setLoading(false)
    }
  }, [])

  const loadReport = useCallback(async () => {
    setError('')
    try {
      const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
      const queryString = query.toString()
      setReport(await apiRequest(`platform/billing/pricing/report/${queryString ? `?${queryString}` : ''}`))
    } catch (requestError) {
      setError(requestError.message || 'The pricing report could not be loaded.')
    }
  }, [filters])

  useEffect(() => { loadSettings() }, [loadSettings])
  useEffect(() => { loadReport() }, [loadReport])

  const activeSpecialApprovals = useMemo(() => (data.eligibilities || []).filter((item) => item.is_active).length, [data.eligibilities])
  const selectedSchool = useMemo(() => (data.schools || []).find((item) => String(item.id) === String(school)), [data.schools, school])
  const grandfatheredLimitReached = Number(data.grandfathered_slots_used || 0) >= Number(data.grandfathered_school_limit || 2)

  async function savePricing(event) {
    event.preventDefault()
    setWorking(true); setError(''); setSuccess('')
    try {
      const body = {
        full_session_discount_basis_points: Math.round(Number(discount || 0) * 100),
        tiers: tiers.map((row) => ({ min_credits: Number(row.min_credits), max_credits: row.max_credits === '' ? null : Number(row.max_credits), unit_price_minor: toMinor(row.unit_price_naira) })),
        reason: configReason.trim(),
      }
      await apiRequest('platform/billing/pricing/', { method: 'PATCH', body })
      setConfigReason('')
      setSuccess('Credit prices saved. Existing purchases keep their original price snapshots.')
      await Promise.all([loadSettings(), loadReport()])
    } catch (requestError) {
      setError(requestError.message || 'Credit prices could not be saved.')
    } finally { setWorking(false) }
  }

  async function approveSchool(event) {
    event.preventDefault()
    setWorking(true); setError(''); setSuccess('')
    try {
      const body = { school: Number(school), category, reason: approvalReason.trim() }
      if (category === 'early_school' && expiry) body.expires_at = new Date(expiry).toISOString()
      await apiRequest('platform/billing/pricing/eligibility/', { method: 'POST', body })
      setApprovalReason(''); setExpiry('')
      setSuccess('Special pricing approval recorded with an audit entry.')
      await loadSettings()
    } catch (requestError) {
      setError(requestError.message || 'The school approval could not be saved.')
    } finally { setWorking(false) }
  }

  async function revokeApproval(item) {
    const reason = (revokeReason[item.id] || '').trim()
    if (!reason) { setError('Enter a reason before revoking a special pricing approval.'); return }
    setWorking(true); setError(''); setSuccess('')
    try {
      await apiRequest(`platform/billing/pricing/eligibility/${item.id}/revoke/`, { method: 'POST', body: { reason } })
      setRevokeReason((current) => ({ ...current, [item.id]: '' }))
      setSuccess(`Special pricing for ${item.school_name} was revoked and recorded.`)
      await loadSettings()
    } catch (requestError) {
      setError(requestError.message || 'The approval could not be revoked.')
    } finally { setWorking(false) }
  }

  async function exportReport() {
    setWorking(true); setError('')
    try {
      const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
      const queryString = query.toString()
      const file = await apiBlobRequest(`platform/billing/pricing/export/${queryString ? `?${queryString}` : ''}`)
      const url = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = url; link.download = 'edustacked-credit-purchases.csv'; link.click()
      URL.revokeObjectURL(url)
    } catch (requestError) {
      setError(requestError.message || 'The CSV export could not be downloaded.')
    } finally { setWorking(false) }
  }

  function updateTier(index, key, value) {
    setTiers((rows) => rows.map((row, rowIndex) => rowIndex === index ? { ...row, [key]: value } : row))
  }

  return <main className="platform-page"><header className="app-topbar"><BrandMark navigate={navigate} /><div className="platform-header"><span>PLATFORM ADMINISTRATION</span><button className="text-button" onClick={() => navigate('/platform')}>Back to platform</button></div></header>
    <section className="platform-content platform-credit-content">
      <p className="eyebrow">PLATFORM OWNER · BILLING</p><h1>Report-card credit pricing</h1>
      <p className="auth-intro">Set the server-side rates schools see at checkout, approve documented special rates, and review purchase activity.</p>
      {error && <p className="form-error" role="alert">{error}</p>}{success && <p className="form-success" role="status">{success}</p>}

      <section className="platform-user-section platform-credit-history-warning"><div><p className="panel-kicker">GRANDFATHERED OFFER</p><h2>Two school places</h2><p>Approve at most two schools with no more than 100 active students each. The ₦100 per-credit rate applies to that school’s first successful termly purchase only. A pending checkout reserves the benefit; provider confirmation consumes it. Full-session purchases and later purchases use the standard volume pricing. Revoke an approval before checkout if a place needs to be reassigned.</p></div><div className="platform-credit-warning-metrics"><span>{data.grandfathered_slots_used || 0} of {data.grandfathered_school_limit || 2} places assigned</span><strong>{activeSpecialApprovals} active special approval{activeSpecialApprovals === 1 ? '' : 's'}</strong></div></section>

      <section className="platform-user-section"><div className="platform-user-heading"><div><p className="panel-kicker">STANDARD PRICES</p><h2>Volume tiers and full-session discount</h2></div><span>Prices entered in naira</span></div>
        <form onSubmit={savePricing}>
          <div className="platform-credit-tier-list">{tiers.map((row, index) => <div className="platform-credit-tier" key={`${index}-${row.min_credits}`}><label>Minimum credits<input type="number" min="1" required value={row.min_credits} onChange={(event) => updateTier(index, 'min_credits', event.target.value)} /></label><label>Maximum credits<input type="number" min="1" placeholder={index === tiers.length - 1 ? 'No limit' : ''} disabled={index === tiers.length - 1} value={row.max_credits} onChange={(event) => updateTier(index, 'max_credits', event.target.value)} /></label><label>Price per credit (₦)<input type="number" min="0.01" step="0.01" required value={row.unit_price_naira} onChange={(event) => updateTier(index, 'unit_price_naira', event.target.value)} /></label></div>)}</div>
          <div className="platform-credit-config-bottom"><label>Full-session discount (%)<input type="number" min="0" max="100" step="0.01" value={discount} onChange={(event) => setDiscount(event.target.value)} /><small>Applies only to standard pricing when a session has three terms and credits cover all active students.</small></label><label>Reason for this change<textarea rows="2" maxLength="1000" required placeholder="Record why this pricing is being changed" value={configReason} onChange={(event) => setConfigReason(event.target.value)} /></label><button className="primary-button" disabled={working || loading}>{working ? 'Saving…' : 'Save credit pricing'}</button></div>
        </form>
      </section>

      <section className="platform-user-section"><div className="platform-user-heading"><div><p className="panel-kicker">SCHOOL-SPECIFIC APPROVAL</p><h2>Grandfathered or early-school rate</h2></div><span>Approval and reason are audited</span></div>
        <form className="platform-credit-approval-form" onSubmit={approveSchool}><label>School<select required value={school} onChange={(event) => setSchool(event.target.value)}><option value="">Select a school</option>{(data.schools || []).map((item) => <option key={item.id} value={item.id}>{item.name} · registered {item.created_at ? new Date(item.created_at).toLocaleDateString() : 'date unknown'} · {item.current_student_count} active/admitted</option>)}</select></label><label>Rate type<select value={category} onChange={(event) => setCategory(event.target.value)}><option value="grandfathered">Grandfathered · ₦100 per credit, first paid term</option><option value="early_school">Early-school · ₦275, first term once</option></select></label>{category === 'early_school' && <label>Approval expiry<input type="datetime-local" required value={expiry} onChange={(event) => setExpiry(event.target.value)} /></label>}<label className="platform-credit-reason">Evidence and approval reason<textarea rows="3" maxLength="1000" required placeholder="Name the agreement or approval, evidence checked, and approving owner" value={approvalReason} onChange={(event) => setApprovalReason(event.target.value)} /></label><button className="primary-button" disabled={working || loading || !school || category === 'grandfathered' && (grandfatheredLimitReached || Number(selectedSchool?.current_student_count || 0) > Number(data.grandfathered_student_limit || 100))}>{working ? 'Saving…' : 'Approve special rate'}</button>{category === 'grandfathered' && <small>{grandfatheredLimitReached ? 'Both grandfathered places are assigned.' : selectedSchool && selectedSchool.current_student_count > (data.grandfathered_student_limit || 100) ? 'This school is above the 100-student limit.' : 'This school must have no more than 100 active students. An unused approval place can be reassigned before checkout starts.'}</small>}</form>
        <div className="platform-credit-eligibilities">{(data.eligibilities || []).map((item) => <article key={item.id}><div><strong>{item.school_name} · {item.category.replaceAll('_', ' ')}</strong><span>{item.status} · approved by {item.approved_by_name} · {localDate(item.approved_at)}</span><small>{item.reason}{item.expires_at ? ` · expires ${localDate(item.expires_at)}` : ''}{item.consumed_at ? ` · used ${localDate(item.consumed_at)}` : ''}</small></div>{item.is_active && <div className="platform-credit-revoke"><textarea rows="2" maxLength="1000" placeholder="Reason to revoke" value={revokeReason[item.id] || ''} onChange={(event) => setRevokeReason((current) => ({ ...current, [item.id]: event.target.value }))} /><button className="secondary-button" disabled={working} onClick={() => revokeApproval(item)}>Revoke</button></div>}</article>)}{!data.eligibilities?.length && <p className="dashboard-empty">No special pricing approvals have been recorded.</p>}</div>
      </section>

      <section className="platform-user-section"><div className="platform-user-heading"><div><p className="panel-kicker">PRICING REPORT</p><h2>Credit purchases and use</h2></div><button className="secondary-button" disabled={working} onClick={exportReport}>Download CSV</button></div>
        <div className="platform-credit-filters"><label>School<select value={filters.school} onChange={(event) => setFilters((current) => ({ ...current, school: event.target.value }))}><option value="">All schools</option>{(data.schools || []).map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label><label>Academic session<select value={filters.academic_session} onChange={(event) => setFilters((current) => ({ ...current, academic_session: event.target.value }))}><option value="">All sessions</option>{(data.sessions || []).map((item) => <option value={item.id} key={item.id}>{item.school_name} · {item.name}</option>)}</select></label><label>Purchase coverage<select value={filters.purchase_type} onChange={(event) => setFilters((current) => ({ ...current, purchase_type: event.target.value }))}><option value="">All purchases</option><option value="term">Termly</option><option value="full_session">Full session</option></select></label><label>From<input type="date" value={filters.date_from} onChange={(event) => setFilters((current) => ({ ...current, date_from: event.target.value }))} /></label><label>To<input type="date" value={filters.date_to} onChange={(event) => setFilters((current) => ({ ...current, date_to: event.target.value }))} /></label></div>
        {report && <><div className="platform-credit-metrics">{[['Verified purchases', report.metrics.verified_payment_count], ['Credits sold', Number(report.metrics.credits_sold).toLocaleString()], ['Gross pre-discount value', money(report.metrics.gross_revenue_minor)], ['Amount collected', money(report.metrics.amount_collected_minor)], ['Discounts', money(report.metrics.total_discounts_minor)], ['Credits used', Number(report.metrics.credits_consumed).toLocaleString()], ['Current unused balance', Number(report.metrics.credits_unused_current).toLocaleString()]].map(([label, value]) => <article key={label}><span>{label}</span><strong>{value}</strong></article>)}</div><p className="platform-credit-report-note">{report.unused_balance_note}</p><h3>Verified revenue by pricing category</h3><div className="platform-credit-eligibilities">{(report.revenue_by_category || []).map((item) => <article key={item.pricing_category}><div><strong>{item.pricing_category.replaceAll('_', ' ')} · {item.payment_count} purchases · {Number(item.credits).toLocaleString()} credits</strong><span>Gross value {money(item.gross_revenue_minor)} · collected {money(item.amount_collected_minor)} · discounts {money(item.discounts_minor)}</span></div></article>)}{!report.revenue_by_category?.length && <p className="dashboard-empty">No verified revenue is recorded for these filters.</p>}</div><div className="platform-credit-eligibilities">{(report.transactions || []).map((item) => <article key={item.reference}><div><strong>{item.school_name} · {item.credits} credits · {item.pricing_category.replaceAll('_', ' ')}</strong><span>{money(item.amount_minor)} · {item.purchase_scope.replaceAll('_', ' ')} · {item.status} · {localDate(item.created_at)}</span><small>{item.academic_session_name || 'No session'}{item.term_name ? ` · ${item.term_name}` : ''} · {item.reference}</small></div></article>)}{!report.transactions?.length && <p className="dashboard-empty">No credit purchases match these filters.</p>}</div></>}
      </section>

      <section className="platform-user-section"><div className="platform-user-heading"><div><p className="panel-kicker">CHANGE HISTORY</p><h2>Recent pricing actions</h2></div><span>Latest 30 entries</span></div><div className="platform-credit-eligibilities">{(data.audit_events || []).map((item) => <article key={item.id}><div><strong>{item.action.replaceAll('_', ' ')} · {item.school}</strong><span>{item.actor} · {localDate(item.created_at)}</span><small>{item.reason}</small><details className="platform-credit-audit-details"><summary>View saved pricing snapshot</summary><pre>Before: {JSON.stringify(item.before_snapshot || {}, null, 2)}\n\nAfter: {JSON.stringify(item.after_snapshot || {}, null, 2)}</pre></details></div></article>)}{!data.audit_events?.length && <p className="dashboard-empty">No pricing changes have been recorded.</p>}</div></section>
      {loading && <p className="dashboard-empty" role="status">Loading pricing settings…</p>}
    </section>
  </main>
}
