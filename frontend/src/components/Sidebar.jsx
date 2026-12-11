import React from 'react';
import { NavLink, Link, useLocation } from 'react-router-dom';
import { useLang } from '../context.jsx';
import logoUrl from '../assets/images/logo-leaf.png';

function Item({ to, icon, labelKey, fallback, onNavigate, end }) {
  const { t } = useLang();
  return (
    <li>
      <NavLink to={to} end={end} onClick={onNavigate} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
        <i className={`ti ${icon}`}></i>
        <span className="nav-text">{t(labelKey) || fallback}</span>
      </NavLink>
    </li>
  );
}

// Studio categories are plain links, so active state has to account for the
// ?cat= query (NavLink only compares the pathname).
function CategoryItem({ to, icon, label, onNavigate, match }) {
  const location = useLocation();
  return (
    <li>
      <Link to={to} onClick={onNavigate} className={`nav-link${match(location) ? ' active' : ''}`}>
        <i className={`ti ${icon}`}></i>
        <span className="nav-text">{label}</span>
      </Link>
    </li>
  );
}

const PDF_TOOLS = [
  { to: '/studio/pdf/watermark', icon: 'ti-droplet', labelKey: 'studio.watermarkTitle' },
  { to: '/studio/pdf/convert', icon: 'ti-photo', labelKey: 'studio.imageTitle' },
  { to: '/studio/pdf/compress', icon: 'ti-arrows-minimize', labelKey: 'studio.compressTitle' },
];

// PDFs is a collapsible category: the row toggles the tool list, each tool
// links to its own endpoint.
function PdfCategoryItem({ onNavigate, collapsed }) {
  const { t } = useLang();
  const location = useLocation();
  const onPdfTool = location.pathname.startsWith('/studio/pdf');
  const [open, setOpen] = React.useState(onPdfTool);

  React.useEffect(() => {
    if (onPdfTool) setOpen(true);
  }, [onPdfTool]);

  return (
    <li>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className={`nav-link w-100 border-0 bg-transparent${onPdfTool ? ' active' : ''}`}
      >
        <i className="ti ti-file-type-pdf"></i>
        <span className="nav-text flex-grow-1 text-start">{t('studio.catPdf')}</span>
        {!collapsed ? (
          <i className={`ti ti-chevron-down nav-caret${open ? ' open' : ''}`} aria-hidden="true"></i>
        ) : null}
      </button>
      {open && !collapsed ? (
        <ul className="nav flex-column nav-sub">
          {PDF_TOOLS.map((tool) => (
            <li key={tool.to}>
              <Link
                to={tool.to}
                onClick={onNavigate}
                className={`nav-link${location.pathname === tool.to ? ' active' : ''}`}
              >
                <i className={`ti ${tool.icon}`}></i>
                <span className="nav-text">
                  <span className="d-block">{t(tool.labelKey)}</span>
                  <small className="d-block endpoint">{tool.to}</small>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

export default function Sidebar({ collapsed, mobileShow, onNavigate, onOpenSoon, onFeedback, onLogout, variant }) {
  const { t } = useLang();
  if (variant === 'admin') {
    return (
      <aside id="sidebar" className={`sidebar${collapsed ? ' collapsed' : ''}${mobileShow ? ' mobile-show' : ''}`}>
        <div className="logo-area">
          <NavLink to="/dashboard" className="d-inline-flex" onClick={onNavigate}>
            <img src={logoUrl} alt="" width="24" />
            <span className="logo-text ms-2 fw-bold text-primary">Mwandishi</span>
          </NavLink>
        </div>
        <ul className="nav flex-column">
          <li className="px-4 py-2"><small className="nav-text">{t('adm.admin')}</small></li>
          <Item to="/admin" end icon="ti-inbox" labelKey="adm.inbox" fallback="Feedback Inbox" onNavigate={onNavigate} />
          <Item to="/admin/status" icon="ti-activity" labelKey="adm.status" fallback="System Status" onNavigate={onNavigate} />
          <li className="mt-2 pt-2 border-top">
            <NavLink to="/dashboard" onClick={onNavigate} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              <i className="ti ti-arrow-left"></i>
              <span className="nav-text">{t('adm.back')}</span>
            </NavLink>
          </li>
        </ul>
      </aside>
    );
  }
  if (variant === 'studio') {
    return (
      <aside id="sidebar" className={`sidebar${collapsed ? ' collapsed' : ''}${mobileShow ? ' mobile-show' : ''}`}>
        <div className="logo-area">
          <NavLink to="/studio" className="d-inline-flex" onClick={onNavigate}>
            <img src={logoUrl} alt="" width="24" />
            <span className="logo-text ms-2 fw-bold text-primary">Mwandishi</span>
          </NavLink>
        </div>
        <ul className="nav flex-column">
          <CategoryItem
            to="/studio"
            icon="ti-layout-grid"
            label={t('studio.title')}
            onNavigate={onNavigate}
            match={(loc) => loc.pathname === '/studio' && !loc.search.includes('cat=')}
          />
          <li className="px-4 py-2"><small className="nav-text">{t('studio.category')}</small></li>
          <PdfCategoryItem collapsed={collapsed} onNavigate={onNavigate} />
          <CategoryItem
            to="/studio?cat=ocr"
            icon="ti-scan"
            label={t('studio.catOcr')}
            onNavigate={onNavigate}
            match={(loc) => loc.pathname === '/studio' && loc.search.includes('cat=ocr')}
          />
          <li className="mt-2 pt-2 border-top">
            <NavLink to="/" end onClick={onNavigate} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              <i className="ti ti-home"></i>
              <span className="nav-text">{t('nav.home')}</span>
            </NavLink>
          </li>
          <li>
            <a className="nav-link" href="#" onClick={(e) => { e.preventDefault(); onFeedback(); }}>
              <i className="ti ti-star"></i>
              <span className="nav-text">{t('nav.feedback') || 'Give Feedback'}</span>
            </a>
          </li>
        </ul>
      </aside>
    );
  }

  // Default: CV dashboard navigation (pre-Studio).
  return (
    <aside id="sidebar" className={`sidebar${collapsed ? ' collapsed' : ''}${mobileShow ? ' mobile-show' : ''}`}>
      <div className="logo-area">
        <NavLink to="/dashboard" className="d-inline-flex" onClick={onNavigate}>
          <img src={logoUrl} alt="" width="24" />
          <span className="logo-text ms-2 fw-bold text-primary">Mwandishi</span>
        </NavLink>
      </div>
      <ul className="nav flex-column">
        <li className="px-4 py-2"><small className="nav-text">Mwandishi</small></li>
        <Item to="/dashboard" icon="ti-layout-dashboard" labelKey="nav.dashboard" fallback="Dashboard" onNavigate={onNavigate} />
        <Item to="/templates" icon="ti-layout-grid" labelKey="nav.templates" fallback="Templates" onNavigate={onNavigate} />
        <Item to="/pricing" icon="ti-coin" labelKey="nav.pricing" fallback="Pricing" onNavigate={onNavigate} />
        <li className="px-4 pt-4 pb-2"><small className="nav-text">{t('nav.account')}</small></li>
        <Item to="/account" icon="ti-user-circle" labelKey="nav.myaccount" fallback="My Account" onNavigate={onNavigate} />
        <li className="mt-2 pt-2 border-top">
          <NavLink to="/" end onClick={onNavigate} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
            <i className="ti ti-home"></i>
            <span className="nav-text">{t('nav.home')}</span>
          </NavLink>
        </li>
        <li>
          <a className="nav-link" href="#" onClick={(e) => { e.preventDefault(); onFeedback(); }}>
            <i className="ti ti-star"></i>
            <span className="nav-text">{t('nav.feedback') || 'Give Feedback'}</span>
          </a>
        </li>
      </ul>
    </aside>
  );
}
