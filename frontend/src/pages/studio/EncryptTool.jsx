import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { encryptFileRemote, inspectFileEncryption } from '../../lib/pdf/encryptionApi.js';

const MAX_FILE = 100 * 1024 * 1024;

const PERMS = [
  { key: 'print', labelKey: 'enc.permPrint' },
  { key: 'copy', labelKey: 'enc.permCopy' },
  { key: 'modify', labelKey: 'enc.permModify' },
  { key: 'annotate', labelKey: 'enc.permAnnotate' },
  { key: 'form', labelKey: 'enc.permFill' },
  { key: 'accessibility', labelKey: 'enc.permAccessibility' },
];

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

export default function EncryptTool() {
  const { t } = useLang();
  const [busy, setBusy] = React.useState(false);
  const [inspectBusy, setInspectBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [fileName, setFileName] = React.useState('');
  const [fileMime, setFileMime] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [inspect, setInspect] = React.useState(null);
  const [mode, setMode] = React.useState('');
  const [userPassword, setUserPassword] = React.useState('');
  const [ownerPassword, setOwnerPassword] = React.useState('');
  const [showUserPassword, setShowUserPassword] = React.useState(false);
  const [showOwnerPassword, setShowOwnerPassword] = React.useState(false);
  const [perms, setPerms] = React.useState({ print: false, copy: false, modify: false, annotate: false, form: false, accessibility: true });
  const [confirmed, setConfirmed] = React.useState(false);
  const [result, setResult] = React.useState(null);

  const reset = () => {
    setFileName('');
    setFileMime('');
    setBytes(null);
    setInspect(null);
    setInspectBusy(false);
    setMode('');
    setResult(null);
    setNotice('');
    setError('');
    setConfirmed(false);
  };

  const openFile = async (file) => {
    setError('');
    setNotice('');
    setResult(null);
    setConfirmed(false);
    if (file.size > MAX_FILE) { setError(t('enc.errSize')); return; }
    setBusy(true);
    setInspect(null);
    setInspectBusy(true);
    try {
      const buffer = new Uint8Array(await file.arrayBuffer());
      const name = file.name || 'file';
      setFileName(name);
      setFileMime(file.type || '');
      setBytes(buffer);

      const info = await inspectFileEncryption(buffer, name, file.type);
      if (info?.unavailable) {
        setError(t('enc.errNoBackend'));
        setInspect({ unavailable: true, modes: [] });
        setMode('');
      } else if (info?.error) {
        setError(info.error);
        setInspect({ unavailable: true, modes: [] });
        setMode('');
      } else {
        setInspect(info);
        const modes = Array.isArray(info?.modes) ? info.modes : [];
        setMode(modes.includes('pdf-aes256') ? 'pdf-aes256' : (modes[0] || ''));
      }
    } catch (err) {
      console.error(err);
      setError(t('enc.errRead'));
    } finally {
      setBusy(false);
      setInspectBusy(false);
    }
  };

  const togglePerm = (key) => {
    setPerms((p) => ({ ...p, [key]: !p[key] }));
    setResult(null);
  };

  const isPdfMode = mode === 'pdf-aes256';

  const run = async () => {
    if (!bytes) return;
    setError('');
    setNotice('');
    setResult(null);
    if (!userPassword) { setError(t('enc.errPassword')); return; }
    if (!confirmed) { setError(t('enc.errConfirm')); return; }
    setBusy(true);
    try {
      const res = await encryptFileRemote(bytes, fileName, {
        mode,
        userPassword,
        ownerPassword: isPdfMode ? ownerPassword : '',
        permissions: isPdfMode ? perms : {},
        mime: fileMime,
      });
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
    a.download = result.filename || 'encrypted';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  const kindLabel = inspect?.kind ? t(KIND_KEYS[inspect.kind] || 'enc.kindFile') : t('enc.notDetected');
  const encryptedLabel = !inspect || inspect.unavailable
    ? t('enc.encryptionUnknown')
    : !inspect.encryptionKnown
      ? t('enc.notDetected')
      : inspect.encrypted
        ? `${inspect.method || t('enc.encryptionUnknown')}${inspect.keyBits ? ` · ${inspect.keyBits}-bit` : ''}`
        : t('enc.encryptionNone');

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
                    <span className="fw-semibold text-end">{inspectBusy ? t('enc.encryptionChecking') : kindLabel}</span>
                  </div>
                  <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                    <span className="text-secondary">{t('enc.protection')}</span>
                    <span className="fw-semibold text-end">
                      {inspectBusy ? t('enc.encryptionChecking') : (
                        <span className={`badge ${inspect?.encrypted ? 'bg-primary-subtle text-primary' : 'bg-secondary-subtle text-secondary'}`}>
                          <i className={`ti ${inspect?.encrypted ? 'ti-lock' : 'ti-lock-open'} me-1`}></i>
                          {encryptedLabel}
                        </span>
                      )}
                    </span>
                  </div>
                  {inspect?.originalName ? (
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('enc.originalName')}</span>
                      <span className="fw-semibold text-end text-break">{inspect.originalName}</span>
                    </div>
                  ) : null}
                  {inspect?.pageCount ? (
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('enc.pages')}</span>
                      <span className="fw-semibold text-end">{inspect.pageCount}</span>
                    </div>
                  ) : null}
                  {inspect?.pdfVersion ? (
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('enc.pdfVersion')}</span>
                      <span className="fw-semibold text-end">{inspect.pdfVersion}</span>
                    </div>
                  ) : null}
                  {inspect?.kdf ? (
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('enc.kdf')}</span>
                      <span className="fw-semibold text-end">{inspect.kdf}</span>
                    </div>
                  ) : null}
                </div>

                {inspect?.encrypted ? (
                  <div className="alert alert-info py-2 small mt-3 mb-0">
                    <div className="fw-semibold mb-1"><i className="ti ti-info-circle me-1"></i>{t('enc.alreadyEncrypted')}</div>
                    <Link to="/studio/encryption/decrypt" className="alert-link">
                      {t('enc.useDecrypt')} <i className="ti ti-arrow-right"></i>
                    </Link>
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
                {inspectBusy ? (
                  <div className="d-flex align-items-center gap-2 text-secondary py-4">
                    <span className="spinner-border spinner-border-sm" role="status"></span>
                    {t('enc.encryptionChecking')}
                  </div>
                ) : inspect?.encrypted ? (
                  <div className="text-secondary">
                    <p className="mb-2">{t('enc.alreadyEncrypted')}</p>
                    <Link to="/studio/encryption/decrypt" className="btn btn-outline-primary">
                      <i className="ti ti-lock-open"></i> {t('enc.useDecrypt')}
                    </Link>
                  </div>
                ) : inspect?.unavailable || !inspect ? (
                  <div className="text-secondary">
                    <p className="mb-2">{t('enc.errNoBackend')}</p>
                  </div>
                ) : (
                  <>
                    <div className="mb-4">
                      <div className="form-label fw-semibold mb-2">{t('enc.modeTitle')}</div>
                      <div className="d-flex flex-column gap-2">
                        {(inspect.modes || []).map((id) => {
                          const isPdf = id === 'pdf-aes256';
                          const labelKey = id === 'pdf-aes256'
                            ? 'enc.modePdf'
                            : id === 'office-agile'
                              ? 'enc.modeOffice'
                              : 'enc.modeContainer';
                          const hintKey = id === 'pdf-aes256'
                            ? 'enc.modePdfHint'
                            : id === 'office-agile'
                              ? 'enc.modeOfficeHint'
                              : 'enc.modeContainerHint';
                          return (
                            <label
                              key={id}
                              className={`border rounded-3 p-3 d-flex gap-3 align-items-start ${mode === id ? 'border-primary bg-primary-subtle' : ''}`}
                              style={{ cursor: 'pointer' }}
                            >
                              <input
                                className="form-check-input mt-1"
                                type="radio"
                                name="enc-mode"
                                value={id}
                                checked={mode === id}
                                onChange={() => { setMode(id); setResult(null); }}
                              />
                              <span>
                                <span className="d-block fw-semibold">{t(labelKey)}</span>
                                <span className="d-block small text-secondary">
                                  {t(hintKey)}
                                </span>
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    </div>

                    <div className="mb-3">
                      <label className="form-label fw-semibold" htmlFor="enc-user-password">
                        {isPdfMode ? t('enc.userPassword') : t('enc.filePassword')}
                      </label>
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
                      <div className="form-text">
                        {isPdfMode ? t('enc.userPasswordHint') : t('enc.filePasswordHint')}
                      </div>
                    </div>

                    {isPdfMode ? (
                      <>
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
                      </>
                    ) : (
                      <p className="small text-secondary mb-3">
                        <i className="ti ti-info-circle me-1"></i>
                        {t('enc.containerNote')}
                      </p>
                    )}

                    <div className="alert alert-warning py-2 small">
                      <div className="fw-semibold mb-1"><i className="ti ti-alert-triangle me-1"></i>{t('enc.warnTitle')}</div>
                      <div className="mb-2">{t('enc.warnBody')}</div>
                      <label className="form-check mb-0">
                        <input className="form-check-input" type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                        <span className="form-check-label">{t('enc.warnConfirm')}</span>
                      </label>
                    </div>

                    <div className="d-flex flex-wrap gap-2">
                      <button type="button" className="btn btn-primary" onClick={run} disabled={busy || !mode}>
                        {busy ? <><span className="spinner-border spinner-border-sm me-2" role="status"></span>{t('enc.processing')}</> : <><i className="ti ti-lock"></i> {t('enc.encryptBtn')}</>}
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
