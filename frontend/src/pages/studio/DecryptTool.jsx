import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { decryptFileRemote, inspectFileEncryption } from '../../lib/pdf/encryptionApi.js';

const MAX_FILE = 100 * 1024 * 1024;

const KIND_KEYS = {
  pdf: 'enc.kindPdf',
  ooxml: 'enc.kindOoxml',
  office: 'enc.kindOffice',
  ole: 'enc.kindOffice',
  image: 'enc.kindImage',
  archive: 'enc.kindArchive',
  zip: 'enc.kindZip',
  text: 'enc.kindText',
  mwenc: 'enc.kindMwenc',
  file: 'enc.kindFile',
};

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function DecryptTool() {
  const { t } = useLang();
  const [busy, setBusy] = React.useState(false);
  const [inspectBusy, setInspectBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [fileName, setFileName] = React.useState('');
  const [fileMime, setFileMime] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [password, setPassword] = React.useState('');
  const [showPassword, setShowPassword] = React.useState(false);
  const [result, setResult] = React.useState(null);
  const [inspect, setInspect] = React.useState(null);
  const [inspectOpen, setInspectOpen] = React.useState(false);

  const reset = () => {
    setFileName('');
    setFileMime('');
    setBytes(null);
    setResult(null);
    setNotice('');
    setError('');
    setPassword('');
    setInspect(null);
    setInspectBusy(false);
    setInspectOpen(false);
  };

  const openFile = async (file) => {
    setError('');
    setNotice('');
    setResult(null);
    if (file.size > MAX_FILE) { setError(t('enc.errSize')); return; }
    setBusy(true);
    setInspect(null);
    setInspectBusy(true);
    setInspectOpen(false);
    try {
      const buffer = new Uint8Array(await file.arrayBuffer());
      const name = file.name || 'file';
      setFileName(name);
      setFileMime(file.type || '');
      setBytes(buffer);
      try {
        const info = await inspectFileEncryption(buffer, name, file.type);
        setInspect(info || { unavailable: true });
      } catch {
        setInspect({ unavailable: true });
      }
    } catch (err) {
      console.error(err);
      setError(t('enc.errRead'));
    } finally {
      setBusy(false);
      setInspectBusy(false);
    }
  };

  const canDecrypt = !!inspect && !inspect.unavailable && !!inspect.canDecrypt;
  const needsPassword = !inspect || inspect.unavailable || inspect.needsPassword !== false;

  const run = async () => {
    if (!bytes) return;
    setError('');
    setNotice('');
    setResult(null);
    setBusy(true);
    try {
      const res = await decryptFileRemote(bytes, fileName, { password, mime: fileMime });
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
    a.download = result.filename || 'decrypted';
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
              accept="*/*"
              title={t('enc.drop')}
              hint={t('enc.uploadHint')}
              icon="ti-file-upload"
              onFile={openFile}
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
                  <div className="text-break">
                    <h2 className="h6 mb-1">{fileName}</h2>
                    <p className="text-secondary small mb-0">{formatBytes(bytes.length)}</p>
                  </div>
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={reset} disabled={busy}>
                    <i className="ti ti-x"></i> {t('studio.ocrClear')}
                  </button>
                </div>

                <div className="small" aria-live="polite">
                  <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                    <span className="text-secondary">{t('enc.kind')}</span>
                    <span className="fw-semibold text-end">
                      {inspectBusy ? t('enc.encryptionChecking') : (inspect?.kind ? t(KIND_KEYS[inspect.kind] || 'enc.kindFile') : t('enc.notDetected'))}
                    </span>
                  </div>
                  <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                    <span className="text-secondary">{t('enc.encryption')}</span>
                    <span className="fw-semibold text-end">
                      {inspectBusy ? t('enc.encryptionChecking') : (
                        <span className={`badge ${inspect?.encrypted ? 'bg-primary-subtle text-primary' : 'bg-secondary-subtle text-secondary'}`}>
                          <i className={`ti ${inspect?.encrypted ? 'ti-lock' : 'ti-lock-open'} me-1`}></i>
                          {!inspect || inspect.unavailable
                            ? t('enc.encryptionUnknown')
                            : !inspect.encryptionKnown
                              ? t('enc.notDetected')
                              : inspect.encrypted
                                ? `${inspect.method || t('enc.encryptionUnknown')}${inspect.keyBits ? ` · ${inspect.keyBits}-bit` : ''}`
                                : t('enc.encryptionNone')}
                        </span>
                      )}
                    </span>
                  </div>
                  {!inspectBusy && inspect?.encrypted ? (
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('enc.status')}</span>
                      <span className="fw-semibold text-end">
                        {inspect.needsPassword ? t('enc.passwordRequired') : t('enc.noPasswordRequired')}
                      </span>
                    </div>
                  ) : null}
                  {inspect?.originalName ? (
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('enc.originalName')}</span>
                      <span className="fw-semibold text-end text-break">{inspect.originalName}</span>
                    </div>
                  ) : null}
                </div>

                {!inspectBusy && inspect?.unavailable ? (
                  <div className="alert alert-warning py-2 small mt-3 mb-0">
                    <i className="ti ti-alert-triangle me-1"></i>
                    {t('enc.errNoBackend')}
                  </div>
                ) : null}

                {!inspectBusy && inspect && !inspect.unavailable && inspect.encrypted && !inspect.canDecrypt ? (
                  <div className="alert alert-warning py-2 small mt-3 mb-0">
                    <i className="ti ti-alert-triangle me-1"></i>
                    {t('enc.unsupportedEncrypted')}
                  </div>
                ) : null}

                <div className="border rounded-3 p-4 text-center text-secondary bg-light-subtle mt-3">
                  <i className={`ti ${inspect?.kind === 'pdf' ? 'ti-file-type-pdf' : 'ti-file'} fs-1 d-block mb-2 text-primary`}></i>
                  <div className="small">{t('enc.uploadHint')}</div>
                </div>
              </div>
            </div>
          </div>

          <div className="col-12 col-lg-7">
            <div className="card h-100">
              <div className="card-body p-4">
                {!inspectOpen ? (
                  <>
                    <div className="mb-3">
                      <label className="form-label fw-semibold" htmlFor="decrypt-password">{t('enc.decryptPassword')}</label>
                      <div className="input-group">
                        <input
                          id="decrypt-password"
                          type={showPassword ? 'text' : 'password'}
                          className="form-control"
                          value={password}
                          onChange={(e) => { setPassword(e.target.value); setResult(null); }}
                          autoComplete="current-password"
                        />
                        <button
                          type="button"
                          className="btn btn-outline-secondary"
                          onClick={() => setShowPassword((v) => !v)}
                          aria-label={t(showPassword ? 'enc.hidePassword' : 'enc.showPassword')}
                          aria-pressed={showPassword}
                          title={t(showPassword ? 'enc.hidePassword' : 'enc.showPassword')}
                        >
                          <i className={`ti ${showPassword ? 'ti-eye-off' : 'ti-eye'}`}></i>
                        </button>
                      </div>
                      <div className="form-text">{t('enc.decryptPasswordHint')}</div>
                    </div>

                    {canDecrypt ? (
                      <p className="small text-secondary mb-4">
                        <i className="ti ti-shield-lock me-1"></i>
                        {inspect?.decryptMode === 'container-password' ? t('enc.containerNote') : t('studio.decryptSub')}
                      </p>
                    ) : null}

                    <div className="d-flex flex-wrap gap-2">
                      <button type="button" className="btn btn-primary" onClick={run} disabled={busy || (inspect && !inspectBusy && !canDecrypt)}>
                        {busy ? <><span className="spinner-border spinner-border-sm me-2" role="status"></span>{t('enc.processing')}</> : <><i className="ti ti-lock-open"></i> {t('enc.decryptBtn')}</>}
                      </button>
                      <button
                        type="button"
                        className="btn btn-outline-primary"
                        onClick={() => setInspectOpen(true)}
                        disabled={busy || inspectBusy}
                      >
                        <i className="ti ti-search"></i> {t('enc.inspectBtn')}
                      </button>
                      {result ? (
                        <button type="button" className="btn btn-outline-primary" onClick={download}>
                          <i className="ti ti-download"></i> {t('enc.download')}
                        </button>
                      ) : null}
                    </div>
                  </>
                ) : (
                  <>
                    <div className="d-flex justify-content-between align-items-center gap-2 mb-3">
                      <h2 className="h6 mb-0">
                        <i className="ti ti-shield-search me-1 text-primary"></i>
                        {t('enc.inspectTitle')}
                      </h2>
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-secondary"
                        onClick={() => setInspectOpen(false)}
                        disabled={busy}
                        aria-label={t('enc.back')}
                      >
                        <i className="ti ti-arrow-left"></i>
                      </button>
                    </div>

                    <div className="small mb-3" aria-live="polite">
                      {[
                        [t('enc.fileName'), fileName],
                        [t('enc.fileSize'), formatBytes(bytes.length)],
                        [t('enc.kind'), inspect?.kind ? t(KIND_KEYS[inspect.kind] || 'enc.kindFile') : '—'],
                        [t('enc.pages'), inspect?.pageCount ?? '—'],
                        [t('enc.pdfVersion'), inspect?.pdfVersion ?? '—'],
                        [t('enc.status'), inspect?.unavailable
                          ? t('enc.encryptionUnknown')
                          : inspect?.encrypted === false
                            ? t('enc.encryptionNone')
                            : t('enc.encryptedStatus')],
                        [t('enc.method'), inspect?.encrypted ? (inspect?.method || t('enc.encryptionUnknown')) : '—'],
                        [t('enc.keyLength'), inspect?.encrypted && inspect?.keyBits ? `${inspect.keyBits}-bit` : '—'],
                        [t('enc.revision'), inspect?.encrypted
                          ? [inspect?.version ? `V${inspect.version}` : '', inspect?.revision ? `R${inspect.revision}` : '']
                              .filter(Boolean).join(' · ') || '—'
                          : '—'],
                        [t('enc.kdf'), inspect?.kdf ?? '—'],
                        [t('enc.originalName'), inspect?.originalName ?? '—'],
                      ].map(([label, value]) => (
                        <div key={label} className="d-flex justify-content-between gap-3 border-bottom py-2">
                          <span className="text-secondary">{label}</span>
                          <span className="fw-semibold text-end text-break">{value}</span>
                        </div>
                      ))}
                    </div>

                    {!inspect || inspect.unavailable || (inspect.encrypted && inspect.needsPassword) ? (
                      <div className="mb-3">
                        <label className="form-label fw-semibold" htmlFor="decrypt-password-inspect">{t('enc.decryptPassword')}</label>
                        <input
                          id="decrypt-password-inspect"
                          type={showPassword ? 'text' : 'password'}
                          className="form-control"
                          value={password}
                          onChange={(e) => { setPassword(e.target.value); setResult(null); }}
                          autoComplete="current-password"
                        />
                        <div className="form-text">{t('enc.decryptPasswordHint')}</div>
                      </div>
                    ) : null}

                    <div className="d-flex flex-wrap gap-2">
                      <button type="button" className="btn btn-primary" onClick={run} disabled={busy || (inspect && !inspectBusy && !canDecrypt)}>
                        {busy ? <><span className="spinner-border spinner-border-sm me-2" role="status"></span>{t('enc.processing')}</> : <><i className="ti ti-lock-open"></i> {t('enc.continueDecrypt')}</>}
                      </button>
                      {result ? (
                        <button type="button" className="btn btn-outline-primary" onClick={download}>
                          <i className="ti ti-download"></i> {t('enc.download')}
                        </button>
                      ) : null}
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </React.Fragment>
  );
}
