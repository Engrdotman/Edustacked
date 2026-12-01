import { useEffect, useState } from 'react'
import BrandMark from '../components/BrandMark.jsx'
import { apiRequest, requestSchoolDemo } from '../services/api.js'
import { companyContent, faqs, getStartedSteps, productFeatures, productScreens } from '../companyContent.js'

function PreviewWindow({ kind = 'dashboard', compact = false }) {
  const title = {
    dashboard: 'School dashboard', teacher: 'Teacher workspace', students: 'Students', attendance: 'Attendance',
    results: 'Assessment results', reports: 'Report cards', signup: 'Register your school', onboarding: 'School setup',
    home: 'EDUstacked homepage', verify: 'Verify your email', status: 'Verification status',
  }[kind] || 'School workspace'
  const rows = kind === 'students' ? [['Amina Bello', 'JSS 2A', 'Active'], ['Chidi Okafor', 'Primary 5', 'Active'], ['Zainab Musa', 'SS 1B', 'Active']] :
    kind === 'attendance' ? [['JSS 1A', 'Present', '32 / 35'], ['Primary 5B', 'Present', '28 / 30'], ['SS 2A', 'Review', '26 / 29']] :
      kind === 'results' || kind === 'reports' ? [['Mathematics', 'Submitted', 'Review'], ['English Language', 'Approved', 'Ready'], ['Basic Science', 'Draft', 'Continue']] :
        [['Academic setup', 'Complete', '›'], ['Classes and subjects', 'In progress', '›'], ['Invite staff', 'Ready', '›']]
  return <div className={`product-preview product-preview-${kind}${compact ? ' product-preview-compact' : ''}`} aria-label={`Illustrative interface preview: ${title}`}>
    <div className="preview-window-bar"><span /><span /><span /><b>{title}</b><i>Admin</i></div>
    <div className="preview-app">
      <aside className="preview-sidebar"><div className="preview-brand"><span className="preview-brand-mark">ES</span><b>EDUstacked</b></div>{['Dashboard', 'Students', 'Staff', 'Classes', 'Attendance', 'Results', 'Report Cards', 'Settings'].map((item, index) => <span key={item} className={(kind === 'students' && index === 1) || (kind === 'attendance' && index === 4) || ((kind === 'results' || kind === 'reports') && index === 5) || (kind === 'dashboard' && index === 0) ? 'active' : ''}>{item}</span>)}</aside>
      {kind === 'signup' ? <div className="preview-form-main"><small>CREATE YOUR SCHOOL WORKSPACE</small><h3>Register your school</h3><div className="preview-form-grid">{['School name', 'Administrator name', 'Email address', 'Phone number', 'School type', 'State'].map((label) => <span key={label}>{label}<i /></span>)}</div><b>Register your school →</b></div> :
        kind === 'verify' ? <div className="preview-state-main"><span className="preview-state-icon" aria-hidden="true" /><small>ACCOUNT VERIFICATION</small><h3>Check your email</h3><p>Use the secure link to verify your email and continue to your school workspace.</p><b>Verification link sent</b></div> :
          kind === 'onboarding' ? <div className="preview-state-main preview-onboarding-main"><small>SCHOOL SETUP</small><h3>Let’s get your school ready.</h3>{['School profile', 'Academic setup', 'Classes and subjects', 'Invite staff'].map((item, index) => <p key={item}><i>{index === 0 ? '✓' : index + 1}</i>{item}<b>{index === 0 ? 'Complete' : 'Continue'}</b></p>)}</div> :
            kind === 'status' ? <div className="preview-state-main"><span className="preview-pending">PENDING VERIFICATION</span><h3>Your school is awaiting review.</h3><p>You can continue setting up your school while verification is pending.</p><b>Email verified · School review pending</b></div> :
              <div className="preview-main"><div className="preview-heading"><div><small>WELCOME TO YOUR SCHOOL</small><h3>{kind === 'teacher' ? 'Good morning, Teacher.' : 'Good morning, Administrator.'}</h3><p>Here’s an overview of your school workspace.</p></div><button>Current session⌄</button></div>
        <div className="preview-metrics"><div><small>Total students</small><strong>248</strong><em>↑ This term</em></div><div><small>Teaching staff</small><strong>28</strong><em>School team</em></div><div><small>Classes</small><strong>12</strong><em>Across levels</em></div></div>
        <div className="preview-panels"><div className="preview-chart"><strong>{kind === 'teacher' ? 'My classes' : 'Academic overview'}</strong><div className="preview-bars">{[66, 88, 58, 76, 92, 69, 84, 61, 77, 93, 68, 82].map((height, i) => <i key={i} style={{ height: `${height}%` }} />)}</div><div className="preview-chart-labels"><span>JSS 1</span><span>JSS 2</span><span>SS 1</span><span>SS 2</span></div></div><div className="preview-activity"><strong>{kind === 'signup' ? 'School details' : 'Recent activity'}</strong>{rows.map((row) => <div key={row[0]}><b>{row[0]}</b><span>{row[1]}</span><small>{row[2]}</small></div>)}</div></div>
      </div>}
    </div>
    <span className="preview-disclaimer">Illustrative interface preview · Sample data only</span>
  </div>
}

const formatNaira = (minor) => new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN', maximumFractionDigits: 2 }).format(Number(minor || 0) / 100)

function DemoForm({ interest, onInterestChange }) {
  const [values, setValues] = useState({ administrator_name: '', school_name: '', email: '', phone_number: '', message: '' })
  const [onboardingMode, setOnboardingMode] = useState('remote')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState(false)
  const [busy, setBusy] = useState(false)
  function update(event) { setValues((current) => ({ ...current, [event.target.name]: event.target.value })) }
  async function submit(event) {
    event.preventDefault(); setBusy(true); setNotice(''); setError(false)
    try {
      const interestLabel = interest === 'onboarding' ? 'One-time assisted onboarding' : interest === 'both' ? 'Product demo and assisted onboarding' : 'Product demo'
      const modeLabel = onboardingMode === 'remote' ? 'Remote · ₦15,000' : 'On-site · ₦30,000 + transport paid by school'
      const message = [`Request type: ${interestLabel}`, interest !== 'demo' ? `Onboarding format: ${modeLabel}` : '', values.message.trim()].filter(Boolean).join('\n\n')
      const response = await requestSchoolDemo({ ...values, message })
      setNotice(response.detail)
      setError(response.notification_status === 'failed')
      setValues({ administrator_name: '', school_name: '', email: '', phone_number: '', message: '' })
      setOnboardingMode('remote')
    }
    catch (requestError) { setNotice(requestError.message || 'We could not send your request. Please try again.'); setError(true) }
    finally { setBusy(false) }
  }
  return <form className="company-contact-form" onSubmit={submit}>
    <label>Your name<input name="administrator_name" autoComplete="name" required maxLength="150" value={values.administrator_name} onChange={update} /></label>
    <label>School name<input name="school_name" autoComplete="organization" required maxLength="200" value={values.school_name} onChange={update} /></label>
    <label>Email<input name="email" type="email" autoComplete="email" required value={values.email} onChange={update} /></label>
    <label>Phone<input name="phone_number" type="tel" autoComplete="tel" required value={values.phone_number} onChange={update} /></label>
    <label>What are you interested in?<select value={interest} onChange={(event) => onInterestChange(event.target.value)}><option value="demo">Product demo</option><option value="onboarding">One-time assisted onboarding</option><option value="both">Both</option></select></label>
    {interest !== 'demo' && <label>Onboarding format<select value={onboardingMode} onChange={(event) => setOnboardingMode(event.target.value)}><option value="remote">Remote · ₦15,000</option><option value="onsite">On-site · ₦30,000 + transport paid by school</option></select></label>}
    <label className="contact-message">Anything we should know?<textarea name="message" rows="4" maxLength="1800" placeholder="Tell us about your school team or the setup help you need." value={values.message} onChange={update} /></label>
    {notice && <p className={error ? 'form-error' : 'form-success'} role={error ? 'alert' : 'status'}>{notice}</p>}
    <button className="company-button company-button-primary" disabled={busy}>{busy ? 'Sending request…' : 'Send request'}</button>
  </form>
}

export default function WelcomePage({ onLogin, onSignup, onDemo }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [activeScreen, setActiveScreen] = useState(productScreens[0])
  const [activeHeroSlide, setActiveHeroSlide] = useState(0)
  const [heroHovered, setHeroHovered] = useState(false)
  const [heroFocused, setHeroFocused] = useState(false)
  const [openFaq, setOpenFaq] = useState(0)
  const [expandStory, setExpandStory] = useState(false)
  const [contactInterest, setContactInterest] = useState('demo')
  const [showAllFeatures, setShowAllFeatures] = useState(false)
  const [showAllSteps, setShowAllSteps] = useState(false)
  const [creditPricing, setCreditPricing] = useState(null)
  const [creditPricingError, setCreditPricingError] = useState(false)
  const heroSlides = [
    { type: 'dashboard', label: 'School dashboard', title: 'See your workspace' },
    { type: 'image', label: 'Campus life', title: 'Students learning', image: '/images/sunny-hillside-school-campus.webp', thumbnail: '/images/sunny-hillside-school-campus-thumb.webp', alt: 'Students studying together on a sunny school campus in Nigeria' },
    { type: 'image', label: 'Teaching & learning', title: 'Classroom moments', image: '/images/pexels-ron-lach-10638065.webp', thumbnail: '/images/pexels-ron-lach-10638065-thumb.webp', alt: 'Students engaged in collaborative learning activities' },
    { type: 'image', label: 'School community', title: 'Growing together', image: '/images/pexels-ron-lach-10638070.webp', thumbnail: '/images/pexels-ron-lach-10638070-thumb.webp', alt: 'Educational environment fostering student growth and development' },
    { type: 'image', label: 'Learning spaces', title: 'Modern education', image: '/images/pexels-kwakugriffn-14554003.webp', thumbnail: '/images/pexels-kwakugriffn-14554003-thumb.webp', alt: 'Contemporary learning spaces supporting educational excellence' },
  ]
  const visibleFeatures = showAllFeatures ? productFeatures : productFeatures.slice(0, 4)
  const visibleSteps = showAllSteps ? getStartedSteps : getStartedSteps.slice(0, 4)
  const navItems = [['About Us', '#about'], ['Our Inspiration', '#inspiration'], ['Features', '#features'], ['Pricing', '#pricing'], ['Offline CBT', '#offline-cbt'], ['How It Works', '#how-it-works'], ['Contact', '#contact']]
  function goTo(id) { setMenuOpen(false); document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }

  useEffect(() => {
    if (heroHovered || heroFocused || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const timer = window.setInterval(() => setActiveHeroSlide((slide) => (slide + 1) % heroSlides.length), 6000)
    return () => window.clearInterval(timer)
  }, [heroHovered, heroFocused, heroSlides.length])

  useEffect(() => {
    let active = true
    apiRequest('billing/public-pricing/')
      .then((result) => { if (active) setCreditPricing(result) })
      .catch(() => { if (active) setCreditPricingError(true) })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const sections = document.querySelectorAll('.company-section, .company-trust-strip, .company-onboarding-promo, .company-hero-copy, .company-hero-visual')
    if (!('IntersectionObserver' in window) || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible')
          observer.unobserve(entry.target)
        }
      })
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' })
    sections.forEach((section) => { section.classList.add('scroll-reveal'); observer.observe(section) })
    return () => observer.disconnect()
  }, [])

  return <main className="company-site" id="home">
    <header className="company-header"><a className="company-home-brand" href="#home" onClick={(e) => { e.preventDefault(); goTo('home') }} aria-label="EDUstacked home"><BrandMark /></a>
      <button className="company-menu-toggle" type="button" aria-expanded={menuOpen} aria-controls="company-navigation" onClick={() => setMenuOpen((value) => !value)}><span>{menuOpen ? 'Close' : 'Menu'}</span><b className={menuOpen ? 'menu-icon is-open' : 'menu-icon'} aria-hidden="true"><i /><i /><i /></b></button>
      <nav id="company-navigation" className={menuOpen ? 'company-nav is-open' : 'company-nav'} aria-label="Main navigation">
        <a href="#home" onClick={() => setMenuOpen(false)}>Home</a>{navItems.map(([label, href]) => <a href={href} key={href} onClick={() => setMenuOpen(false)}>{label}</a>)}
        <button className="company-login" type="button" onClick={onLogin}>Login</button><button className="company-button company-button-primary company-nav-cta" type="button" onClick={onSignup}>Register Your School</button>
      </nav>
    </header>

    <section className="company-hero" aria-labelledby="company-hero-title"><div className="company-hero-copy"><p className="company-kicker">SCHOOL MANAGEMENT, MADE CLEARER</p><h1 id="company-hero-title">More time for the work that <em>moves schools forward.</em></h1><p className="company-hero-description">EDUstacked is a school management workspace for owners, principals, administrators, and teachers across Nigeria. Bring everyday school records and academic workflows into one organized place.</p>
      <div className="company-hero-actions"><button className="company-button company-button-primary" onClick={onSignup}>Register Your School <span aria-hidden="true">↗</span></button><a className="company-button company-button-secondary" href="#explore">Explore the Platform <span aria-hidden="true">↓</span></a></div>
      <button className="company-demo-link" onClick={() => goTo('contact')}>Prefer a walkthrough? <span>Request a demo →</span></button>
      <button className="company-training-link" onClick={() => goTo('assisted-onboarding')}>Need help training your staff? <span>See one-time training from ₦15,000 →</span></button>
      <div className="company-hero-proof"><span>For Nigerian primary and secondary schools</span><span>School-level access controls</span><span>Set up at your own pace</span></div>
    </div><div className="company-hero-visual"><div className="hero-orbit hero-orbit-one"/><div className="hero-orbit hero-orbit-two"/><div className="hero-showcase" onMouseEnter={() => setHeroHovered(true)} onMouseLeave={() => setHeroHovered(false)} onFocusCapture={() => setHeroFocused(true)} onBlurCapture={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setHeroFocused(false) }}>
      <div className="hero-showcase-window"><div className="hero-slide-grid" style={{ transform: `translateX(-${activeHeroSlide * 20}%)` }}>
        {heroSlides.map((slide, index) => <div key={index} className={`hero-slide hero-${slide.type}-slide`} aria-hidden={activeHeroSlide !== index} inert={activeHeroSlide !== index}>
          {slide.type === 'dashboard' ? <PreviewWindow kind="dashboard" /> : <figure className="hero-image-frame"><img src={slide.image} alt={slide.alt} loading={index === activeHeroSlide ? 'eager' : 'lazy'} fetchPriority={index === activeHeroSlide ? 'high' : 'low'} decoding="async" /></figure>}
        </div>)}
      </div></div>
      <div className="hero-slide-controls" role="group" aria-label="Hero showcase slides"><span>{heroSlides[activeHeroSlide].label}</span>{heroSlides.map((slide, index) => <button key={index} className={activeHeroSlide === index ? 'is-active' : ''} type="button" aria-label={`Show ${slide.label}`} aria-pressed={activeHeroSlide === index} onClick={() => setActiveHeroSlide(index)} />)}</div>
      <div className="hero-image-choices" role="group" aria-label="School photo previews">{heroSlides.map((slide, index) => slide.type === 'image' && <button key={slide.image} type="button" className={activeHeroSlide === index ? 'is-active' : ''} aria-label={`Show ${slide.label}`} aria-pressed={activeHeroSlide === index} onClick={() => setActiveHeroSlide(index)}><img src={slide.thumbnail} alt="" loading="lazy" decoding="async" /><span>{slide.label}</span></button>)}</div>
    </div></div></section>

    <div className="company-trust-strip"><span>One school workspace</span><i/><span>Role-based access</span><i/><span>Guided setup</span><i/><span>Built step by step</span></div>

    <section id="assisted-onboarding" className="company-onboarding-promo" aria-labelledby="onboarding-promo-title"><div className="onboarding-promo-copy"><p className="company-kicker">OPTIONAL · ONE-TIME STAFF TRAINING</p><h2 id="onboarding-promo-title">Get your school team confidently started.</h2><p>We’ll guide your administrators and staff through school setup, staff access, attendance, assessments, and report-card workflows.</p><small>Training is optional and separate from report-card credits. We’ll confirm availability and payment steps before booking.</small></div><div className="onboarding-promo-options"><article><span>REMOTE TRAINING</span><strong>₦15,000</strong><small>One-time fee · includes staff training</small></article><article><span>ON-SITE TRAINING</span><strong>₦30,000</strong><small>One-time fee · school covers transport</small></article><button className="company-button onboarding-promo-cta" type="button" onClick={() => { setContactInterest('onboarding'); goTo('contact') }}>Request assisted onboarding <span aria-hidden="true">↗</span></button></div></section>

    <section id="about" className="company-section company-about"><div className="company-section-intro"><p className="company-kicker">ABOUT {companyContent.name.toUpperCase()}</p><h2>Tools that make the school day easier to organize.</h2></div><div className="company-about-copy"><p>{companyContent.background}</p><p>{companyContent.whatWeDo}</p><p><strong>Who we serve:</strong> {companyContent.serves}</p></div>
      <details className="company-purpose-details"><summary>Our mission, vision, and values <span aria-hidden="true">+</span></summary><div className="company-purpose-grid"><article><span>OUR MISSION</span><h3>{companyContent.mission}</h3></article><article><span>OUR VISION</span><h3>{companyContent.vision}</h3></article><article><span>OUR VALUES</span><div className="company-values">{companyContent.values.map((value) => <b key={value}>{value}</b>)}</div></article></div></details>
    </section>

    <section id="inspiration" className="company-section company-inspiration"><div className="inspiration-mark" aria-hidden="true">“</div><div><p className="company-kicker">THE STORY BEHIND THE WORK</p><h2>Why We Built This Platform</h2><p className="inspiration-lead">Running a school means balancing many important details. Too often, those details live in paperwork, spreadsheets, and processes that do not speak to one another.</p><button type="button" className="story-expand-button" aria-expanded={expandStory} onClick={() => setExpandStory(!expandStory)}>{expandStory ? 'Show less' : 'Learn more'}</button>{expandStory && <div className="story-content"><p>Student records, staff information, attendance, academic results, and report cards all need careful attention. When information is difficult to find, school leaders have less visibility, and teachers spend more time organizing than supporting learning.</p><p>EDUstacked is being built to bring these school workflows together in a clear, approachable workspace. School owners and principals can make decisions with organized information; teachers can focus on the academic work assigned to them; and administrators can keep everyday operations moving without unnecessary complexity.</p><p className="inspiration-note">We are building this platform incrementally and sharing its capabilities as they become available.</p></div>}</div></section>

    <section id="features" className="company-section company-features"><div className="company-section-heading"><div><p className="company-kicker">A CLEARER WAY TO WORK</p><h2>School operations, connected.</h2><p>Explore features currently implemented in the EDUstacked workspace.</p></div><button className="company-text-cta" onClick={onSignup}>Set up a school workspace ↗</button></div><div className="company-feature-grid">{visibleFeatures.map((feature) => <article className="company-feature-card" key={feature.title}><span className="feature-number">{feature.icon}</span><h3>{feature.title}</h3><p>{feature.text}</p><span className="feature-availability">Available in the school workspace</span></article>)}</div><div className="company-grid-toggle-wrap"><button type="button" className="company-grid-toggle" aria-expanded={showAllFeatures} onClick={() => setShowAllFeatures((value) => !value)}>{showAllFeatures ? 'Show fewer features' : `Explore all ${productFeatures.length} features`}<span aria-hidden="true">{showAllFeatures ? '↑' : '↓'}</span></button></div></section>

    <section id="offline-cbt" className="company-section company-offline-cbt"><div className="offline-cbt-copy"><p className="company-kicker">OPTIONAL · SEPARATELY LICENSED</p><h2>Offline CBT for school exams, even when the internet drops.</h2><p>Prepare question banks and examinations in EDUstacked, then run exams on a school local network. Student submissions can synchronize to the central school workspace when internet access returns.</p><p>Offline CBT is an add-on service with its own license and student capacity. It is separate from the core school management workspace and report-card credits.</p><div className="offline-cbt-points"><span>✓ Local-network exam sessions</span><span>✓ Central result review after sync</span><span>✓ Staff-controlled question and exam setup</span></div><div className="company-hero-actions"><button className="company-button company-button-primary" onClick={() => goTo('contact')}>Ask about Offline CBT <span aria-hidden="true">↗</span></button><button className="company-button company-button-secondary" onClick={onSignup}>Create a school workspace</button></div><small>Online purchase and license activation are not available yet. Contact EDUstacked for licensing information.</small></div><div className="offline-cbt-card"><span className="offline-cbt-icon" aria-hidden="true">CBT</span><p>DESIGNED FOR SCHOOL LANs</p><h3>Prepare online.<br />Run exams locally.<br />Sync results later.</h3><div className="offline-cbt-flow"><span>Question bank</span><i>→</i><span>Local exam</span><i>→</i><span>Synced results</span></div></div></section>

    <section id="explore" className="company-section company-explore"><div className="company-section-heading"><div><p className="company-kicker">TAKE A CLOSER LOOK</p><h2>Explore the Platform</h2><p>Choose a workspace to see an illustrative preview. These interface illustrations use sample data; they are not screenshots from a live school account.</p></div><span className="preview-legend">Illustrative interface previews</span></div>
      <div className="product-tour"><div className="product-tour-tabs" role="tablist" aria-label="Product interface previews">{productScreens.map((screen) => <button key={screen.key} type="button" role="tab" aria-selected={screen.key === activeScreen.key} onClick={() => setActiveScreen(screen)}>{screen.title}</button>)}</div><div className="product-tour-detail" role="tabpanel"><div className="product-tour-caption"><span>PRODUCT PREVIEW</span><h3>{activeScreen.title}</h3><p>{activeScreen.description}</p></div><PreviewWindow key={activeScreen.key} kind={activeScreen.kind} compact /></div></div>
    </section>
    <section id="pricing" className="company-section company-pricing" aria-labelledby="company-pricing-title"><div className="company-section-heading"><div><p className="company-kicker">REPORT-CARD CREDITS</p><h2 id="company-pricing-title">Simple, visible pricing.</h2><p>Choose termly or full-session coverage. The rates below come from the same settings used for school checkout.</p></div></div><div className="company-pricing-layout"><div className="company-pricing-main"><div className="company-pricing-tiers" aria-live="polite">{creditPricing?.tiers?.length ? creditPricing.tiers.map((tier) => <article className="company-pricing-tier" key={tier.id}><span>{Number(tier.min_credits).toLocaleString()}{tier.max_credits == null ? '+' : `–${Number(tier.max_credits).toLocaleString()}`} credits</span><strong>{formatNaira(tier.unit_price_minor)}</strong><small>per report-card credit</small></article>) : <p className="company-pricing-loading" role="status">{creditPricingError ? 'Current rates will appear in the school billing area before payment.' : 'Loading current rates…'}</p>}</div><p className="company-pricing-note">One credit is used for a student’s first finalized report card in a school, academic session, and term.{creditPricing?.full_session_discount_basis_points > 0 ? ` A ${Number(creditPricing.full_session_discount_basis_points) / 100}% full-session discount may apply when the purchase covers the session’s three terms.` : ''} Exact checkout totals are confirmed before payment.</p></div><aside className="company-pricing-offer"><span>LIMITED GRANDFATHERED OFFER</span><h3>{creditPricing?.grandfathered_offer?.school_limit || 2} schools · up to {creditPricing?.grandfathered_offer?.active_student_limit || 100} active students</h3><strong>{formatNaira(creditPricing?.grandfathered_offer?.unit_price_minor || 10_000)} per credit</strong><p>Available to the first two schools approved for the offer. It applies to the school’s first successful termly credit purchase only; later purchases use the standard rates.</p><button className="company-button company-button-primary" type="button" onClick={onSignup}>Register your school <span aria-hidden="true">↗</span></button></aside></div></section>
    <section id="how-it-works" className="company-section company-steps"><div className="company-section-heading"><div><p className="company-kicker">SCHOOL ONBOARDING</p><h2>How to Get Started</h2><p>Register independently, verify your account, and build your workspace as you go.</p></div><button className="company-button company-button-primary" onClick={onSignup}>Register Your School</button></div><div className="company-step-grid">{visibleSteps.map((step, index) => <article className="company-step-card" key={step.title}><div className="step-card-top"><span>{String(index + 1).padStart(2, '0')}</span><i aria-hidden="true">{index < getStartedSteps.length - 1 ? '↘' : '✓'}</i></div><PreviewWindow kind={step.kind} compact /><h3>{step.title}</h3><p>{step.text}</p><div className="step-tip"><b>Helpful tip</b><span>{step.tip}</span></div></article>)}</div><div className="company-grid-toggle-wrap"><button type="button" className="company-grid-toggle" aria-expanded={showAllSteps} onClick={() => setShowAllSteps((value) => !value)}>{showAllSteps ? 'Show fewer steps' : `View all ${getStartedSteps.length} setup steps`}<span aria-hidden="true">{showAllSteps ? '↑' : '↓'}</span></button></div><div className="company-verification-note"><span className="security-symbol">✓</span><div><strong>Email verification and school verification are different.</strong><p>Verifying the administrator’s email confirms access to that email account. Platform review separately determines the school’s verification status. Basic school setup can continue while that review is pending.</p></div></div></section>

    <section className="company-section company-security"><div className="security-copy"><p className="company-kicker">ACCESS WITH CARE</p><h2>School information stays in the right school context.</h2><p>EDUstacked applies access checks in the backend so school records are served through an authenticated school membership. School roles determine which actions a user can perform, and sensitive academic workflows have controlled access.</p><p>These are implemented access-control measures. We do not make claims here about certifications, encryption coverage, backups, or regulatory compliance.</p></div><div className="security-cards"><article><span>01</span><h3>School-level data separation</h3><p>Protected school records are scoped to the user's authorized school.</p></article><article><span>02</span><h3>Role-based permissions</h3><p>Owners, administrators, principals, teachers, and other staff receive different access.</p></article><article><span>03</span><h3>Controlled academic actions</h3><p>Assessment review and publication follow authorized workflows.</p></article></div></section>

    <section className="company-section company-faq"><div className="company-section-heading"><div><p className="company-kicker">GOOD TO KNOW</p><h2>Frequently Asked Questions</h2></div></div><div className="faq-list">{faqs.map(([question, answer], index) => <article className={openFaq === index ? 'faq-item open' : 'faq-item'} key={question}><h3><button type="button" aria-expanded={openFaq === index} onClick={() => setOpenFaq((current) => current === index ? -1 : index)}>{question}<span>{openFaq === index ? '−' : '+'}</span></button></h3>{openFaq === index && <p>{answer}</p>}</article>)}</div></section>

    <section id="contact" className="company-section company-contact"><div className="contact-copy"><p className="company-kicker">LET’S TALK ABOUT YOUR SCHOOL</p><h2>See how your school could get started.</h2><p>Tell us what you would like to explore. We’ll use the details you provide to follow up about a product walkthrough or onboarding.</p><div className="contact-details"><div><span>COMPANY EMAIL</span><a href={`mailto:${companyContent.email}`}>{companyContent.email}</a></div><div><span>SUPPORT PHONE</span><strong>{companyContent.phone}</strong></div><div><span>OFFICE</span><strong>{companyContent.address}</strong></div><div><span>SOCIAL CHANNELS</span><strong>{Object.entries(companyContent.socials).map(([platform, profile]) => `${platform}: ${profile}`).join(' · ')}</strong></div></div><p className="contact-placeholder-note">Email <a href={`mailto:${companyContent.email}`}>{companyContent.email}</a> for company inquiries. Support phone, office, and social profiles will be added when confirmed.</p></div><div className="contact-form-wrap"><h3>{contactInterest === 'onboarding' ? 'Request assisted onboarding' : contactInterest === 'both' ? 'Request a demo and onboarding' : 'Request a demo'}</h3><p>We’ll confirm your session date and payment steps before booking. On-site transport is paid by the school.</p><DemoForm interest={contactInterest} onInterestChange={setContactInterest} /></div></section>

    <footer className="company-footer"><div className="footer-main"><div className="footer-brand-column"><a href="#home" onClick={(e) => { e.preventDefault(); goTo('home') }} aria-label="EDUstacked home"><BrandMark /></a><p>{companyContent.description}</p></div><div className="footer-link-column"><strong>EXPLORE</strong><a href="#about">About Us</a><a href="#inspiration">Our Inspiration</a><a href="#features">Features</a><a href="#how-it-works">How It Works</a></div><div className="footer-link-column"><strong>GET STARTED</strong><button onClick={onSignup}>Register Your School</button><button onClick={onLogin}>Login</button><button onClick={() => goTo('contact')}>Request a Demo</button></div><div className="footer-link-column"><strong>INFORMATION</strong><a href="/privacy">Privacy Policy <small>Draft</small></a><a href="/terms">Terms of Service <small>Draft</small></a><a href="#contact">Contact</a></div></div><div className="footer-legal"><span>© {new Date().getFullYear()} {companyContent.legalName}. All rights reserved.</span><span>Company registration details will be added when available.</span></div></footer>
    <a className="whatsapp-float" href={`https://wa.me/234${companyContent.phone.replace(/\D/g, '').replace(/^0/, '')}?text=${encodeURIComponent('Hello EDUstacked, I would like to learn more about your school management platform.')}`} target="_blank" rel="noopener noreferrer" aria-label="Contact EDUstacked on WhatsApp">
      <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M16.02 3A12.9 12.9 0 0 0 4.9 22.43L3.2 28.7l6.42-1.68A12.9 12.9 0 1 0 16.02 3Zm0 23.48a10.5 10.5 0 0 1-5.35-1.46l-.38-.22-3.81 1 1.02-3.71-.25-.39a10.53 10.53 0 1 1 8.77 4.78Zm5.78-7.9c-.32-.16-1.9-.94-2.2-1.05-.3-.11-.51-.16-.72.16-.22.32-.83 1.05-1.02 1.26-.19.22-.38.24-.7.08-.33-.16-1.37-.5-2.61-1.6-.97-.86-1.62-1.92-1.81-2.25-.19-.32-.02-.5.14-.66.15-.14.33-.38.49-.57.16-.19.22-.33.33-.54.1-.21.05-.4-.03-.56-.08-.16-.73-1.75-1-2.4-.27-.64-.54-.54-.73-.55h-.62c-.22 0-.57.08-.87.4-.3.33-1.14 1.11-1.14 2.7s1.17 3.14 1.33 3.36c.16.21 2.3 3.51 5.58 4.92.78.33 1.39.53 1.86.68.78.25 1.5.21 2.06.13.63-.1 1.9-.78 2.17-1.54.27-.76.27-1.41.19-1.55-.08-.14-.3-.22-.63-.38Z"/></svg>
      <span><strong>Chat with us</strong><small>We’re on WhatsApp</small></span>
    </a>
    <a className="chat-bot-button" href="https://engrdotman.app.n8n.cloud/webhook/493bf72a-de21-4f3a-8f3a-61fbe98c235d/chat" target="_blank" rel="noopener noreferrer" aria-label="Open the EDUstacked Assistant">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.25c-4.83 0-8.75 3.43-8.75 7.66 0 2.2 1.1 4.18 2.87 5.57l-.69 3.27a.65.65 0 0 0 .91.72l3.88-1.68c.58.12 1.18.18 1.78.18 4.83 0 8.75-3.43 8.75-7.66S16.83 3.25 12 3.25Zm-4.15 8.1a1.15 1.15 0 1 1 0-2.3 1.15 1.15 0 0 1 0 2.3Zm4.15 0a1.15 1.15 0 1 1 0-2.3 1.15 1.15 0 0 1 0 2.3Zm4.15 0a1.15 1.15 0 1 1 0-2.3 1.15 1.15 0 0 1 0 2.3Z"/></svg>
      <span>EDUstacked Assistant</span>
    </a>
  </main>
}
