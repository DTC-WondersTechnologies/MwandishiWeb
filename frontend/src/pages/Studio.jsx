import React from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useLang } from '../context.jsx';
import { useStore } from '../hooks.js';

// Mwandishi Studio — the utility-tool dashboard. Tools that already exist link
// into the app; new ones stay marked "Soon" until they ship.
const TOOLS = [
  {
    key: 'pdf',
    icon: 'ti-file-type-pdf',
    titleKey: 'studio.pdfTitle',
    subKey: 'studio.pdfSub',
    soon: true,
  },
  {
    key: 'ocr',
    icon: 'ti-scan',
    titleKey: 'studio.ocrTitle',
    subKey: 'studio.ocrSub',
    soon: true,
  },
  {
    key: 'cv',
    icon: 'ti-file-text',
    titleKey: 'studio.cvTitle',
    subKey: 'studio.cvSub',
    to: '/new-cv',
  },
  {
    key: 'letters',
    icon: 'ti-mail',
    titleKey: 'studio.letterTitle',
    subKey: 'studio.letterSub',
    to: '/cover-letters',
  },
];

export default function Studio() {
  const { t } = useLang();
  const { cvs, letters } = useStore();
  const [params] = useSearchParams();
  // The sidebar's OCR category links here with ?cat=ocr; show just that tool.
  const tools = params.get('cat') === 'ocr'
    ? TOOLS.filter((tool) => tool.key === 'ocr')
    : TOOLS;
  const available = tools.filter((tool) => !tool.soon).length;
  const comingSoon = tools.length - available;

  return (
    <React.Fragment>
      <div className="row">
        <div className="col-12">
          <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-center mb-4 gap-3">
            <div>
              <h1 className="fs-3 mb-1">{t('studio.title')}</h1>
              <p className="mb-0">{t('studio.sub')}</p>
            </div>
            <div className="d-flex gap-2">
              <Link to="/dashboard" className="btn btn-outline-secondary">
                <i className="ti ti-file-text"></i> <span>{t('idx.mycvs')}</span>
              </Link>
              <Link to="/templates" className="btn btn-primary">
                <i className="ti ti-layout-grid"></i> <span>{t('idx.browse')}</span>
              </Link>
            </div>
          </div>
        </div>
      </div>

      <div className="row g-3 mb-3">
        {[
          [t('studio.tools'), tools.length],
          [t('studio.sAvailable'), available],
          [t('studio.sSoon'), comingSoon],
          [t('studio.sWorkspace'), t('studio.local')],
        ].map(([label, val]) => (
          <div className="col-6 col-lg-3" key={label}>
            <div className="card h-100">
              <div className="card-body p-4">
                <h6 className="mb-3 text-secondary">{label}</h6>
                <h3 className="mb-0 fw-bold">{val}</h3>
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="row g-3 mb-3">
        <div className="col-12 col-lg-8">
          <div className="card h-100">
            <div className="card-header bg-white d-flex justify-content-between align-items-center px-4 py-3">
              <h4 className="mb-0 h5">{t('studio.tools')}</h4>
              <span className="badge bg-light text-secondary border">{tools.length}</span>
            </div>
            <div className="list-group list-group-flush">
              {tools.map((tool) => (
                <div className="list-group-item p-3 d-flex flex-column flex-md-row gap-3 align-items-md-center" key={tool.key}>
                  <div className={`icon-shape icon-md ${tool.soon ? 'bg-secondary text-secondary' : 'bg-primary text-primary'} bg-opacity-10 rounded-2 flex-shrink-0`}>
                    <i className={`ti ${tool.icon} fs-4`}></i>
                  </div>
                  <div className="flex-grow-1">
                    <div className="d-flex flex-wrap align-items-center gap-2">
                      <strong>{t(tool.titleKey)}</strong>
                      <span className={`badge ${tool.soon ? 'bg-secondary' : 'bg-success'}`}>
                        {tool.soon ? t('nav.soon') : t('studio.available')}
                      </span>
                    </div>
                    <small className="text-secondary">{t(tool.subKey)}</small>
                  </div>
                  {tool.soon ? (
                    <span className="btn btn-sm btn-outline-secondary disabled" aria-disabled="true">
                      <i className="ti ti-clock"></i> <span>{t('nav.soon')}</span>
                    </span>
                  ) : (
                    <Link to={tool.to} className="btn btn-sm btn-outline-primary">
                      <i className="ti ti-arrow-right"></i> <span>{t('studio.openTool')}</span>
                    </Link>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="col-12 col-lg-4">
          <div className="card mb-3">
            <div className="card-header bg-white px-4 py-3">
              <h4 className="mb-0 h5">{t('idx.quick')}</h4>
            </div>
            <div className="card-body p-3 d-grid gap-2">
              <Link to="/new-cv" className="btn btn-primary">
                <i className="ti ti-plus"></i> <span>{t('idx.startNew')}</span>
              </Link>
              <Link to="/templates" className="btn btn-outline-secondary">
                <i className="ti ti-layout-grid"></i> <span>{t('idx.browse')}</span>
              </Link>
              <Link to="/cover-letters" className="btn btn-outline-secondary">
                <i className="ti ti-mail"></i> <span>{t('idx.writeLetter')}</span>
              </Link>
            </div>
          </div>

          <div className="card">
            <div className="card-header bg-white px-4 py-3">
              <h4 className="mb-0 h5">{t('studio.aboutTitle')}</h4>
            </div>
            <div className="card-body p-3">
              <p className="text-secondary small mb-3">{t('studio.aboutBody')}</p>
              <div className="d-flex gap-4">
                <div>
                  <strong>{cvs.length}</strong>
                  <br />
                  <small className="text-secondary">{t('idx.sCvs')}</small>
                </div>
                <div>
                  <strong>{letters.length}</strong>
                  <br />
                  <small className="text-secondary">{t('idx.sLetters')}</small>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </React.Fragment>
  );
}
