import React from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useEffect } from 'react';
import { useLang } from '../context.jsx';
import OcrTool from './studio/OcrTool.jsx';
import MetadataTool from './studio/MetadataTool.jsx';

// Studio is a plain directory: short intro, then each category with its tools.
const CATEGORIES = [
  {
    key: 'pdf',
    icon: 'ti-file-type-pdf',
    titleKey: 'studio.catPdf',
    tools: [
      { key: 'watermark', icon: 'ti-droplet', titleKey: 'studio.watermarkTitle', to: '/studio/pdf/watermark' },
      { key: 'convert', icon: 'ti-photo', titleKey: 'studio.imageTitle', to: '/studio/pdf/convert' },
      { key: 'compress', icon: 'ti-arrows-minimize', titleKey: 'studio.compressTitle', to: '/studio/pdf/compress' },
    ],
  },
  {
    key: 'ocr',
    icon: 'ti-scan',
    titleKey: 'studio.catOcr',
    dropdowns: true,
    tools: [
      { key: 'ocr-image', icon: 'ti-photo-scan', titleKey: 'studio.ocrImageTitle', subKey: 'studio.ocrImageSub', to: '/studio?cat=ocr&tool=ocr-image' },
      { key: 'ocr-pdf', icon: 'ti-file-type-pdf', titleKey: 'studio.ocrPdfTitle', subKey: 'studio.ocrPdfSub', to: '/studio?cat=ocr&tool=ocr-pdf' },
    ],
  },
  {
    key: 'metadata',
    icon: 'ti-tags',
    titleKey: 'studio.catMetadata',
    dropdowns: true,
    tools: [
      { key: 'metadata-deep-viewer', icon: 'ti-eye', titleKey: 'studio.metadataDeepTitle', subKey: 'studio.metadataDeepSub', to: '/studio?cat=metadata&tool=metadata-deep-viewer' },
      { key: 'metadata-editor', icon: 'ti-edit', titleKey: 'studio.metadataEditorTitle', subKey: 'studio.metadataEditorSub', to: '/studio?cat=metadata&tool=metadata-editor' },
    ],
  },
  {
    key: 'encryption',
    icon: 'ti-lock',
    titleKey: 'studio.catEncryption',
    tools: [
      { key: 'encrypt', icon: 'ti-lock', titleKey: 'studio.encryptTitle', subKey: 'studio.encryptSub', to: '/studio/encryption/encrypt' },
      { key: 'decrypt', icon: 'ti-lock-open', titleKey: 'studio.decryptTitle', subKey: 'studio.decryptSub', to: '/studio/encryption/decrypt' },
    ],
  },
];

function OcrDropdown({ tool, t, defaultOpen }) {
  const [open, setOpen] = React.useState(!!defaultOpen);
  return (
    <div className="card">
      <button
        type="button"
        className="card-body p-3 d-flex align-items-center justify-content-between gap-3 w-100 text-start bg-transparent border-0"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <div className="d-flex align-items-center gap-3">
          <div className="icon-shape icon-md bg-primary text-primary bg-opacity-10 rounded-2 flex-shrink-0">
            <i className={`ti ${tool.icon} fs-4`}></i>
          </div>
          <div>
            <h3 className="h6 mb-0">{t(tool.titleKey)}</h3>
            {tool.subKey ? <p className="mb-0 small text-secondary">{t(tool.subKey)}</p> : null}
          </div>
        </div>
        <div className="d-flex align-items-center gap-2 flex-shrink-0">
          <span className={`badge ${tool.soon ? 'bg-secondary' : 'bg-success'}`}>
            {tool.soon ? t('nav.soon') : t('studio.available')}
          </span>
          <i className={`ti ${open ? 'ti-chevron-up' : 'ti-chevron-down'} text-secondary`}></i>
        </div>
      </button>
      {open ? (
        <div className="border-top p-3">
          {tool.soon ? (
            <div className="d-flex align-items-center gap-2 text-secondary small">
              <i className="ti ti-clock"></i>
              <span>{t('nav.soon')}</span>
            </div>
          ) : (
            <Link to={tool.to} className="btn btn-sm btn-outline-primary">
              <i className="ti ti-arrow-right"></i> <span>{t('studio.openTool')}</span>
            </Link>
          )}
        </div>
      ) : null}
    </div>
  );
}

export default function Studio() {
  const { t } = useLang();
  const [params] = useSearchParams();
  // The sidebar's OCR category links here with ?cat=ocr; show just that group.
  const cat = params.get('cat');
  const categories = cat ? CATEGORIES.filter((category) => category.key === cat) : CATEGORIES;
  const toolParam = params.get('tool');

  // Set Studio page metadata on mount
  useEffect(() => {
    const _t = t;
    document.title = `Mwandishi Studio | ${_t('studio.title')}`;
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
    ogTitle.content = _t('studio.title');
    let ogDesc = document.querySelector('meta[property="og:description"]');
    if (!ogDesc) {
      ogDesc = document.createElement('meta');
      ogDesc.property = 'og:description';
      document.head.appendChild(ogDesc);
    }
    ogDesc.content = _t('studio.sub');
  }, []);

  const ocrMode = cat === 'ocr' && (toolParam === 'ocr-image' || toolParam === 'ocr-pdf')
    ? (toolParam === 'ocr-pdf' ? 'pdf' : 'image')
    : null;
  const metadataMode = cat === 'metadata' && (toolParam === 'metadata-deep-viewer' || toolParam === 'metadata-editor')
    ? (toolParam === 'metadata-editor' ? 'editor' : 'viewer')
    : null;

  return (
    <React.Fragment>
      <div className="mb-4">
        <h1 className="fs-3 mb-1">{t('studio.title')}</h1>
        <p className="mb-0 text-secondary">{t('studio.sub')}</p>
      </div>

      {categories.map((category) => (
        <section className="mb-4" key={category.key}>
          <div className="d-flex align-items-center gap-2 mb-2">
            <i className={`ti ${category.icon} text-primary`}></i>
            <h2 className="h5 mb-0">{t(category.titleKey)}</h2>
          </div>

          {category.dropdowns ? (
            <div className="d-flex flex-column gap-3">
              {category.key === 'metadata' ? (
                metadataMode ? (
                  <div className="card">
                    <div className="card-body p-3 p-md-4">
                      <div className="d-flex flex-wrap gap-2 mb-4">
                        <Link
                          to="/studio?cat=metadata&tool=metadata-deep-viewer"
                          className={`btn btn-sm ${metadataMode === 'viewer' ? 'btn-primary' : 'btn-outline-primary'}`}
                        >
                          <i className="ti ti-eye"></i> <span>{t('studio.metadataDeepTitle')}</span>
                        </Link>
                        <Link
                          to="/studio?cat=metadata&tool=metadata-editor"
                          className={`btn btn-sm ${metadataMode === 'editor' ? 'btn-primary' : 'btn-outline-primary'}`}
                        >
                          <i className="ti ti-edit"></i> <span>{t('studio.metadataEditorTitle')}</span>
                        </Link>
                      </div>
                      <MetadataTool key={metadataMode} mode={metadataMode} />
                    </div>
                  </div>
                ) : (
                  category.tools.map((tool, idx) => (
                    <OcrDropdown
                      key={tool.key}
                      tool={tool}
                      t={t}
                      defaultOpen={toolParam ? toolParam === tool.key : idx === 0}
                    />
                  ))
                )
              ) : ocrMode ? (
                <div className="card">
                  <div className="card-body p-3 p-md-4">
                    <div className="d-flex flex-wrap gap-2 mb-4">
                      <Link
                        to="/studio?cat=ocr&tool=ocr-image"
                        className={`btn btn-sm ${ocrMode === 'image' ? 'btn-primary' : 'btn-outline-primary'}`}
                      >
                        <i className="ti ti-photo-scan"></i> <span>{t('studio.ocrImageTitle')}</span>
                      </Link>
                      <Link
                        to="/studio?cat=ocr&tool=ocr-pdf"
                        className={`btn btn-sm ${ocrMode === 'pdf' ? 'btn-primary' : 'btn-outline-primary'}`}
                      >
                        <i className="ti ti-file-type-pdf"></i> <span>{t('studio.ocrPdfTitle')}</span>
                      </Link>
                    </div>
                    <OcrTool key={ocrMode} mode={ocrMode} />
                  </div>
                </div>
              ) : (
                category.tools.map((tool, idx) => (
                  <OcrDropdown
                    key={tool.key}
                    tool={tool}
                    t={t}
                    defaultOpen={toolParam ? toolParam === tool.key : idx === 0}
                  />
                ))
              )}
            </div>
          ) : (
            <div className="row g-3">
              {category.tools.map((tool) => (
                <div className="col-12 col-md-6 col-xl-4" key={tool.key}>
                  <div className="card h-100">
                    <div className="card-body d-flex flex-column p-3">
                      <div className="d-flex align-items-start justify-content-between gap-2 mb-3">
                        <div className={`icon-shape icon-md ${tool.soon ? 'bg-secondary text-secondary' : 'bg-primary text-primary'} bg-opacity-10 rounded-2 flex-shrink-0`}>
                          <i className={`ti ${tool.icon} fs-4`}></i>
                        </div>
                        <span className={`badge ${tool.soon ? 'bg-secondary' : 'bg-success'}`}>
                          {tool.soon ? t('nav.soon') : t('studio.available')}
                        </span>
                      </div>
                      <h3 className="h6 mb-1">{t(tool.titleKey)}</h3>
                    {tool.subKey ? <p className="text-secondary small mb-3">{t(tool.subKey)}</p> : <div className="mb-2"></div>}
                      <div className="mt-auto">
                        {tool.soon ? (
                          <span className="btn btn-sm btn-outline-secondary disabled w-100" aria-disabled="true">
                            <i className="ti ti-clock"></i> <span>{t('nav.soon')}</span>
                          </span>
                        ) : (
                          <Link to={tool.to} className="btn btn-sm btn-outline-primary w-100">
                            <i className="ti ti-arrow-right"></i> <span>{t('studio.openTool')}</span>
                          </Link>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      ))}
    </React.Fragment>
  );
}
