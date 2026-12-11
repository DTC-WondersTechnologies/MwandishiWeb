import React from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useEffect } from 'react';
import { useLang } from '../context.jsx';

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
    tools: [
      { key: 'ocr', icon: 'ti-scan', titleKey: 'studio.ocrTitle', soon: true },
    ],
  },
];

export default function Studio() {
  const { t } = useLang();
  const [params] = useSearchParams();
  // The sidebar's OCR category links here with ?cat=ocr; show just that group.
  const cat = params.get('cat');
  const categories = cat ? CATEGORIES.filter((category) => category.key === cat) : CATEGORIES;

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
                    <h3 className="h6 mb-3">{t(tool.titleKey)}</h3>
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
        </section>
      ))}
    </React.Fragment>
  );
}
