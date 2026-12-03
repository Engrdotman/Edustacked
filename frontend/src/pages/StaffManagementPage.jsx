import { useCallback, useEffect, useState } from 'react'
import BrandMark from '../components/BrandMark.jsx'
import { useAuth } from '../auth/AuthContext.jsx'
import { academicList, apiRequest } from '../services/api.js'
import OwnershipTransferPanel from '../components/OwnershipTransferPanel.jsx'

const blankStaff = { staff_number: '', first_name: '', middle_name: '', last_name: '', work_email: '', phone: '', job_title: '', department: '', employment_type: 'full_time', employment_start_date: '', employment_end_date: '', status: 'active', user: '' }
const blankAssignment = { teacher: '', academic_session: '', class_level: '', class_arm: '', subject: '', start_date: '', end_date: '' }
const localDateText = () => { const now = new Date(); return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}` }
const money = (minor) => new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN', maximumFractionDigits: 0 }).format(Number(minor || 0) / 100)
const assignmentIsEffectiveToday = (item) => item.status === 'active' && item.start_date <= localDateText() && (!item.end_date || item.end_date >= localDateText()) && (!item.academic_session_start_date || item.academic_session_start_date <= localDateText()) && (!item.academic_session_end_date || item.academic_session_end_date >= localDateText())
function assignmentStatusLabel(item) {
  if (item.status !== 'active') return `Assignment ${item.status}`
  const today = localDateText()
  if (item.academic_session_end_date && item.academic_session_end_date < today) return 'Session ended'
  if (item.end_date && item.end_date < today) return 'End date reached'
  if (item.start_date > today) return 'Starts later'
  return 'Active assignment'
}

async function listAll(path) {
  const rows = []
  let page = 1
  let hasNext = true
  while (hasNext) {
    const separator = path.includes('?') ? '&' : '?'
    const result = await apiRequest(`${path}${separator}page=${page}&page_size=200`)
    if (Array.isArray(result)) return result
    rows.push(...(result.results || []))
    hasNext = Boolean(result.next)
    page += 1
  }
  return rows
}

export default function StaffManagementPage({ navigate }) {
  const { selectedSchool, user } = useAuth()
  const role = selectedSchool?.role
  const canManage = ['platform_superadmin', 'school_owner', 'school_admin', 'school_manager', 'principal'].includes(role)
  const canInvite = ['platform_superadmin', 'school_owner', 'school_admin', 'principal'].includes(role)
  const canBuySeats = ['platform_superadmin', 'school_owner', 'school_admin'].includes(role)
  const isTeacher = role === 'teacher'
  const [rows, setRows] = useState([])
  const [memberships, setMemberships] = useState([])
  const [membershipRoleDrafts, setMembershipRoleDrafts] = useState({})
  const [assignableTeachers, setAssignableTeachers] = useState([])
  const [assignments, setAssignments] = useState([])
  const [sessions, setSessions] = useState([])
  const [classes, setClasses] = useState([])
  const [arms, setArms] = useState([])
  const [subjects, setSubjects] = useState([])
  const [selected, setSelected] = useState(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState(() => new URLSearchParams(window.location.search).get('status') || '')
  const [filters, setFilters] = useState({ academic_session: '', class_level: '', class_arm: '', subject: '', teacher: '' })
  const [staffForm, setStaffForm] = useState(blankStaff)
  const [assignmentForm, setAssignmentForm] = useState(blankAssignment)
  const [showStaffForm, setShowStaffForm] = useState(false)
  const [showAssignmentForm, setShowAssignmentForm] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [replaceFor, setReplaceFor] = useState(null)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [invite, setInvite] = useState({ email: '', first_name: '', last_name: '', role: 'teacher' })
  const [inviteRetryId, setInviteRetryId] = useState(null)
  const [seatCapacity, setSeatCapacity] = useState(null)
  const [seatProvider, setSeatProvider] = useState('flutterwave')

  const loadAssignments = useCallback(async (filterValues = filters) => {
    const params = new URLSearchParams(Object.entries(filterValues).filter(([, value]) => value))
    setAssignments(await listAll(`assignments/${params.size ? `?${params}` : ''}`))
  }, [filters])

  const reload = useCallback(async () => {
    setLoading(true); setError('')
    try {
      if (isTeacher) {
        const [me, rowsAssignments] = await Promise.all([apiRequest('staff/me/'), listAll('assignments/')])
        setSelected(me.staff); setAssignments(rowsAssignments); setRows([me.staff]); setMemberships([])
      } else if (canManage) {
        const params = new URLSearchParams()
        if (search.trim()) params.set('search', search.trim())
        if (statusFilter) params.set('status', statusFilter)
        const [staffRows, activeStaffRows, sessionRows, classRows, subjectRows, assignmentResult, membershipRows, capacity] = await Promise.all([
          listAll(`staff/${params.size ? `?${params}` : ''}`), listAll('staff/?status=active'), academicList('academic-sessions/'), academicList('classes/'), academicList('subjects/'), listAll('assignments/'),
          canInvite && selectedSchool?.school_id ? listAll(`schools/${selectedSchool.school_id}/memberships/`) : Promise.resolve([]),
          apiRequest('billing/staff-seats/capacity/'),
        ])
        setSeatCapacity(capacity)
        setRows(staffRows); setSessions(sessionRows); setClasses(classRows.filter((r) => r.is_active)); setSubjects(subjectRows.filter((r) => r.is_active)); setAssignments(assignmentResult)
        setAssignableTeachers(activeStaffRows)
        setMemberships(membershipRows)
        setMembershipRoleDrafts(Object.fromEntries(membershipRows.map((membership) => [membership.id, membership.role])))
      } else {
        const params = new URLSearchParams()
        if (search.trim()) params.set('search', search.trim())
        if (statusFilter) params.set('status', statusFilter)
        setRows(await listAll(`staff/${params.size ? `?${params}` : ''}`)); setMemberships([])
      }
    } catch (e) { setError(e.message || 'Could not load staff information.') }
    finally { setLoading(false) }
  }, [isTeacher, canManage, canInvite, selectedSchool?.school_id, search, statusFilter])

  useEffect(() => { reload() }, [reload])

  useEffect(() => {
    const query = new URLSearchParams(window.location.search)
    const reference = query.get('reference') || query.get('tx_ref')
    if (!reference || !selectedSchool?.school_id) return
    const body = {}
    if (query.get('transaction_id')) body.transaction_id = query.get('transaction_id')
    if (query.get('checkout_id')) body.checkout_id = query.get('checkout_id')
    if (['cancelled', 'canceled'].includes(query.get('status')?.toLowerCase())) body.status = query.get('status').toLowerCase()
    apiRequest(`billing/payments/${encodeURIComponent(reference)}/`, { method: 'POST', body })
      .then((payment) => { setMessage(payment.status === 'success' ? 'Staff seat purchase confirmed.' : payment.status === 'cancelled' ? 'Checkout was cancelled. No staff seat was added.' : payment.status === 'failed' ? 'Payment failed. No staff seat was added.' : 'Payment is still pending verification. Refresh this page in a moment to check again.'); return reload() })
      .catch((requestError) => setError(requestError.message || 'Could not verify the staff seat payment.'))
      .finally(() => { query.delete('reference'); query.delete('tx_ref'); query.delete('transaction_id'); query.delete('checkout_id'); query.delete('status'); const searchText = query.toString(); window.history.replaceState({}, '', `${window.location.pathname}${searchText ? `?${searchText}` : ''}`) })
  }, [selectedSchool?.school_id])

  async function chooseClass(value) {
    setAssignmentForm((current) => ({ ...current, class_level: value, class_arm: '', subject: '' }))
    if (!value) { setArms([]); return }
    const [armRows, classSubjects] = await Promise.all([academicList(`classes/${value}/arms/`), academicList(`classes/${value}/subjects/`)])
    setArms(armRows.filter((r) => r.is_active))
    const activeIds = classSubjects.filter((r) => r.is_active).map((r) => r.subject)
    setSubjects((current) => current.map((r) => ({ ...r, availableForClass: !activeIds.length || activeIds.includes(r.id) })))
  }

  async function saveStaff(event) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('')
    const payload = { ...staffForm, user: staffForm.user || null, employment_end_date: staffForm.employment_end_date || null }
    try {
      await apiRequest(editingId ? `staff/${editingId}/` : 'staff/', { method: editingId ? 'PATCH' : 'POST', body: payload })
      setMessage(editingId ? 'Staff profile updated.' : 'Staff profile created.'); setStaffForm(blankStaff); setEditingId(null); setShowStaffForm(false); await reload()
    } catch (e) { setError(e.message || 'Could not save staff profile.') }
    finally { setBusy(false) }
  }

  async function buyStaffSeat() {
    setBusy(true); setError(''); setMessage('')
    try {
      const payment = await apiRequest('billing/staff-seats/purchase/', { method: 'POST', body: { seats: 1, provider: seatProvider } })
      if (!payment.authorization_url) throw new Error('The payment provider did not return a checkout link.')
      window.location.assign(payment.authorization_url)
    } catch (requestError) { setError(requestError.message || 'A staff seat checkout could not be started.') }
    finally { setBusy(false) }
  }

  async function sendInvite(event) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('')
    try {
      const membership = await apiRequest(`schools/${selectedSchool.school_id}/memberships/`, { method: 'POST', body: invite })
      await reload()
      setInvite({ email: '', first_name: '', last_name: '', role: 'teacher' })
      const delivery = membership.invitation_email_delivery || {}
      const deliveryStates = Object.values(delivery)
      const needsRetry = deliveryStates.some((state) => ['failed', 'local_only'].includes(state))
      setInviteRetryId(needsRetry ? membership.id : null)
      setMessage(membership.user_email_verified
        ? `School access is now linked to the existing account for ${membership.email}.`
        : `School login access has been created for ${membership.email}.`)
      if (deliveryStates.includes('local_only')) {
        setError('The account was created, but this server captures email locally and does not send to Gmail. Configure Resend SMTP in the live backend, then retry the invitation.')
      } else if (deliveryStates.includes('failed')) {
        setError('The account was created, but the email provider did not accept every setup message. Check the backend email logs and provider activity, then retry the invitation.')
      } else if (deliveryStates.includes('accepted')) {
        setMessage((current) => `${current} The email provider accepted the setup and verification messages; ask the staff member to check Spam as well as Inbox.`)
      }
    } catch (e) { setError(e.message || 'Could not invite this staff member.') }
    finally { setBusy(false) }
  }

  async function retryInvite(membershipId = inviteRetryId) {
    if (!membershipId) return
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await apiRequest(`schools/${selectedSchool.school_id}/memberships/${membershipId}/resend-invitation/`, { method: 'POST', body: {} })
      const states = Object.values(result.invitation_email_delivery || {})
      await reload()
      if (states.includes('local_only')) setError('This environment still uses local-only email. Configure Resend SMTP on the backend before retrying.')
      else if (states.includes('failed')) setError('The provider still rejected the message. Check its backend logs and delivery activity.')
      else { setInviteRetryId((current) => current === membershipId ? null : current); setMessage('The provider accepted the staff setup email. Ask the recipient to check their Inbox and Spam folder.') }
    } catch (e) { setError(e.message || 'Could not resend the staff invitation.') }
    finally { setBusy(false) }
  }

  async function saveMembershipRole(membership) {
    const roleDraft = membershipRoleDrafts[membership.id] || membership.role
    if (roleDraft === membership.role) return
    setBusy(true); setError(''); setMessage('')
    try {
      await apiRequest(`schools/${selectedSchool.school_id}/memberships/${membership.id}/`, { method: 'PATCH', body: { role: roleDraft } })
      await reload()
      setMessage(`School access updated to ${roleDraft.replaceAll('_', ' ')}. Ask the staff member to sign out and back in to refresh dashboard access.`)
    } catch (e) { setError(e.message || 'Could not update this school access role.') }
    finally { setBusy(false) }
  }

  function editStaff(row) {
    if (!canManage) return
    setEditingId(row.id); setStaffForm({ ...blankStaff, ...row, user: row.user || '' }); setShowStaffForm(true)
  }

  async function toggleTeacher(row) {
    try {
      if (row.is_teacher) {
        const teaching_status = row.teacher_status === 'active' ? 'inactive' : 'active'
        await apiRequest(`staff/${row.id}/teacher/`, { method: 'PATCH', body: { teaching_status } })
        setMessage(`Teacher designation set ${teaching_status}.`)
      } else {
        await apiRequest(`staff/${row.id}/teacher/`, { method: 'POST', body: {} })
        setMessage('Teacher designation created.')
      }
      await reload()
    } catch (e) { setError(e.message || 'Could not update teacher designation.') }
  }

  async function saveAssignment(event) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('')
    try {
      const body = { ...assignmentForm, teacher: Number(assignmentForm.teacher), academic_session: Number(assignmentForm.academic_session), class_level: Number(assignmentForm.class_level), class_arm: Number(assignmentForm.class_arm), subject: Number(assignmentForm.subject), end_date: assignmentForm.end_date || null }
      if (replaceFor) {
        await apiRequest(`assignments/${replaceFor.id}/replace/`, { method: 'POST', body: { ...body, reason: 'Authorized reassignment' } })
        setMessage('Assignment replaced; prior assignment is retained.')
      } else {
        await apiRequest('assignments/', { method: 'POST', body })
        setMessage('Teaching assignment created.')
      }
      setAssignmentForm(blankAssignment); setShowAssignmentForm(false); setReplaceFor(null); await loadAssignments()
    } catch (e) { setError(e.message || 'Could not create assignment.') }
    finally { setBusy(false) }
  }

  async function transitionAssignment(row, nextStatus) {
    const action = nextStatus === 'ended' ? 'End' : 'Cancel'
    if (!window.confirm(`${action} this teaching assignment? Its history will be preserved.`)) return
    try {
      const today = localDateText()
      const endDate = row.end_date && row.end_date < today ? row.end_date : row.academic_session_end_date && row.academic_session_end_date < today ? row.academic_session_end_date : today < row.start_date ? row.start_date : today
      await apiRequest(`assignments/${row.id}/transition/`, { method: 'POST', body: { status: nextStatus, end_date: endDate } })
      setMessage(`Assignment ${nextStatus}.`); await loadAssignments()
    } catch (e) { setError(e.message || `Could not ${action.toLowerCase()} assignment.`) }
  }

  return <main className="app-page"><header className="app-topbar"><BrandMark navigate={navigate} /><button className="text-button" onClick={() => navigate('/app')}>Back to dashboard</button></header>
    <section className={`app-content student-page ${isTeacher ? 'teacher-assignments-page' : ''}`}><p className="eyebrow">{selectedSchool?.school_name} · {isTeacher ? 'MY TEACHING' : 'STAFF'}</p><h1 className="app-heading">{isTeacher ? <>My teaching <em>assignments</em></> : <>Staff &amp; <em>teachers</em></>}</h1><p className="intro">{isTeacher ? 'Review the sessions, classes, arms, and subjects assigned to your teacher account.' : 'Employment profiles are separate from account access. Teaching responsibilities are recorded by session, class, arm, and subject.'}</p>
      {(error || message) && <div className="action-feedback" aria-live="polite">{error && <p className="form-error" role="alert">{error}</p>}{message && <p className="success-message" role="status">{message}</p>}</div>}
      {!isTeacher && <div className="student-toolbar"><input aria-label="Search staff" placeholder="Search name, staff number, or job title" value={search} onChange={(e) => setSearch(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && reload()} /><select aria-label="Filter staff by status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}><option value="">All staff</option><option value="active">Active</option><option value="inactive">Inactive</option><option value="suspended">Suspended</option><option value="former">Former</option></select>{canManage && <button className="primary-button" onClick={() => { setStaffForm(blankStaff); setEditingId(null); setShowStaffForm(!showStaffForm) }}>Add staff</button>}</div>}
      {!isTeacher && canManage && seatCapacity && <section className="student-profile staff-seat-capacity"><div><strong>Staff seats: {seatCapacity.staff_count} of {seatCapacity.seat_limit}</strong><span>{seatCapacity.included_seats} included · {seatCapacity.purchased_seats} extra purchased · one-time price {money(seatCapacity.additional_seat_price_minor)} per seat</span></div>{canBuySeats ? <div><label>Payment method<select value={seatProvider} onChange={(event) => setSeatProvider(event.target.value)}><option value="flutterwave">Flutterwave</option><option value="bachs">Bachs</option><option value="paystack">Paystack</option></select></label><button className="secondary-button" disabled={busy} onClick={buyStaffSeat}>Buy one extra seat</button></div> : <span>Ask a school owner or administrator to add seats.</span>}</section>}
      {canInvite && <form className="membership-invite" onSubmit={sendInvite}><div><p className="panel-kicker">SCHOOL ACCESS</p><h2>Invite a staff member</h2></div><label>Email<input type="email" required placeholder="teacher@school.edu.ng" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} /></label><label>First name<input required placeholder="e.g. Amina" value={invite.first_name} onChange={(e) => setInvite({ ...invite, first_name: e.target.value })} /></label><label>Last name<input placeholder="e.g. Yusuf" value={invite.last_name} onChange={(e) => setInvite({ ...invite, last_name: e.target.value })} /></label><label>Role<select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}><option value="principal">Principal</option><option value="school_manager">School administrator</option><option value="teacher">Teacher</option><option value="accountant">Bursar</option><option value="receptionist">Other staff</option></select></label><button className="primary-button" disabled={busy}>{busy ? 'Sending…' : 'Invite staff'}</button>{inviteRetryId && <button className="secondary-button invite-retry-button" type="button" onClick={retryInvite} disabled={busy}>{busy ? 'Retrying…' : 'Retry setup email'}</button>}</form>}
      {canInvite && <section className="membership-directory" aria-labelledby="school-access-title"><div className="membership-directory-heading"><div><p className="panel-kicker">SCHOOL ACCESS</p><h2 id="school-access-title">School login accounts</h2></div><span>{memberships.length} account{memberships.length === 1 ? '' : 's'}</span></div><p className="membership-directory-note">Invited accounts appear here immediately. This role controls dashboard access; linking an account to a staff profile does not change its role.</p><div className="membership-account-list">{memberships.map((membership) => { const roleDraft = membershipRoleDrafts[membership.id] || membership.role; const canEditRole = membership.is_active && membership.role !== 'school_owner' && Number(membership.account_id) !== Number(user?.id); return <article className="membership-account-row" key={membership.id}><div><strong>{[membership.first_name, membership.last_name].filter(Boolean).join(' ') || membership.email}</strong><span>{membership.email} · {membership.role.replaceAll('_', ' ')}</span></div><div className="membership-account-actions"><span className={`membership-account-status ${membership.user_email_verified && membership.is_active ? 'is-active' : ''}`}>{!membership.is_active ? 'School access paused' : membership.user_email_verified ? 'Email verified' : 'Awaiting email verification'}</span>{canEditRole && <div className="membership-role-editor"><label className="visually-hidden" htmlFor={`membership-role-${membership.id}`}>School role for {membership.email}</label><select id={`membership-role-${membership.id}`} value={roleDraft} disabled={busy} onChange={(event) => setMembershipRoleDrafts((current) => ({ ...current, [membership.id]: event.target.value }))}><option value="principal">Principal</option>{(user?.is_superuser || membership.role === 'school_admin') && <option value="school_admin">School admin</option>}<option value="school_manager">School manager</option><option value="teacher">Teacher</option><option value="accountant">Accountant</option><option value="receptionist">Receptionist</option></select><button className="small-button" type="button" disabled={busy || roleDraft === membership.role} onClick={() => saveMembershipRole(membership)}>{busy ? 'Saving…' : 'Save role'}</button></div>}{membership.is_active && !membership.user_email_verified && <button className="text-button" type="button" disabled={busy} onClick={() => retryInvite(membership.id)}>{busy ? 'Sending…' : 'Resend setup email'}</button>}</div></article>})}{memberships.length === 0 && <p className="academic-empty">No school login accounts are available to manage yet.</p>}</div></section>}
      {canManage && !canInvite && <p className="academic-hint">You can manage employment profiles and teaching assignments. Only a school owner, school admin, or principal can create school login accounts.</p>}
      {role === 'school_owner' && <OwnershipTransferPanel schoolId={selectedSchool.school_id} />}
      {showStaffForm && canManage && <form className="student-form" onSubmit={saveStaff}><h2>{editingId ? 'Edit staff profile' : 'New staff profile'}</h2><div className="student-fields">
        {Object.entries({ staff_number: 'Staff number', first_name: 'First name', middle_name: 'Middle name', last_name: 'Last name', work_email: 'Work email', phone: 'Phone', job_title: 'Job title', department: 'Department', employment_start_date: 'Start date', employment_end_date: 'End date' }).map(([key, label]) => <label key={key}>{label}<input required={['staff_number', 'first_name', 'last_name', 'job_title', 'employment_start_date'].includes(key)} type={key.includes('date') ? 'date' : key === 'work_email' ? 'email' : 'text'} value={staffForm[key] || ''} onChange={(e) => setStaffForm({ ...staffForm, [key]: e.target.value })} /></label>)}
        {canInvite ? <label>Link school login account (optional)<select value={staffForm.user || ''} onChange={(e) => setStaffForm({ ...staffForm, user: e.target.value })}><option value="">No linked account</option>{memberships.filter((membership) => membership.is_active).map((membership) => <option key={membership.account_id} value={membership.account_id}>{[membership.first_name, membership.last_name].filter(Boolean).join(' ') || membership.email} · {membership.email} · {membership.role.replaceAll('_', ' ')}</option>)}</select></label> : <label>Login account ID (optional)<input type="number" min="1" value={staffForm.user || ''} onChange={(e) => setStaffForm({ ...staffForm, user: e.target.value })} /></label>}
        <label>Employment type<select value={staffForm.employment_type} onChange={(e) => setStaffForm({ ...staffForm, employment_type: e.target.value })}><option value="full_time">Full time</option><option value="part_time">Part time</option><option value="contract">Contract</option><option value="temporary">Temporary</option></select></label><label>Status<select value={staffForm.status} onChange={(e) => setStaffForm({ ...staffForm, status: e.target.value })}><option value="active">Active</option><option value="inactive">Inactive</option><option value="suspended">Suspended</option><option value="former">Former</option></select></label>
      </div><div className="student-actions"><button className="primary-button" disabled={busy}>{busy ? 'Saving…' : 'Save staff'}</button><button className="text-button" type="button" onClick={() => setShowStaffForm(false)}>Cancel</button></div><p className="academic-empty">Linking connects the login to this employment profile but does not change its school role. Set the Teacher role under School login accounts and designate this staff profile separately.</p></form>}
      {canManage && <section className="student-form"><div className="student-profile-heading"><h2>Teaching assignments</h2><button className="primary-button" onClick={() => setShowAssignmentForm(!showAssignmentForm)}>Add assignment</button></div>
        <p className="academic-hint">First assign subjects to a class in Classes &amp; subjects. Students enrolled in that class receive those subjects automatically. The same designated teacher can hold many assignments; add one assignment for each subject, class, and arm. You do not need to create or designate the teacher again.</p><div className="student-fields">{[['academic_session', sessions, 'Academic session'], ['class_level', classes, 'Class'], ['class_arm', arms, 'Arm'], ['subject', subjects, 'Subject']].map(([key, options, label]) => <label key={key}>{label}<select value={filters[key] || ''} onChange={async (e) => { const value = e.target.value; setFilters({ ...filters, [key]: value }); if (key === 'class_level' && value) { const [armRows, classSubjects] = await Promise.all([academicList(`classes/${value}/arms/`), academicList(`classes/${value}/subjects/`)]); setArms(armRows); const ids = classSubjects.filter((r) => r.is_active).map((r) => r.subject); setSubjects((prev) => prev.map((s) => ({ ...s, availableForClass: !ids.length || ids.includes(s.id) }))) } await loadAssignments({ ...filters, [key]: value }) }}><option value="">All</option>{options.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>)}<label>Teacher<select value={filters.teacher} onChange={(e) => { const next = { ...filters, teacher: e.target.value }; setFilters(next); loadAssignments(next) }}><option value="">All</option>{assignableTeachers.filter((r) => r.teacher_id && r.teacher_status === 'active').map((r) => <option key={r.id} value={r.teacher_id}>{r.first_name} {r.last_name}</option>)}</select></label></div>
        {showAssignmentForm && <form className="student-fields" onSubmit={saveAssignment}><h3>{replaceFor ? 'Replace teaching assignment' : 'New teaching assignment'}</h3>{!assignableTeachers.some((r) => r.teacher_id && r.teacher_status === 'active') && <p className="academic-empty">No assignable teachers yet. Add staff, then choose “Designate teacher” in the staff directory. Only active staff with an active teacher designation can be assigned.</p>}<label>Teacher<select required value={assignmentForm.teacher} onChange={(e) => setAssignmentForm({ ...assignmentForm, teacher: e.target.value })}><option value="">Choose teacher</option>{assignableTeachers.filter((r) => r.teacher_id && r.teacher_status === 'active').map((r) => <option key={r.id} value={r.teacher_id}>{r.first_name} {r.last_name} · {r.staff_number} · {r.user_email || 'No login linked'}</option>)}</select></label><label>Session<select required value={assignmentForm.academic_session} onChange={(e) => setAssignmentForm({ ...assignmentForm, academic_session: e.target.value })}><option value="">Choose session</option>{sessions.filter((r) => r.status !== 'completed').map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label><label>Class<select required value={assignmentForm.class_level} onChange={(e) => chooseClass(e.target.value)}><option value="">Choose class</option>{classes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label><label>Arm<select required value={assignmentForm.class_arm} onChange={(e) => setAssignmentForm({ ...assignmentForm, class_arm: e.target.value })}><option value="">Choose arm</option>{arms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label><label>Subject<select required value={assignmentForm.subject} onChange={(e) => setAssignmentForm({ ...assignmentForm, subject: e.target.value })}><option value="">Choose subject</option>{subjects.filter((r) => r.availableForClass !== false).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label><label>Start date<input type="date" required value={assignmentForm.start_date} onChange={(e) => setAssignmentForm({ ...assignmentForm, start_date: e.target.value, end_date: assignmentForm.end_date && assignmentForm.end_date < e.target.value ? "" : assignmentForm.end_date })} /></label><label>End date (optional)<input type="date" min={assignmentForm.start_date || undefined} max={sessions.find((item) => String(item.id) === String(assignmentForm.academic_session))?.end_date || undefined} value={assignmentForm.end_date} onChange={(e) => setAssignmentForm({ ...assignmentForm, end_date: e.target.value })} /><small>Set the last teaching date, such as the term end. Leave blank for the full academic session.</small></label><button className="primary-button" disabled={busy}>{busy ? 'Saving…' : replaceFor ? 'Confirm replacement' : 'Create assignment'}</button><button type="button" className="text-button" onClick={() => { setShowAssignmentForm(false); setReplaceFor(null) }}>Cancel</button></form>}
      </section>}
        {loading ? <p role="status">Loading staff…</p> : isTeacher ? <section className="student-profile teacher-assignment-panel" aria-labelledby="teacher-assignment-heading"><div className="student-profile-heading"><div><p className="panel-kicker">YOUR SCHOOL RESPONSIBILITIES</p><h2 id="teacher-assignment-heading">My teaching assignments</h2></div><span className="teacher-assignment-count">{assignments.filter(assignmentIsEffectiveToday).length} active today</span></div><p className="academic-hint">Assignments stay active for their selected session until ended or replaced. If an end date is set, access ends on that date; otherwise the session end date is the limit. Attendance and assessment classes are checked against the assignment dates.</p><div className="teacher-assignment-list">{assignments.map((item) => <article className="staff-assignment" key={item.id}><strong>{item.subject_name}</strong><span>{item.academic_session_name} · {item.class_name} {item.class_arm_name}</span><span>{assignmentStatusLabel(item)} · {item.start_date} to {item.end_date || item.academic_session_end_date || 'session end'}</span></article>)}{!assignments.length && <div className="academic-empty teacher-assignment-empty"><strong>No teaching assignments are linked to this login yet.</strong><span>Ask the school owner or administrator to link your login to your staff profile, activate your teacher designation, and assign your session, class, arm, and subject.</span></div>}</div></section> : <div className="student-layout"><section className="student-list" aria-label="Staff directory">{rows.map((row) => <div key={row.id} className={`student-row ${selected?.id === row.id ? 'is-selected' : ''}`}><button className="staff-row-select" onClick={() => setSelected(row)}><strong>{row.last_name}, {row.first_name} {row.middle_name}</strong><span>{row.staff_number} · {row.job_title || 'Staff'} · {row.status}{row.user_email ? ` · Login: ${row.user_email}` : ' · No login linked'}{row.is_teacher ? ` · ${row.teacher_status === 'active' ? 'Designated teacher' : 'Teacher inactive'}` : row.job_title?.toLowerCase().includes('teacher') ? ' · Designation needed' : ''}</span></button>{canManage && <div className="student-actions"><button className="text-button" onClick={() => editStaff(row)}>Edit</button><button className="text-button" disabled={!row.is_teacher && row.status !== 'active'} onClick={() => toggleTeacher(row)}>{row.is_teacher ? `${row.teacher_status === 'active' ? 'Deactivate' : 'Activate'} teacher` : 'Designate teacher'}</button></div>}</div>)}{!rows.length && <p className="academic-empty">No staff profiles found.</p>}</section>
        <section className="student-profile">{selected && !isTeacher && <><p className="panel-kicker">STAFF PROFILE</p><h2>{selected.first_name} {selected.middle_name} {selected.last_name}</h2><p>{selected.staff_number} · {selected.job_title || 'Staff'} · {selected.status}</p><p>{selected.user_email ? `School login: ${selected.user_email}` : 'No school login is linked to this profile.'}</p>{selected.work_email && <p>{selected.work_email}</p>}{selected.phone && <p>{selected.phone}</p>}{selected.employment_type && <p>{selected.employment_type} · {selected.employment_start_date}{selected.employment_end_date ? ` to ${selected.employment_end_date}` : ''}</p>}</>}<h2>{isTeacher ? 'My teaching assignments' : 'Assignment history'}</h2>{assignments.map((item) => <div key={item.id} className="staff-assignment"><strong>{item.teacher_name} · {item.subject_name}</strong><span>{item.academic_session_name} · {item.class_name} {item.class_arm_name} · {assignmentStatusLabel(item)}</span><span>{item.start_date} to {item.end_date || item.academic_session_end_date || 'session end'}{item.previous_assignment_id ? ' · replacement history' : ''}</span>{canManage && item.status === 'active' && <div className="student-actions"><button className="text-button" onClick={() => transitionAssignment(item, 'ended')}>End</button><button className="text-button" onClick={() => transitionAssignment(item, 'cancelled')}>Cancel</button><button className="text-button" onClick={() => { setReplaceFor(item); setAssignmentForm({ ...blankAssignment, academic_session: String(item.academic_session) }); setShowAssignmentForm(true) }}>Replace</button></div>}</div>)}{!assignments.length && <p className="academic-empty">No teaching assignments found.</p>}</section></div>}
    </section></main>
}
