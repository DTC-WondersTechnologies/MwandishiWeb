import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useEffect } from 'react';
import { useLang } from '../context.jsx';
import WatermarkTool from './studio/WatermarkTool.jsx';
import ConvertTool from './studio/ConvertTool.jsx';
import CompressTool from './studio/CompressTool.jsx';

// Placeholder pages for the PDF tool endpoints listed in the sidebar. Each
// route already exists so the navigation is real; the tool UI lands here later.
const TOOLS = {
  '/studio/pdf/watermark': { icon: 'ti-droplet', titleKey: 'studio.watermarkTitle' },
  '/studio/pdf/convert': { icon: 'ti-photo', titleKey: 'studio.imageTitle' },
  '/studio/pdf/compress': { icon: 'ti-arrows-minimize', titleKey: 'studio.compressTitle' },
};

export default function StudioPdfTool() {
  const { t } = useLang();
  const { pathname } = useLocation();

  if (pathname === '/studio/pdf/watermark') return <WatermarkTool />;
  if (pathname === '/studio/pdf/convert') return <ConvertTool />;
  if (pathname === '/studio/pdf/compress') return <CompressTool />;

  const tool = TOOLS[pathname] || { icon: 'ti-file-type-pdf', titleKey: 'studio.catPdf' };

  // Set metadata on mount based on the current route
  useEffect(() => {
    const _t = t;
    if (pathname === '/studio/pdf/watermark') {
      document.title = `Mwandishi Studio — ${_t('studio.watermarkTitle')}`;
    } else if (pathname === '/studio/pdf/convert') {
      document.title = `Mwandishi Studio — ${_t('studio.imageTitle')}`;
    } else if (pathname === '/studio/pdf/compress') {
      document.title = `Mwandishi Studio — ${_t('studio.compressTitle')}`;
    } else {
      document.title = `Mwandishi Studio — ${_t('studio.title')}`;
    }
    let descMeta = document.querySelector('meta[name="description"]');
    if (!descMeta) {
      descMeta = document.createElement('meta');
      descMeta.name = 'description';
      document.head.appendChild(descMeta);
    }
    descMeta.content = _t('studio.sub');
    let ogTitle = document.querySelector('meta[property="og:title"]');
    if (!ogTitle) {
      ogTitle = document.createElement('meta');
      ogTitle.property = 'og:title';
      document.head.appendChild(ogTitle);
    }
    if (pathname === '/studio/pdf/watermark') {
      ogTitle.content = _t('studio.watermarkTitle');
    } else if (pathname === '/studio/pdf/convert') {
      ogTitle.content = _t('studio.imageTitle');
    } else if (pathname === '/studio/pdf/compress') {
      ogTitle.content = _t('studio.compressTitle');
    } else {
      ogTitle.content = _t('studio.title');
    }
    let ogDesc = document.querySelector('meta[property="og:description"]');
    if (!ogDesc) {
      ogDesc = document.createElement('meta');
      ogDesc.property = 'og:description';
      document.head.appendChild(ogDesc);
    }
    if (pathname === '/studio/pdf/watermark') {
      ogDesc.content = _t('studio.watermarkTitleSub');
    } else if (pathname === '/studio/pdf/convert') {
      ogDesc.content = _t('studio.imageTitleSub');
    } else if (pathname === '/studio/pdf/compress') {
      ogDesc.content = _t('studio.compressTitleSub');
    } else {
      ogDesc.content = _t('studio.sub');
    }
    if (!ogDesc) {
      ogDesc = document.createElement('meta');
      ogDesc.property = 'og:description';
      document.head.appendChild(ogDesc);
    }
    ogDesc.content = _t('studio.sub');
  }, []);

  return (
    <React.Fragment>
      <div className="row">
        <div className="col-12">
          <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-start gap-3 mb-4">
            <div>
              <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
                <i className={`ti ${tool.icon} fs-4 text-primary`}></i>
                <h1 className="fs-3 mb-0">{t(tool.titleKey)}</h1>
                <span className="badge bg-secondary">{t('nav.soon')}</span>
              </div>
              <p className="mb-0 text-secondary">{t('studio.toolSoon')}</p>
            </div>
            <Link to="/studio" className="btn btn-outline-secondary">
              <i className="ti ti-arrow-left"></i> <span>{t('studio.backToStudio')}</span>
            </Link>
          </div>
        </div>
      </div>

      <div className="row g-3">
        <div className="col-12 col-lg-8">
          <div className="card h-100">
            <div className="card-header bg-white px-4 py-3">
              <h4 className="mb-0 h5">{t('studio.endpoint')}</h4>
            </div>
            <div className="card-body p-4">
              <code className="d-block p-3 bg-body-tertiary border rounded mb-3">{pathname}</code>
              <p className="text-secondary small mb-0">{t('studio.endpointHint')}</p>
            </div>
          </div>
        </div>

        <div className="col-12 col-lg-4">
          <div className="card h-100">
            <div className="card-header bg-white px-4 py-3">
              <h4 className="mb-0 h5">{t('studio.pdfTools')}</h4>
            </div>
            <div className="list-group list-group-flush">
              {Object.entries(TOOLS).map(([route, item]) => (
                <Link
                  key={route}
                  to={route}
                  className={`list-group-item list-group-item-action d-flex align-items-center gap-2 px-4 py-3${route === pathname ? ' active' : ''}`}
                >
                  <i className={`ti ${item.icon}`}></i>
                  <span className="flex-grow-1">{t(item.titleKey)}</span>
                  <i className="ti ti-chevron-right small opacity-50"></i>
                </Link>
              ))}
            </div>
          </div>
        </div>
      </div>
    </React.Fragment>
  );
}
