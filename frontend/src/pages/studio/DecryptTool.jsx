import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { decryptPdfRemote } from '../../lib/pdf/encryptionApi.js';

const MAX_PDF = 25 * 1024 * 1024;

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function DecryptTool() {
  const { t } = useLang();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [fileName, setFileName] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [password, setPassword] = React.useState('');
  const [result, setResult] = React.useState(null);

  const reset = () => {
    setFileName('');
    setBytes(null);
    setResult(null);
    setNotice('');
    setError('');
    setPassword('');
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

  const run = async () => {
    if (!bytes) return;
    setError('');
    setNotice('');
    setResult(null);
    setBusy(true);
    try {
      const res = await decryptPdfRemote(bytes, fileName, { password });
      if (res?.unavailable) { setError(t('enc.errNoBackend')); return; }
      if (res?.error) { setError(res.error); return; }
      setResult(res);
      setNotice(t('enc.doneDecrypt'));
    } catch (err) {
      console.error(err);
      setError(t('enc.errDecrypt'));
    } finally {
      setBusy(false);
    }
  };

  const download = () => {
    if (!result?.blob) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(result.blob);
    a.download = result.filename || 'decrypted.pdf';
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
            <i className="ti ti-lock-open fs-4 text-primary"></i>
            <h1 className="fs-3 mb-0">{t('studio.decryptTitle')}</h1>
          </div>
          <p className="mb-0 text-secondary">{t('studio.decryptSub')}</p>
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
                  <label className="form-label fw-semibold">{t('enc.decryptPassword')}</label>
                  <input type="password" className="form-control" value={password} onChange={(e) => { setPassword(e.target.value); setResult(null); }} autoComplete="current-password" />
                  <div className="form-text">{t('enc.decryptPasswordHint')}</div>
                </div>
                <p className="small text-secondary mb-4">
                  <i className="ti ti-shield-lock me-1"></i>
                  {t('studio.decryptSub')}
                </p>
                <div className="d-flex flex-wrap gap-2">
                  <button type="button" className="btn btn-primary" onClick={run} disabled={busy}>
                    {busy ? <><span className="spinner-border spinner-border-sm me-2" role="status"></span>{t('enc.processing')}</> : <><i className="ti ti-lock-open"></i> {t('enc.decryptBtn')}</>}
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
