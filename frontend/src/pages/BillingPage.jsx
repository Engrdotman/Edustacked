import { useCallback, useEffect, useState } from 'react'
import { apiRequest } from '../services/api.js'
import { useAuth } from '../auth/AuthContext.jsx'
import BrandMark from '../components/BrandMark.jsx'

const canManage = (role) => ['platform_superadmin', 'school_owner', 'school_admin', 'accountant'].includes(role)
const naira = (minor) => new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN', maximumFractionDigits: 2 }).format((minor || 0) / 100)

export default function BillingPage({ navigate }) {
  const { selectedSchool, user } = useAuth()
  const [balance, setBalance] = useState(null)
  const [pricing, setPricing] = useState(null)
  const [payments, setPayments] = useState([])
  const [transactions, setTransactions] = useState([])
  const [payment, setPayment] = useState(null)
  const [credits, setCredits] = useState('100')
  const [purchaseScope, setPurchaseScope] = useState('term')
  const [academicSession, setAcademicSession] = useState('')
  const [term, setTerm] = useState('')
  const [quote, setQuote] = useState(null)
  const [quoteError, setQuoteError] = useState('')
  const [quoteLoading, setQuoteLoading] = useState(false)
  const [working, setWorking] = useState(false)
  const [checkingReference, setCheckingReference] = useState('')
  const [error, setError] = useState('')
  const [provider, setProvider] = useState('flutterwave')
  const callbackParams = new URLSearchParams(window.location.search)
  const reference = callbackParams.get('reference') || callbackParams.get('tx_ref')
  const transactionId = callbackParams.get('transaction_id')
  const checkoutId = callbackParams.get('checkout_id')
  const callbackStatus = callbackParams.get('status')?.toLowerCase()
  const mayPurchase = canManage(selectedSchool?.role)
  const selectedSession = pricing?.sessions?.find((row) => String(row.id) === String(academicSession))
  const availableTerms = selectedSession?.terms || []

  const refresh = useCallback(async () => {
    const [overview, priceData, paymentRows, ledger] = await Promise.all([
      apiRequest('billing/credits/'), apiRequest('billing/pricing/'),
      apiRequest('billing/payments/'), apiRequest('billing/transactions/'),
    ])
    setBalance(overview.balance)
    setPricing(priceData)
    setAcademicSession((current) => current || String(priceData.sessions.find((row) => row.status === 'active')?.id || priceData.sessions[0]?.id || ''))
    setPayments(paymentRows.results || paymentRows)
    setTransactions(ledger.results || ledger)
  }, [])

  useEffect(() => { refresh().catch((requestError) => setError(requestError.message)) }, [refresh])

  useEffect(() => {
    if (purchaseScope === 'full_session') { setTerm(''); return }
    if (!selectedSession) { setTerm(''); return }
    if (!availableTerms.some((row) => String(row.id) === String(term))) {
      setTerm(String(availableTerms.find((row) => row.sequence === 1)?.id || availableTerms[0]?.id || ''))
    }
  }, [purchaseScope, selectedSession, availableTerms, term])

  useEffect(() => {
    if (!pricing || !Number.isInteger(Number(credits)) || Number(credits) < 1) {
      setQuote(null); setQuoteError(''); return
    }
    let active = true
    setQuoteLoading(true); setQuoteError('')
    const timer = window.setTimeout(() => {
      const body = { credits: Number(credits), purchase_scope: purchaseScope }
      if (academicSession) body.academic_session = Number(academicSession)
      if (purchaseScope === 'term' && term) body.term = Number(term)
      apiRequest('billing/pricing/', { method: 'POST', body })
        .then((result) => active && setQuote(result))
        .catch((requestError) => { if (active) { setQuote(null); setQuoteError(requestError.message || 'A price quote could not be calculated.') } })
        .finally(() => active && setQuoteLoading(false))
    }, 180)
    return () => { active = false; window.clearTimeout(timer) }
  }, [pricing, credits, purchaseScope, academicSession, term])

  useEffect(() => {
    if (!reference) return
    setWorking(true)
    const body = transactionId ? { transaction_id: transactionId } : checkoutId ? { checkout_id: checkoutId } : {}
    if (callbackStatus === 'cancelled' || callbackStatus === 'canceled') body.status = callbackStatus
    apiRequest(`billing/payments/${encodeURIComponent(reference)}/`, { method: 'POST', body })
      .then(async (result) => { setPayment(result); setBalance(result.balance); await refresh() })
      .catch((requestError) => setError(requestError.message))
      .finally(() => setWorking(false))
  }, [reference, transactionId, checkoutId, callbackStatus])

  async function beginPurchase() {
    setError(''); setWorking(true)
    try {
      const checkout = await apiRequest('billing/purchases/', { method: 'POST', body: {
        credits: Number(credits), provider, purchase_scope: purchaseScope,
        academic_session: academicSession ? Number(academicSession) : null,
        term: purchaseScope === 'term' && term ? Number(term) : null,
      } })
      window.location.assign(checkout.authorization_url)
    } catch (requestError) {
      setError(requestError.message)
      setWorking(false)
    }
  }

  async function checkPayment() {
    if (!reference) return
    setWorking(true); setError('')
    try {
      const body = transactionId ? { transaction_id: transactionId } : checkoutId ? { checkout_id: checkoutId } : {}
      if (callbackStatus === 'cancelled' || callbackStatus === 'canceled') body.status = callbackStatus
      const result = await apiRequest(`billing/payments/${encodeURIComponent(reference)}/`, { method: 'POST', body })
      setPayment(result)
      await refresh()
    } catch (requestError) { setError(requestError.message) }
    finally { setWorking(false) }
  }

  async function checkRecentPayment(item) {
    setCheckingReference(item.reference)
    setError('')
    try {
      await apiRequest(`billing/payments/${encodeURIComponent(item.reference)}/`, { method: 'POST', body: {} })
      await refresh()
    } catch (requestError) {
      setError(requestError.message || 'Could not check this payment yet.')
    } finally {
      setCheckingReference('')
    }
  }

  const eligibility = pricing?.eligibility
  const earlyStatus = quote?.eligibility_status || eligibility?.status

  return <main className="app-page">
    <header className="app-topbar"><BrandMark navigate={navigate} /><button className="text-button" type="button" onClick={() => navigate('/app')}>Back to dashboard</button></header>
    <section className="app-content billing-content">
      <p className="eyebrow">SCHOOL BILLING</p>
      <h1 className="app-heading">Report-card<br /><em>credits.</em></h1>
      <p className="intro">{selectedSchool?.school_name} · signed in as {user?.first_name || user?.email}</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      {reference && <section className="billing-panel" aria-live="polite">
        <h2>Payment status: {payment?.status ? payment.status[0].toUpperCase() + payment.status.slice(1) : working ? 'Checking' : 'Pending'}</h2>
        <p>{payment?.status === 'success' ? `${payment.credits} credits were verified and added.` : payment?.status === 'cancelled' ? 'You cancelled checkout. No credits were added; you can start a new purchase whenever you are ready.' : payment?.status === 'failed' ? 'This payment was not completed. No credits were added.' : payment?.status === 'reversed' ? 'This payment needs a pricing review. Credits have not been added; contact EDUstacked support.' : 'Checkout redirects do not confirm payment. EDUstacked verifies every transaction with the selected provider before adding credits.'}</p>
        {payment?.status === 'pending' && <button className="secondary-button" type="button" onClick={checkPayment} disabled={working}>Verify payment</button>}
      </section>}
      <section className="billing-overview">
        <div><span>AVAILABLE REPORT-CARD CREDITS</span><strong>{balance ?? '—'}</strong></div>
        <p>One credit is used only for a student's first finalized report card in a school, academic session, and term. Drafts, previews, downloads, reprints, and correction revisions do not use another credit.</p>
      </section>
      <section className="billing-panel">
        <h2>Buy report-card credits</h2>
        {mayPurchase && <fieldset className="payment-provider-choice"><legend>Choose payment provider</legend><label><input type="radio" name="provider" value="flutterwave" checked={provider === 'flutterwave'} onChange={() => setProvider('flutterwave')} /> Flutterwave <span>Recommended</span></label><label><input type="radio" name="provider" value="bachs" checked={provider === 'bachs'} onChange={() => setProvider('bachs')} /> Bachs</label><label><input type="radio" name="provider" value="paystack" checked={provider === 'paystack'} onChange={() => setProvider('paystack')} /> Paystack</label></fieldset>}
        <div className="billing-purchase-config">
          <label>Credit quantity<input type="number" min="1" max="1000000" step="1" placeholder="e.g. 300" value={credits} onChange={(event) => setCredits(event.target.value)} /></label>
          <label>Academic session<select value={academicSession} onChange={(event) => { setAcademicSession(event.target.value); setTerm('') }}><option value="">No session selected</option>{(pricing?.sessions || []).map((row) => <option key={row.id} value={row.id}>{row.name} · {row.status}</option>)}</select></label>
          <fieldset><legend>Purchase coverage</legend><label><input type="radio" name="purchase-scope" checked={purchaseScope === 'term'} onChange={() => setPurchaseScope('term')} /> Termly credits</label><label><input type="radio" name="purchase-scope" checked={purchaseScope === 'full_session'} onChange={() => setPurchaseScope('full_session')} /> All three terms</label></fieldset>
          {purchaseScope === 'term' && selectedSession && <label>Term<select value={term} onChange={(event) => setTerm(event.target.value)}><option value="">Choose term</option>{availableTerms.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>}
        </div>
        {eligibility?.category === 'grandfathered' && <p className="billing-pricing-note">Grandfathered pricing is ₦100 per credit for the school’s first paid termly purchase only and is limited to schools with no more than 100 active students. {earlyStatus === 'available' ? 'This termly purchase qualifies.' : earlyStatus === 'consumed' ? 'This school has already used its one-term benefit.' : earlyStatus === 'reserved' || earlyStatus === 'checkout_pending' ? 'A pending checkout is holding the first-payment decision. Verify or complete it first.' : earlyStatus === 'prior_paid_term' ? 'The school has already completed its first credit payment, so standard pricing applies.' : earlyStatus === 'no_grandfathered_place' ? 'This school is outside the two approved grandfathered places.' : earlyStatus === 'student_limit_exceeded' ? 'The school is above the 100-student limit.' : earlyStatus === 'termly_purchase_only' ? 'Select a term to check this benefit; it does not apply to a full-session purchase.' : 'This purchase does not qualify for the one-term rate.'}</p>}
        {eligibility?.category === 'early_school' && <p className="billing-pricing-note">Early-school benefit: {earlyStatus === 'active' || earlyStatus === 'available' ? `₦275 per credit for the first term until ${eligibility.expires_at ? new Date(eligibility.expires_at).toLocaleDateString() : 'its expiry date'}.` : earlyStatus === 'consumed' ? 'The one-time first-term benefit has already been used.' : earlyStatus === 'reserved' ? 'A pending checkout is using this benefit. Verify or complete that payment first.' : 'The first-term benefit is not available for this purchase.'}</p>}
        {quoteError && <p className="form-error" role="alert">{quoteError}</p>}
        {quoteLoading && <p className="billing-pricing-note" role="status">Calculating price…</p>}
        {quote && <div className="billing-quote" aria-live="polite">
          <h3>Purchase summary</h3>
          <div><span>{quote.credits.toLocaleString()} credits</span><strong>{naira(quote.unit_price_minor)} each</strong></div>
          <div><span>Pricing category</span><strong>{quote.pricing_category.replaceAll('_', ' ')}</strong></div>
          {purchaseScope === 'full_session' && <div><span>Three-term coverage</span><strong>{quote.active_student_count} students · {quote.required_full_session_credits.toLocaleString()} minimum credits</strong></div>}
          {quote.volume_discount_minor > 0 && <div><span>Volume savings</span><strong>−{naira(quote.volume_discount_minor)}</strong></div>}
          {quote.special_discount_minor > 0 && <div><span>Approved school-rate savings</span><strong>−{naira(quote.special_discount_minor)}</strong></div>}
          {quote.session_discount_minor > 0 && <div><span>Full-session discount ({(quote.full_session_discount_basis_points / 100).toFixed(0)}%)</span><strong>−{naira(quote.session_discount_minor)}</strong></div>}
          <div className="billing-quote-total"><span>Total payable</span><strong>{naira(quote.amount_minor)}</strong></div>
          {mayPurchase && <button className="primary-button" type="button" disabled={working || quoteLoading} onClick={beginPurchase}>{working ? 'Preparing checkout…' : `Continue with ${provider === 'flutterwave' ? 'Flutterwave' : provider === 'bachs' ? 'Bachs' : 'Paystack'}`}</button>}
        </div>}
        <p className="billing-pricing-note">The server calculates the amount used at checkout. Session savings apply only when the selected session has three terms and the quantity covers its active students for all three terms.</p>
      </section>
      <section className="billing-panel"><h2>Recent payments</h2>{payments.length ? <div className="billing-history">{payments.slice(0, 8).map((item) => <div key={item.reference}><strong>{item.package_name} · {item.credits} credits</strong><span>{naira(item.amount_minor)} · {item.pricing_category?.replaceAll('_', ' ') || 'legacy'} · {item.status === 'cancelled' ? 'Cancelled' : item.status[0].toUpperCase() + item.status.slice(1)} · {new Date(item.created_at).toLocaleDateString()}</span>{item.status === 'pending' && <button className="small-button" type="button" disabled={checkingReference === item.reference} onClick={() => checkRecentPayment(item)}>{checkingReference === item.reference ? 'Checking…' : 'Check status'}</button>}</div>)}</div> : <p>No purchases yet.</p>}</section>
      <section className="billing-panel"><h2>Credit activity</h2>{transactions.length ? <div className="billing-history">{transactions.slice(0, 10).map((item) => <div key={item.id}><strong>{item.description}</strong><span>{item.amount > 0 ? '+' : ''}{item.amount} credits · {new Date(item.created_at).toLocaleDateString()}</span></div>)}</div> : <p>No credit activity yet.</p>}</section>
      <p className="billing-note">Payment status and credit balance are confirmed by the server. The selected provider must be configured with its server-side secret key.</p>
    </section>
  </main>
}
