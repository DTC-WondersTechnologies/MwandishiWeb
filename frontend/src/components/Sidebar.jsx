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
  { to: '/studio/pdf/watermark', icon: 'ti-droplet', labelKey: 'studio.watermarkTitle', short: 'watermark' },
  { to: '/studio/pdf/convert', icon: 'ti-photo', labelKey: 'studio.imageTitle', short: 'convert' },
  { to: '/studio/pdf/compress', icon: 'ti-arrows-minimize', labelKey: 'studio.compressTitle', short: 'compress' },
];

const OCR_TOOLS = [
  { to: '/studio?cat=ocr&tool=ocr-image', icon: 'ti-photo-scan', labelKey: 'studio.ocrImageTitle', key: 'ocr-image', short: 'image' },
  { to: '/studio?cat=ocr&tool=ocr-pdf', icon: 'ti-file-type-pdf', labelKey: 'studio.ocrPdfTitle', key: 'ocr-pdf', short: 'pdf' },
];

const METADATA_TOOLS = [
  { to: '/studio?cat=metadata&tool=metadata-deep-viewer', icon: 'ti-eye', labelKey: 'studio.metadataDeepTitle', key: 'metadata-deep-viewer', short: 'viewer' },
  { to: '/studio?cat=metadata&tool=metadata-editor', icon: 'ti-edit', labelKey: 'studio.metadataEditorTitle', key: 'metadata-editor', short: 'editor' },
];

const ENCRYPTION_TOOLS = [
  { to: '/studio/encryption/encrypt', icon: 'ti-lock', labelKey: 'studio.encryptTitle', key: 'encrypt', short: 'encrypt' },
  { to: '/studio/encryption/decrypt', icon: 'ti-lock-open', labelKey: 'studio.decryptTitle', key: 'decrypt', short: 'decrypt' },
];

// Collapsible category row, animated like the demo's submenu:
// fixed-size chevron wrapper rotates in place (layout box never moves),
// submenu reveals via grid-template-rows so it doesn't "jump".
function CategoryGroup({
  icon,
  label,
  tools,
  active,
  isToolActive,
  onNavigate,
  collapsed,
}) {
  const [open, setOpen] = React.useState(active);

  React.useEffect(() => {
    if (active) setOpen(true);
  }, [active]);

  const show = open && !collapsed;
  return (
    <li className="nav-group">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={show}
        className={`nav-link nav-link-toggle w-100 border-0 bg-transparent${active ? ' active' : ''}`}
      >
        <i className={`ti ${icon}`}></i>
        <span className="nav-text flex-grow-1 text-start">{label}</span>
        {!collapsed ? (
          <span className={`nav-caret${show ? ' open' : ''}`} aria-hidden="true">
            <i className="ti ti-chevron-right"></i>
          </span>
        ) : null}
      </button>
      <div className={`nav-sub-wrap${show ? ' open' : ''}`} aria-hidden={!show}>
        <ul className="nav flex-column nav-sub nav-sub-inner">
          {tools.map((tool) => (
            <li key={tool.key || tool.to}>
              <Link
                to={tool.to}
                onClick={onNavigate}
                tabIndex={show ? 0 : -1}
                className={`nav-link${isToolActive(tool) ? ' active' : ''}`}
              >
                <i className={`ti ${tool.icon}`}></i>
                <span className="nav-text">
                  <span className="d-block">{tool.label}</span>
                  <small className="d-block endpoint">{tool.short || tool.key || tool.to.replace('/studio/', '')}</small>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </li>
  );
}

function PdfCategoryItem({ onNavigate, collapsed }) {
  const { t } = useLang();
  const location = useLocation();
  const active = location.pathname.startsWith('/studio/pdf');
  const tools = PDF_TOOLS.map((tool) => ({ ...tool, label: t(tool.labelKey) }));
  return (
    <CategoryGroup
      icon="ti-file-type-pdf"
      label={t('studio.catPdf')}
      tools={tools}
      active={active}
      isToolActive={(tool) => location.pathname === tool.to}
      onNavigate={onNavigate}
      collapsed={collapsed}
    />
  );
}

function OcrCategoryItem({ onNavigate, collapsed }) {
  const { t } = useLang();
  const location = useLocation();
  const active = location.pathname === '/studio' && new URLSearchParams(location.search).get('cat') === 'ocr';
  const activeTool = new URLSearchParams(location.search).get('tool');
  const tools = OCR_TOOLS.map((tool) => ({ ...tool, label: t(tool.labelKey) }));
  return (
    <CategoryGroup
      icon="ti-scan"
      label={t('studio.catOcr')}
      tools={tools}
      active={active}
      isToolActive={(tool) => active && activeTool === tool.key}
      onNavigate={onNavigate}
      collapsed={collapsed}
    />
  );
}

function MetadataCategoryItem({ onNavigate, collapsed }) {
  const { t } = useLang();
  const location = useLocation();
  const active = location.pathname === '/studio' && new URLSearchParams(location.search).get('cat') === 'metadata';
  const activeTool = new URLSearchParams(location.search).get('tool');
  const tools = METADATA_TOOLS.map((tool) => ({ ...tool, label: t(tool.labelKey) }));
  return (
    <CategoryGroup
      icon="ti-tags"
      label={t('studio.catMetadata')}
      tools={tools}
      active={active}
      isToolActive={(tool) => active && activeTool === tool.key}
      onNavigate={onNavigate}
      collapsed={collapsed}
    />
  );
}

function EncryptionCategoryItem({ onNavigate, collapsed }) {
  const { t } = useLang();
  const location = useLocation();
  const active = location.pathname.startsWith('/studio/encryption');
  const tools = ENCRYPTION_TOOLS.map((tool) => ({ ...tool, label: t(tool.labelKey) }));
  return (
    <CategoryGroup
      icon="ti-lock"
      label={t('studio.catEncryption')}
      tools={tools}
      active={active}
      isToolActive={(tool) => location.pathname === tool.to}
      onNavigate={onNavigate}
      collapsed={collapsed}
    />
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
            <span className="logo-text ms-2 fw-bold text-primary">{t('lp.toolStudio')}</span>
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
            <span className="logo-text ms-2 fw-bold text-primary">{t('lp.toolStudio')}</span>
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
          <OcrCategoryItem collapsed={collapsed} onNavigate={onNavigate} />
          <MetadataCategoryItem collapsed={collapsed} onNavigate={onNavigate} />
          <EncryptionCategoryItem collapsed={collapsed} onNavigate={onNavigate} />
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
          <span className="logo-text ms-2 fw-bold text-primary">{t('lp.toolStudio')}</span>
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
