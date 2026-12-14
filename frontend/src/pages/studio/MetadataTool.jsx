import React from 'react';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { readMetadata, writeMetadata } from '../../lib/metadataApi.js';

const MAX_FILE = 25 * 1024 * 1024;

const GROUP_KEYS = {
  Document: 'metadata.groupDocument',
  Technical: 'metadata.groupTechnical',
  Camera: 'metadata.groupCamera',
  GPS: 'metadata.groupGps',
  Location: 'metadata.groupLocation',
  'Author & Identity': 'metadata.groupAuthor',
  'Creation & History': 'metadata.groupCreation',
  Device: 'metadata.groupDevice',
  Structural: 'metadata.groupStructural',
  'Hidden Content': 'metadata.groupHidden',
  Application: 'metadata.groupApplication',
  File: 'metadata.groupFile',
};

const SENSITIVE_KEYS = {
  gps: 'metadata.sensGps',
  identity: 'metadata.sensIdentity',
  device: 'metadata.sensDevice',
  device_serial: 'metadata.sensSerial',
  dates: 'metadata.sensDates',
  hidden: 'metadata.sensHidden',
  network: 'metadata.sensNetwork',
};

const KIND_KEYS = {
  pdf: 'metadata.kindPdf',
  image: 'metadata.kindImage',
  video: 'metadata.kindVideo',
  audio: 'metadata.kindAudio',
  archive: 'metadata.kindArchive',
  executable: 'metadata.kindExecutable',
  ooxml: 'metadata.kindOffice',
  document: 'metadata.kindDocument',
  file: 'metadata.kindFile',
};

const UTC_RE = /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2}) UTC$/;

function formatValue(value) {
  if (typeof value !== 'string') return value;
  const parts = value.match(UTC_RE);
  if (!parts) return value;
  const date = new Date(Date.UTC(
    Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]),
    Number(parts[4]), Number(parts[5]), Number(parts[6]),
  ));
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n) => String(n).padStart(2, '0');
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'local time';
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} `
    + `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())} (${zone})`;
}

function formatBytes(bytes) {
  if (!bytes) return '0 KB (0.000 MB)';
  const mb = bytes / (1024 * 1024);
  if (mb < 1) return `${(bytes / 1024).toFixed(1)} KB (${mb.toFixed(3)} MB)`;
  return `${mb.toFixed(1)} MB (${(bytes / (1024 ** 3)).toFixed(3)} GB)`;
}

function groupFields(fields) {
  const groups = new Map();
  (fields || []).forEach((field) => {
    const name = field.group || 'Other';
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(field);
  });
  return Array.from(groups.entries());
}

function FieldTable({ fields, t }) {
  return (
    <div className="table-responsive">
      <table className="table table-sm align-middle mb-0">
        <tbody>
          {fields.map((field) => (
            <tr key={`${field.group}-${field.key}`}>
              <th scope="row" className="text-secondary fw-normal" style={{ width: '38%' }}>{field.label}</th>
              <td className="text-break" title={field.value == null ? undefined : String(field.value)}>
                {String(field.value === '' || field.value == null ? '—' : formatValue(field.value))}
                {field.sensitive ? (
                  <span className="badge bg-warning-subtle text-warning-emphasis ms-2">
                    {t(SENSITIVE_KEYS[field.sensitive] || 'metadata.sensitive')}
                  </span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function MetadataTool({ mode = 'viewer' }) {
  const { t } = useLang();
  const isEditor = mode === 'editor';

  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [fileName, setFileName] = React.useState('');
  const [fileMime, setFileMime] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [report, setReport] = React.useState(null);
  const [updates, setUpdates] = React.useState({});
  const [original, setOriginal] = React.useState({});
  const [strip, setStrip] = React.useState(false);
  const [result, setResult] = React.useState(null);

  const reset = () => {
    setFileName('');
    setFileMime('');
    setBytes(null);
    setReport(null);
    setUpdates({});
    setOriginal({});
    setStrip(false);
    setResult(null);
    setError('');
    setNotice('');
  };

  const openFile = async (file) => {
    setError('');
    setNotice('');
    setResult(null);
    setReport(null);
    setStrip(false);
    if (file.size > MAX_FILE) {
      setError(t('metadata.errTooBig').replace('{size}', formatBytes(file.size)));
      return;
    }
    setBusy(true);
    try {
      const buffer = new Uint8Array(await file.arrayBuffer());
      const name = file.name || 'file';
      setFileName(name);
      setFileMime(file.type || '');
      setBytes(buffer);
      const info = await readMetadata(buffer, name, file.type, file.lastModified);
      if (info?.unavailable) {
        setError(t('metadata.errNoBackend'));
        setBytes(null);
        setFileName('');
        return;
      }
      if (info?.error) {
        setError(info.error);
        setBytes(null);
        setFileName('');
        return;
      }
      setReport(info);
      const initial = {};
      ((info.editableFields && info.editableFields.length)
        ? info.editableFields
        : (info.fields || []).filter((field) => field.editable)
      ).forEach((field) => {
        initial[field.key] = field.value == null ? '' : String(field.value);
      });
      setUpdates(initial);
      setOriginal(initial);
    } catch (err) {
      console.error(err);
      setError(t('metadata.errRead'));
      setBytes(null);
      setFileName('');
    } finally {
      setBusy(false);
    }
  };

  const editableFields = report?.editableFields?.length
    ? report.editableFields
    : (report?.fields || []).filter((f) => f.editable);
  const readOnlyFields = (report?.fields || []).filter((f) => !f.editable);
  const changedKeys = editableFields
    .map((field) => field.key)
    .filter((key) => (updates[key] ?? '') !== (original[key] ?? ''));
  const changedLabels = editableFields
    .filter((field) => changedKeys.includes(field.key))
    .map((field) => field.label);
  const hasChanges = strip || changedKeys.length > 0;

  const resetChanges = () => {
    setUpdates({ ...original });
    setStrip(false);
    setResult(null);
    setNotice('');
  };

  const apply = async () => {
    if (!bytes || !report || (!strip && !changedKeys.length)) return;
    setError('');
    setNotice('');
    setResult(null);
    setBusy(true);
    try {
      const payload = {};
      if (!strip) {
        changedKeys.forEach((key) => { payload[key] = updates[key] ?? ''; });
      }
      const res = await writeMetadata(bytes, fileName, {
        updates: payload,
        strip,
        mime: fileMime,
      });
      if (res?.unavailable) { setError(t('metadata.errNoBackend')); return; }
      if (res?.error) { setError(res.error); return; }
      setResult(res);
      setNotice(t('metadata.done'));

      // Read the written file back so the editor shows the verified result.
      try {
        const written = new Uint8Array(await res.blob.arrayBuffer());
        const info = await readMetadata(written, res.filename, res.blob.type, Date.now());
        if (info && !info.error && !info.unavailable) {
          setReport(info);
          setBytes(written);
          setFileName(res.filename || fileName);
          setFileMime(res.blob.type || fileMime);
          const next = {};
          ((info.editableFields && info.editableFields.length)
            ? info.editableFields
            : (info.fields || []).filter((field) => field.editable)
          ).forEach((field) => {
            next[field.key] = field.value == null ? '' : String(field.value);
          });
          setUpdates(next);
          setOriginal(next);
          setStrip(false);
        }
      } catch {
        // The download still works even if the verification re-read fails.
      }
    } catch (err) {
      console.error(err);
      setError(t('metadata.errWrite'));
    } finally {
      setBusy(false);
    }
  };

  const download = () => {
    if (!result?.blob) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(result.blob);
    a.download = result.filename || 'metadata';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  return (
    <React.Fragment>
      {error ? (
        <div className="alert alert-danger py-2 small mb-3" role="alert">
          <i className="ti ti-alert-circle me-1"></i>
          {error}
        </div>
      ) : null}

      {notice ? (
        <div className="alert alert-success py-2 small mb-3" role="status">
          <i className="ti ti-check me-1"></i>
          {notice}
        </div>
      ) : null}

      {!bytes ? (
        <div>
          <div className="mb-3">
            <h3 className="h6 mb-1">{t('metadata.upload')}</h3>
            <p className="text-secondary small mb-0">{t('metadata.uploadHint')}</p>
          </div>
          <FileDrop
            accept="*/*"
            title={t('metadata.drop')}
            hint={t('metadata.uploadHint')}
            icon="ti-file-search"
            onFile={openFile}
            disabled={busy}
          />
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

                {report ? (
                  <div className="small">
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('metadata.kind')}</span>
                      <span className="fw-semibold text-end">{t(KIND_KEYS[report.kind] || 'metadata.kindFile')}</span>
                    </div>
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('metadata.mime')}</span>
                      <span className="fw-semibold text-end text-break">{report.mime || '—'}</span>
                    </div>
                    {report.pdfVersion ? (
                      <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                        <span className="text-secondary">{t('enc.pdfVersion')}</span>
                        <span className="fw-semibold text-end">{report.pdfVersion}</span>
                      </div>
                    ) : null}
                    <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                      <span className="text-secondary">{t('metadata.fieldsCount')}</span>
                      <span className="fw-semibold text-end">{(report.fields || []).length}</span>
                    </div>
                    {result?.filename ? (
                      <div className="d-flex justify-content-between gap-3 border-bottom py-2">
                        <span className="text-secondary">{t('metadata.outputFile')}</span>
                        <span className="fw-semibold text-end text-break">{result.filename}</span>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {result ? (
                  <p className="text-success small mt-3 mb-0">
                    <i className="ti ti-shield-check me-1"></i>
                    {t('metadata.verified')}
                  </p>
                ) : null}

                {report && (report.sensitive && Object.keys(report.sensitive).length) ? (
                  <div className="d-flex flex-wrap gap-2 mt-3">
                    {Object.keys(report.sensitive).map((key) => (
                      <span key={key} className="badge bg-warning-subtle text-warning-emphasis">
                        <i className="ti ti-alert-triangle me-1"></i>
                        {t(SENSITIVE_KEYS[key] || 'metadata.sensitive')}
                      </span>
                    ))}
                  </div>
                ) : null}

                {(report?.warnings || []).map((warning) => (
                  <div key={warning} className="alert alert-warning py-2 small mt-3 mb-0">
                    <i className="ti ti-alert-triangle me-1"></i>
                    {warning}
                  </div>
                ))}

                {(report?.notes || []).map((note) => (
                  <div key={note} className="alert alert-info py-2 small mt-3 mb-0">
                    <i className="ti ti-info-circle me-1"></i>
                    {note}
                  </div>
                ))}

                {report && !report.canEdit ? (
                  <div className="alert alert-info py-2 small mt-3 mb-0">
                    <i className="ti ti-info-circle me-1"></i>
                    {t('metadata.notEditable')}
                    <div className="mt-1">{t('metadata.readOnlyHint')}</div>
                  </div>
                ) : null}
              </div>
            </div>
          </div>

          <div className="col-12 col-lg-7">
            <div className="card h-100">
              <div className="card-body p-4">
                {busy && !report ? (
                  <div className="d-flex align-items-center gap-2 text-secondary py-4">
                    <span className="spinner-border spinner-border-sm" role="status"></span>
                    {t('metadata.reading')}
                  </div>
                ) : !isEditor ? (
                  <>
                    <h2 className="h6 mb-3"><i className="ti ti-eye me-1 text-primary"></i>{t('studio.metadataDeepTitle')}</h2>
                    {groupFields(report?.fields).map(([group, fields]) => (
                      <section key={group} className="mb-3">
                        <h3 className="h6 text-secondary mb-2">{t(GROUP_KEYS[group] || 'metadata.groupOther')}</h3>
                        <FieldTable fields={fields} t={t} />
                      </section>
                    ))}
                    {report && !(report.fields || []).length ? (
                      <p className="text-secondary small mb-0">{t('metadata.noFields')}</p>
                    ) : null}
                  </>
                ) : (
                  <>
                    <h2 className="h6 mb-3"><i className="ti ti-edit me-1 text-primary"></i>{t('studio.metadataEditorTitle')}</h2>
                    {report && !report.canEdit ? (
                      <>
                        <p className="text-secondary small mb-0">{t('metadata.notEditable')}</p>
                        <p className="text-secondary small mt-2 mb-0">{t('metadata.readOnlyHint')}</p>
                      </>
                    ) : (
                      <>
                        {editableFields.length ? editableFields.map((field) => {
                          const isChanged = !strip && (updates[field.key] ?? '') !== (original[field.key] ?? '');
                          return (
                            <div className="mb-3" key={field.key}>
                              <label className="form-label fw-semibold" htmlFor={`meta-${field.key}`}>
                                {field.label}
                                {isChanged ? (
                                  <span className="badge text-bg-primary ms-2">{t('metadata.edited')}</span>
                                ) : null}
                              </label>
                              <input
                                id={`meta-${field.key}`}
                                className="form-control"
                                value={updates[field.key] ?? ''}
                                disabled={strip}
                                onChange={(e) => {
                                  const value = e.target.value;
                                  setUpdates((prev) => ({ ...prev, [field.key]: value }));
                                  setResult(null);
                                }}
                              />
                            </div>
                          );
                        }) : (
                          <p className="text-secondary small">{t('metadata.noEditableFields')}</p>
                        )}

                        {report?.canStrip ? (
                          <div className="alert alert-warning py-2 small">
                            <label className="form-check mb-1">
                              <input
                                className="form-check-input"
                                type="checkbox"
                                checked={strip}
                                onChange={(e) => { setStrip(e.target.checked); setResult(null); }}
                              />
                              <span className="form-check-label fw-semibold">{t('metadata.strip')}</span>
                            </label>
                            <div>{t('metadata.stripHint')}</div>
                          </div>
                        ) : null}

                        {!strip && changedKeys.length ? (
                          <p className="small text-secondary mb-2">
                            {t('metadata.changed').replace('{count}', changedKeys.length)}
                            {': '}
                            {changedLabels.join(', ')}
                          </p>
                        ) : null}
                        {!strip && !changedKeys.length ? (
                          <p className="small text-secondary mb-2">{t('metadata.noChanges')}</p>
                        ) : null}

                        <div className="d-flex flex-wrap gap-2">
                          <button type="button" className="btn btn-primary" onClick={apply} disabled={busy || !hasChanges}>
                            {busy ? <><span className="spinner-border spinner-border-sm me-2" role="status"></span>{t('enc.processing')}</> : <><i className="ti ti-device-floppy"></i> {t('metadata.apply')}</>}
                          </button>
                          {hasChanges ? (
                            <button type="button" className="btn btn-outline-secondary" onClick={resetChanges} disabled={busy}>
                              <i className="ti ti-rotate"></i> {t('metadata.resetChanges')}
                            </button>
                          ) : null}
                          {result ? (
                            <button type="button" className="btn btn-outline-primary" onClick={download}>
                              <i className="ti ti-download"></i> {t('enc.download')}
                            </button>
                          ) : null}
                        </div>

                        {readOnlyFields.length ? (
                          <details className="mt-4">
                            <summary className="small text-secondary">{t('metadata.readOnlyDetails')}</summary>
                            <div className="mt-3">
                              {groupFields(readOnlyFields).map(([group, fields]) => (
                                <section key={group} className="mb-3">
                                  <h3 className="h6 text-secondary mb-2">{t(GROUP_KEYS[group] || 'metadata.groupOther')}</h3>
                                  <FieldTable fields={fields} t={t} />
                                </section>
                              ))}
                            </div>
                          </details>
                        ) : null}
                      </>
                    )}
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
