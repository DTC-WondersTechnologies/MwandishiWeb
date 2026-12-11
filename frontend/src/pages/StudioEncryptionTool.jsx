import React from 'react';
import { useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useLang } from '../context.jsx';
import EncryptTool from './studio/EncryptTool.jsx';
import DecryptTool from './studio/DecryptTool.jsx';

const TOOLS = {
  '/studio/encryption/encrypt': { icon: 'ti-lock', titleKey: 'studio.encryptTitle', subKey: 'studio.encryptSub' },
  '/studio/encryption/decrypt': { icon: 'ti-lock-open', titleKey: 'studio.decryptTitle', subKey: 'studio.decryptSub' },
};

export default function StudioEncryptionTool() {
  const { t } = useLang();
  const location = useLocation();
  const pathname = location.pathname;
  const tool = TOOLS[pathname] || { icon: 'ti-lock', titleKey: 'studio.catEncryption' };

  useEffect(() => {
    const _t = t;
    let pageTitle = _t('studio.catEncryption');
    let pageDescription = _t('studio.catEncryption');
    if (pathname === '/studio/encryption/encrypt') {
      pageTitle = _t('studio.encryptTitle');
      pageDescription = _t('studio.encryptSub');
    } else if (pathname === '/studio/encryption/decrypt') {
      pageTitle = _t('studio.decryptTitle');
      pageDescription = _t('studio.decryptSub');
    }
    document.title = `Mwandishi Studio — ${pageTitle}`;

    let descMeta = document.querySelector('meta[name="description"]');
    if (!descMeta) {
      descMeta = document.createElement('meta');
      descMeta.name = 'description';
      document.head.appendChild(descMeta);
    }
    descMeta.content = pageDescription;

    let ogTitle = document.querySelector('meta[property="og:title"]');
    if (!ogTitle) {
      ogTitle = document.createElement('meta');
      ogTitle.setAttribute('property', 'og:title');
      document.head.appendChild(ogTitle);
    }
    ogTitle.content = pageTitle;

    let ogDesc = document.querySelector('meta[property="og:description"]');
    if (!ogDesc) {
      ogDesc = document.createElement('meta');
      ogDesc.setAttribute('property', 'og:description');
      document.head.appendChild(ogDesc);
    }
    ogDesc.content = pageDescription;
  }, [pathname, t]);

  let content;
  if (pathname === '/studio/encryption/encrypt') content = <EncryptTool />;
  else if (pathname === '/studio/encryption/decrypt') content = <DecryptTool />;
  else {
    content = (
      <div className="card">
        <div className="card-body p-4">
          <p className="text-secondary mb-0">{t('studio.sub')}</p>
          <div className="list-group list-group-flush mt-3">
            {Object.entries(TOOLS).map(([route, item]) => (
              <Link key={route} to={route} className="list-group-item list-group-item-action px-0 d-flex align-items-center gap-2">
                <i className={`ti ${item.icon} text-primary`}></i>
                <span>{t(item.titleKey)}</span>
              </Link>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <React.Fragment>
      <nav aria-label="breadcrumb" className="mb-3">
        <ol className="breadcrumb mb-0">
          <li className="breadcrumb-item"><Link to="/studio">{t('studio.title')}</Link></li>
          <li className="breadcrumb-item">{t('studio.catEncryption')}</li>
          <li className="breadcrumb-item active" aria-current="page">{t(tool.titleKey)}</li>
        </ol>
      </nav>
      {content}
    </React.Fragment>
  );
}
