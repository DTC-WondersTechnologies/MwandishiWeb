import React from 'react';
import { Link } from 'react-router-dom';
import { useLang, useTheme } from '../context.jsx';
import { TEMPLATES } from '../lib/store.js';
import TemplatePreview, { useLinkFor } from '../components/TemplatePreview.jsx';
import SplitText from '../components/SplitText.jsx';
import logoUrl from '../assets/images/logo-leaf.png';

// Marketing copy lives in i18n.js; these tables only carry layout metadata.
const STATS = [
  ['lp.s1v', 'lp.s1l', 'ti-layout-grid'],
  ['lp.s2v', 'lp.s2l', 'ti-language'],
  ['lp.s3v', 'lp.s3l', 'ti-file-type-pdf'],
  ['lp.s4v', 'lp.s4l', 'ti-lock'],
];

const FEATURES = [
  ['ti-message-circle-2', 'lp.f1t', 'lp.f1s'],
  ['ti-forms', 'lp.f2t', 'lp.f2s'],
  ['ti-eye', 'lp.f3t', 'lp.f3s'],
  ['ti-target-arrow', 'lp.f4t', 'lp.f4s'],
  ['ti-download', 'lp.f5t', 'lp.f5s'],
  ['ti-mail', 'lp.f6t', 'lp.f6s'],
  ['ti-brand-whatsapp', 'lp.f7t', 'lp.f7s'],
  ['ti-shield-lock', 'lp.f8t', 'lp.f8s'],
];

// The core message: Mwandishi AI writes two documents, not one.
const CAN_WRITE = [
  ['ti-file-text', 'lp.c1t', 'lp.c1s'],
  ['ti-mail', 'lp.c2t', 'lp.c2s'],
  ['ti-copy', 'lp.c3t', 'lp.c3s'],
];

const STEPS = [
  ['lp.d1t', 'lp.d1s'],
  ['lp.d2t', 'lp.d2s'],
  ['lp.d3t', 'lp.d3s'],
  ['lp.d4t', 'lp.d4s'],
];

const FAQS = [
  ['lp.q1', 'lp.a1'],
  ['lp.q2', 'lp.a2'],
  ['lp.q3', 'lp.a3'],
  ['lp.q4', 'lp.a4'],
  ['lp.q5', 'lp.a5'],
  ['lp.q6', 'lp.a6'],
  ['lp.q7', 'lp.a7'],
  ['lp.q8', 'lp.a8'],
  ['lp.q9', 'lp.a9'],
];

// Extra utilities shown in the Products dropdown. Add new tools here:
// give each an i18n label/description key, a Tabler icon and its destination.
const TOOLS = [
  { key: 'studio', labelKey: 'lp.toolStudio', icon: 'ti-file-type-pdf', to: '/studio' },
];

// Template names, descriptions and previews come from the store via
// TemplatePreview, so this page can never drift from /templates.
function SectionHead({ eyebrow, title, sub, center }) {
  return (
    <div className={`mb-5${center ? ' text-center' : ''}`}>
      {eyebrow ? <div className="lp-eyebrow">{eyebrow}</div> : null}
      <h2 className="lp-h2">{title}</h2>
      {sub ? <p className="lp-sub2 mb-0 mx-auto">{sub}</p> : null}
    </div>
  );
}

export default function Landing() {
  const { t, lang, setLang } = useLang();
  const { theme, toggle } = useTheme();
  // Beat split for the headline: animate up to the first comma, pause, then continue.
  const h1Comma = t('lp.h1a').indexOf(',');
  const [openFaq, setOpenFaq] = React.useState(0);
  const [toolsOpen, setToolsOpen] = React.useState(false);
  const toolsRef = React.useRef(null);
  const toolsHoverTimer = React.useRef(null);

  // Close the Products dropdown on outside click or Escape (Bootstrap's JS is not
  // loaded, so the open/close state lives here).
  React.useEffect(() => {
    if (!toolsOpen) return undefined;
    const onDocClick = (e) => {
      if (toolsRef.current && !toolsRef.current.contains(e.target)) setToolsOpen(false);
    };
    const onKey = (e) => { if (e.key === 'Escape') setToolsOpen(false); };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [toolsOpen]);

  // Hover intent: open immediately, close after a short grace period so the
  // pointer can cross the gap between the trigger and the menu.
  const openTools = () => {
    if (toolsHoverTimer.current) clearTimeout(toolsHoverTimer.current);
    setToolsOpen(true);
  };
  const closeToolsSoon = () => {
    if (toolsHoverTimer.current) clearTimeout(toolsHoverTimer.current);
    toolsHoverTimer.current = setTimeout(() => setToolsOpen(false), 160);
  };
  React.useEffect(() => () => {
    if (toolsHoverTimer.current) clearTimeout(toolsHoverTimer.current);
  }, []);

  // The landing page is a teaser: show the first few, send the rest to
  // /templates, which lists every format with filters and a full preview.
  const tpls = TEMPLATES.slice(0, 3);

  return (
    <div className="lp">
      {/* ---------------------------------------------------------------- nav */}
      <nav className="lp-nav py-2">
        <div className="container-fluid px-3 px-sm-4 px-xl-5">
          <div className="d-flex align-items-center justify-content-between gap-3">
            <Link to="/" className="navbar-brand">
              <img src={logoUrl} alt="" width="26" />
              <span>{t('lp.fTitle')}</span>
            </Link>
            <div className="d-none d-lg-flex align-items-center gap-2 gap-xl-3">
              <a className="nav-link" href="#features">{t('lp.features')}</a>
              <a className="nav-link" href="#how">{t('lp.how')}</a>
              <a className="nav-link" href="#templates">{t('lp.tpl')}</a>
              <div
                className="dropdown"
                ref={toolsRef}
                onMouseEnter={openTools}
                onMouseLeave={closeToolsSoon}
              >
                <button
                  type="button"
                  className="nav-link lp-nav-toggle d-flex align-items-center gap-1"
                  onClick={() => setToolsOpen((v) => !v)}
                  aria-haspopup="true"
                  aria-expanded={toolsOpen}
                >
                  <span>{t('lp.products')}</span>
                  <i className="ti ti-chevron-down lp-caret" aria-hidden="true"></i>
                </button>
                <div
                  className={`dropdown-menu dropdown-menu-end p-2${toolsOpen ? ' show' : ''}`}
                  style={{ left: 'auto', right: 0 }}
                >
                  {TOOLS.map((tool) => (tool.soon ? (
                    <span
                      key={tool.key}
                      className="dropdown-item d-flex align-items-center gap-2 rounded disabled"
                      aria-disabled="true"
                    >
                      <i className={`ti ${tool.icon}`} aria-hidden="true"></i>
                      <span className="flex-grow-1">{t(tool.labelKey)}</span>
                      <span className="badge bg-secondary-subtle text-secondary fw-normal">{t('nav.soon')}</span>
                    </span>
                  ) : (
                    <Link
                      key={tool.key}
                      className="dropdown-item d-flex align-items-center gap-2 rounded"
                      to={tool.to}
                      onClick={() => setToolsOpen(false)}
                    >
                      <i className={`ti ${tool.icon}`} aria-hidden="true"></i>
                      <span>{t(tool.labelKey)}</span>
                    </Link>
                  )))}
                </div>
              </div>
              <Link className="nav-link" to="/pricing">{t('nav.pricing')}</Link>
            </div>
            <div className="d-flex align-items-center gap-2">
              <div className="btn-group btn-group-sm" role="group" aria-label="Language switcher">
                {['EN', 'SW'].map((code) => {
                  const active = lang.toUpperCase() === code;
                  return (
                    <button
                      key={code}
                      type="button"
                      onClick={() => setLang(code)}
                      aria-pressed={active}
                      className={`btn lp-lang ${active ? 'btn-primary' : 'btn-outline-secondary'}`}
                    >
                      {code}
                    </button>
                  );
                })}
              </div>
              <button
                type="button"
                className="btn btn-sm btn-ghost-secondary"
                onClick={toggle}
                title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
                aria-label="Toggle theme"
              >
                <i className={`ti ${theme === 'dark' ? 'ti-sun' : 'ti-moon'}`}></i>
              </button>
              <Link to="/new-cv" className="btn btn-sm btn-primary">
                <span>{t('lp.open')}</span>
              </Link>
            </div>
          </div>
        </div>
      </nav>

      {/* --------------------------------------------------------------- hero */}
      <header className="lp-hero">
        <div className="container">
          <div className="row align-items-center g-5">
            <div className="col-12 col-lg-7">
              <h1 className="lp-title">
                {t('lp.h1aPre')}{' '}
                <SplitText
                  text={t('lp.h1a')}
                  tag="span"
                  className="lp-h1a"
                  loop
                  loopDelay={2.5}
                  pauseAfter={h1Comma > 0 ? h1Comma : null}
                  pauseFor={0.15}
                  delay={25}
                  duration={0.6}
                  ease="power3.out"
                  splitType="chars"
                  from={{ opacity: 0, y: 40 }}
                  to={{ opacity: 1, y: 0 }}
                  threshold={0.1}
                  rootMargin="-100px"
                  textAlign="left"
                />
                <br />
                <em>{t('lp.h1b')}</em>
              </h1>
              <p className="lp-lead mb-4">{t('lp.sub')}</p>
              <div className="d-flex flex-wrap gap-2 mb-3">
                <Link to="/new-cv/mwandishi-ai" className="btn btn-primary btn-lg">
                  <i className="ti ti-sparkles"></i>
                  <span className="ms-1">{t('lp.ctaMain')}</span>
                </Link>
                <Link to="/templates" className="btn btn-outline-secondary btn-lg">
                  <i className="ti ti-layout-grid"></i>
                  <span className="ms-1">{t('lp.ctaAlt')}</span>
                </Link>
              </div>
              <Link to="/new-cv/manual" className="small text-secondary text-decoration-none">
                {t('lp.ctaManual')}
              </Link>
            </div>
            <div className="col-12 col-lg-5">
              <div className="lp-preview">
                <div className="lp-pv-head">
                  <div>
                    <div className="lp-pv-name">Joseph Mwakalinga</div>
                    <div className="lp-pv-role">IT Support Officer</div>
                  </div>
                  <div className="text-end">
                    <div className="lp-pv-contact">+255 754 000 000</div>
                    <div className="lp-pv-contact">joseph@example.co.tz</div>
                  </div>
                </div>
                <div className="lp-pv-sec">PROFESSIONAL SUMMARY</div>
                <div className="lp-pv-line w-90" />
                <div className="lp-pv-line w-75" />
                <div className="lp-pv-sec">WORK EXPERIENCE</div>
                <div className="lp-pv-line w-60" />
                <div className="lp-pv-line w-90" />
                <div className="lp-pv-sec">EDUCATION</div>
                <div className="lp-pv-line w-75" />
                <div className="lp-pv-sec">SKILLS</div>
                <div className="d-flex gap-2 mt-2">
                  <span className="tag">Networking</span>
                  <span className="tag">Windows</span>
                  <span className="tag">Helpdesk</span>
                </div>
              </div>
            </div>
          </div>

          <div className="row g-4 mt-4 pt-3">
            {STATS.map(([v, l, icon]) => (
              <div className="col-6 col-lg-3" key={v}>
                <div className="lp-stat">
                  <div className="v"><i className={`ti ${icon} me-2 text-primary`}></i>{t(v)}</div>
                  <div className="l">{t(l)}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </header>

      {/* ---------------------------------------------------------- features */}
      <section className="lp-section lp-section-alt" id="features">
        <div className="container">
          <SectionHead eyebrow={t('lp.features')} title={t('lp.featT')} sub={t('lp.featS')} center />
          <div className="row g-4">
            {FEATURES.map(([icon, title, body]) => (
              <div className="col-12 col-sm-6 col-lg-4" key={title}>
                <div className="lp-card">
                  <span className="ic"><i className={`ti ${icon}`}></i></span>
                  <h3>{t(title)}</h3>
                  <p>{t(body)}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ------------------------------------------------- what the AI writes */}
      <section className="lp-section" id="can">
        <div className="container">
          <SectionHead eyebrow={t('lp.navCan')} title={t('lp.canT')} sub={t('lp.canS')} center />
          <div className="row g-4">
            {CAN_WRITE.map(([icon, title, body]) => (
              <div className="col-12 col-md-4" key={title}>
                <div className="lp-card">
                  <span className="ic"><i className={`ti ${icon}`}></i></span>
                  <h3>{t(title)}</h3>
                  <p>{t(body)}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* -------------------------------------------------------------- how */}
      <section className="lp-section lp-section-alt" id="how">
        <div className="container">
          <SectionHead eyebrow={t('lp.how')} title={t('lp.howT')} sub={t('lp.howS')} />
          <div className="row g-4">
            {STEPS.map(([title, body], i) => (
              <div className="col-12 col-sm-6 col-lg-3" key={title}>
                <div className="lp-step">
                  <span className="n">{i + 1}</span>
                  <h3>{t(title)}</h3>
                  <p>{t(body)}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* --------------------------------------------------------- templates */}
      <section className="lp-section" id="templates">
        <div className="container">
          <SectionHead
            eyebrow={t('lp.tpl')}
            title={t('lp.tplT')}
            sub={t('lp.tplS')}
            center
          />
          <div className="row g-4">
            {tpls.map((x) => (
              <div className="col-12 col-sm-6 col-lg-4" key={x.slug}>
                <Link to={useLinkFor(x)} className="lp-tpl">
                  <TemplatePreview tpl={x} className="cv-frame cv-frame-sm mb-3" />
                  <h3>{x.name}</h3>
                  <p>{x.desc}</p>
                  <div className="tags">
                    {(x.badges || []).map((b) => <span className="tag" key={b}>{b}</span>)}
                  </div>
                  <div className="best">
                    {t('tpl.bestfor')} <b>{x.best}</b>
                  </div>
                </Link>
              </div>
            ))}
          </div>
          <div className="text-center mt-4">
            <Link to="/templates" className="btn btn-outline-secondary">
              <i className="ti ti-layout-grid"></i>
              <span className="ms-1">
                {t('lp.tplCta')} ({TEMPLATES.length})
              </span>
            </Link>
          </div>
        </div>
      </section>

      {/* ----------------------------------------------------------- privacy */}
      <section className="lp-section pt-0">
        <div className="container">
          <div className="lp-band">
            <div className="row align-items-center g-4">
              <div className="col-12 col-lg-8">
                <h2>{t('lp.privT')}</h2>
                <p className="mb-0">{t('lp.privS')}</p>
                <div className="row g-3 mt-3">
                  {['lp.priv1', 'lp.priv2', 'lp.priv3'].map((k) => (
                    <div className="col-12 col-md-4" key={k}>
                      <div className="tick"><i className="ti ti-circle-check"></i>{t(k)}</div>
                    </div>
                  ))}
                </div>
                <Link to="/privacy" className="legal-link d-inline-block mt-3">
                  {t('lp.privLink')} <i className="ti ti-arrow-right"></i>
                </Link>
              </div>
              <div className="col-12 col-lg-4 text-lg-end">
                <Link to="/new-cv" className="btn btn-light btn-lg">
                  <i className="ti ti-arrow-right"></i>
                  <span className="ms-1">{t('lp.ctaMain')}</span>
                </Link>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* --------------------------------------------------------------- faq */}
      <section className="lp-section pt-0" id="faq">
        <div className="container">
          <SectionHead title={t('lp.faqT')} center />
          <div className="row justify-content-center">
            <div className="col-12 col-lg-9">
              <div className="lp-faq accordion" id="lpFaq">
                {FAQS.map(([q, a], i) => (
                  <div className="accordion-item" key={q}>
                    <h3 className="accordion-header">
                      <button
                        type="button"
                        className={`accordion-button${openFaq === i ? '' : ' collapsed'}`}
                        onClick={() => setOpenFaq(openFaq === i ? -1 : i)}
                        aria-expanded={openFaq === i}
                      >
                        {t(q)}
                      </button>
                    </h3>
                    {openFaq === i ? (
                      <div className="accordion-body">{t(a)}</div>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* --------------------------------------------------------------- cta */}
      <section className="lp-section pt-0">
        <div className="container">
          <div className="lp-cta">
            <h2>{t('lp.ctaT')}</h2>
            <p>{t('lp.ctaS')}</p>
            <div className="d-flex flex-wrap justify-content-center gap-2">
              <Link to="/new-cv/mwandishi-ai" className="btn btn-primary btn-lg">
                <i className="ti ti-sparkles"></i>
                <span className="ms-1">{t('lp.ctaBtn')}</span>
              </Link>
              <Link to="/new-cv/manual" className="btn btn-outline-secondary btn-lg">
                <i className="ti ti-forms"></i>
                <span className="ms-1">{t('lp.ctaManual')}</span>
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------ footer */}
      <footer className="lp-foot">
        <div className="container">
          <div className="row align-items-center g-3">
            <div className="col-12 col-md-6">
              <div className="d-flex align-items-center gap-2">
                <img src={logoUrl} alt="" width="22" />
                <strong>{t('lp.fTitle')}</strong>
                <span className="d-none d-sm-inline">· {t('lp.fTag')}</span>
              </div>
            </div>
            <div className="col-12 col-md-6 text-md-end">
              <Link to="/pricing" className="legal-link">{t('nav.pricing')}</Link>
              <span className="mx-2">·</span>
              <Link to="/privacy" className="legal-link">{t('lp.fPrivacy')}</Link>
              <span className="mx-2">·</span>
              <Link to="/terms" className="legal-link">{t('lp.fTerms')}</Link>
              <span className="mx-2">·</span>
              <span>{t('lp.fRights')} </span>
              <span>© 2026 </span>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
