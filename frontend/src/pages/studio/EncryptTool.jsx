import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { encryptPdfRemote } from '../../lib/pdf/encryptionApi.js';

const MAX_PDF = 25 * 1024 * 1024;

const PERMS = [
  { key: 'print', labelKey: 'enc.permPrint' },
  { key: 'copy', labelKey: 'enc.permCopy' },
  { key: 'modify', labelKey: 'enc.permModify' },
  { key: 'annotate', labelKey: 'enc.permAnnotate' },
  { key: 'form', labelKey: 'enc.permFill' },
  { key: 'accessibility', labelKey: 'enc.permAccessibility' },
];

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function EncryptTool() {
  const { t } = useLang();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [fileName, setFileName] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [userPassword, setUserPassword] = React.useState('');
  const [ownerPassword, setOwnerPassword] = React.useState('');
  const [showUserPassword, setShowUserPassword] = React.useState(false);
  const [showOwnerPassword, setShowOwnerPassword] = React.useState(false);
  const [perms, setPerms] = React.useState({ print: false, copy: false, modify: false, annotate: false, form: false, accessibility: true });
  const [confirmed, setConfirmed] = React.useState(false);
  const [result, setResult] = React.useState(null);

  const reset = () => {
    setFileName('');
    setBytes(null);
    setResult(null);
    setNotice('');
    setError('');
    setConfirmed(false);
  };

  const openPdf = async (file) => {
    setError('');
    setNotice('');
    setResult(null);
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
    if (!isPdf) { setError(t('enc.errType')); return; }
    if (file.size > MAX_PDF) { setError(t('enc.errSize')); return; }
    setBusy(true);
    try {
      const buffer = new Uint8Array(await file.arrayBuffer());
      setFileName(file.name || 'document.pdf');
      setBytes(buffer);
    } catch (err) {
      console.error(err);
      setError(t('enc.errRead'));
    } finally {
      setBusy(false);
    }
  };

  const togglePerm = (key) => {
    setPerms((p) => ({ ...p, [key]: !p[key] }));
    setResult(null);
  };

  const run = async () => {
    if (!bytes) return;
    setError('');
    setNotice('');
    setResult(null);
    if (!userPassword) { setError(t('enc.errPassword')); return; }
    if (!confirmed) { setError(t('enc.errConfirm')); return; }
    setBusy(true);
    try {
      const res = await encryptPdfRemote(bytes, fileName, { userPassword, ownerPassword, permissions: perms });
      if (res?.unavailable) { setError(t('enc.errNoBackend')); return; }
      if (res?.error) { setError(res.error); return; }
      setResult(res);
      setNotice(t('enc.doneEncrypt'));
    } catch (err) {
      console.error(err);
      setError(t('enc.errEncrypt'));
    } finally {
      setBusy(false);
    }
  };

  const download = () => {
    if (!result?.blob) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(result.blob);
    a.download = result.filename || 'encrypted.pdf';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  return (
    <React.Fragment>
      <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-start gap-3 mb-4">
        <div>
          <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
            <i className="ti ti-lock fs-4 text-primary"></i>
            <h1 className="fs-3 mb-0">{t('studio.encryptTitle')}</h1>
          </div>
          <p className="mb-0 text-secondary">{t('studio.encryptSub')}</p>
        </div>
        <Link to="/studio" className="btn btn-outline-secondary">
          <i className="ti ti-arrow-left"></i> <span>{t('studio.backToStudio')}</span>
        </Link>
      </div>

      {error ? <div className="alert alert-danger py-2">{error}</div> : null}
      {notice ? <div className="alert alert-success py-2">{notice}</div> : null}

      {!bytes ? (
        <div className="card">
          <div className="card-body p-4">
            <div className="mb-3">
              <h2 className="h5 mb-1">{t('enc.upload')}</h2>
              <p className="text-secondary small mb-0">{t('enc.uploadHint')}</p>
            </div>
            <FileDrop
              accept="application/pdf,.pdf"
              title={t('enc.drop')}
              hint={t('enc.uploadHint')}
              icon="ti-file-type-pdf"
              onFile={openPdf}
              disabled={busy}
            />
          </div>
        </div>
      ) : (
        <div className="row g-4">
          <div className="col-12 col-lg-5">
            <div className="card h-100">
              <div className="card-body p-4">
                <div className="d-flex justify-content-between align-items-start gap-2 mb-3">
                  <div>
                    <h2 className="h6 mb-1">{fileName}</h2>
                    <p className="text-secondary small mb-0">{formatBytes(bytes.length)}</p>
                  </div>
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={reset} disabled={busy}>
                    <i className="ti ti-x"></i> {t('studio.ocrClear')}
                  </button>
                </div>
                <div className="border rounded-3 p-4 text-center text-secondary bg-light-subtle">
                  <i className="ti ti-file-type-pdf fs-1 d-block mb-2 text-primary"></i>
                  <div className="small">{t('enc.uploadHint')}</div>
                </div>
              </div>
            </div>
          </div>
          <div className="col-12 col-lg-7">
            <div className="card h-100">
              <div className="card-body p-4">
                <div className="mb-3">
                  <label className="form-label fw-semibold" htmlFor="enc-user-password">{t('enc.userPassword')}</label>
                  <div className="input-group">
                    <input
                      id="enc-user-password"
                      type={showUserPassword ? 'text' : 'password'}
                      className="form-control"
                      value={userPassword}
                      onChange={(e) => { setUserPassword(e.target.value); setResult(null); }}
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      className="btn btn-outline-secondary"
                      onClick={() => setShowUserPassword((v) => !v)}
                      aria-label={t(showUserPassword ? 'enc.hidePassword' : 'enc.showPassword')}
                      aria-pressed={showUserPassword}
                      title={t(showUserPassword ? 'enc.hidePassword' : 'enc.showPassword')}
                    >
                      <i className={`ti ${showUserPassword ? 'ti-eye-off' : 'ti-eye'}`}></i>
                    </button>
                  </div>
                  <div className="form-text">{t('enc.userPasswordHint')}</div>
                </div>
                <div className="mb-3">
                  <label className="form-label fw-semibold" htmlFor="enc-owner-password">{t('enc.ownerPassword')}</label>
                  <div className="input-group">
                    <input
                      id="enc-owner-password"
                      type={showOwnerPassword ? 'text' : 'password'}
                      className="form-control"
                      value={ownerPassword}
                      onChange={(e) => { setOwnerPassword(e.target.value); setResult(null); }}
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      className="btn btn-outline-secondary"
                      onClick={() => setShowOwnerPassword((v) => !v)}
                      aria-label={t(showOwnerPassword ? 'enc.hidePassword' : 'enc.showPassword')}
                      aria-pressed={showOwnerPassword}
                      title={t(showOwnerPassword ? 'enc.hidePassword' : 'enc.showPassword')}
                    >
                      <i className={`ti ${showOwnerPassword ? 'ti-eye-off' : 'ti-eye'}`}></i>
                    </button>
                  </div>
                  <div className="form-text">{t('enc.ownerPasswordHint')}</div>
                </div>
                <div className="mb-3">
                  <div className="form-label fw-semibold mb-2">{t('enc.permissions')}</div>
                  <div className="row g-2">
                    {PERMS.map((p) => (
                      <div className="col-12 col-sm-6" key={p.key}>
                        <label className="form-check">
                          <input className="form-check-input" type="checkbox" checked={!!perms[p.key]} onChange={() => togglePerm(p.key)} />
                          <span className="form-check-label">{t(p.labelKey)}</span>
                        </label>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="alert alert-warning py-2 small">
                  <div className="fw-semibold mb-1"><i className="ti ti-alert-triangle me-1"></i>{t('enc.warnTitle')}</div>
                  <div className="mb-2">{t('enc.warnBody')}</div>
                  <label className="form-check mb-0">
                    <input className="form-check-input" type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                    <span className="form-check-label">{t('enc.warnConfirm')}</span>
                  </label>
                </div>
                <div className="d-flex flex-wrap gap-2">
                  <button type="button" className="btn btn-primary" onClick={run} disabled={busy}>
                    {busy ? <><span className="spinner-border spinner-border-sm me-2" role="status"></span>{t('enc.processing')}</> : <><i className="ti ti-lock"></i> {t('enc.encryptBtn')}</>}
                  </button>
                  {result ? (
                    <button type="button" className="btn btn-outline-primary" onClick={download}>
                      <i className="ti ti-download"></i> {t('enc.download')}
                    </button>
                  ) : null}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </React.Fragment>
  );
}
