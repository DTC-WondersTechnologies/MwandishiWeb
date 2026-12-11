import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { loadPdfDocument } from '../../lib/pdf/pdfjs.js';
import { compressPdfRemote } from '../../lib/pdf/compressApi.js';
import { compressPdfLocal } from '../../lib/pdf/compressLocal.js';

const MAX_PDF = 25 * 1024 * 1024;
const PREVIEW_LIMIT = 12;

const LEVEL_KEYS = ['light', 'balanced', 'strong'];

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function PagePreview({ pdf, pageIndex }) {
  const ref = React.useRef(null);

  React.useEffect(() => {
    let cancelled = false;
    let task;
    (async () => {
      const page = await pdf.getPage(pageIndex + 1);
      if (cancelled) return;
      const viewport = page.getViewport({ scale: 0.9 });
      const canvas = ref.current;
      if (!canvas) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(viewport.width * dpr);
      canvas.height = Math.floor(viewport.height * dpr);
      task = page.render({
        canvas,
        canvasContext: canvas.getContext('2d'),
        viewport,
        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
      });
      await task.promise;
    })().catch((err) => {
      if (err?.name !== 'RenderingCancelledException') console.error(err);
    });
    return () => {
      cancelled = true;
      if (task) task.cancel();
    };
  }, [pdf, pageIndex]);

  return (
    <div className="studio-page-thumb is-static">
      <span className="studio-page-thumb-canvas">
        <canvas ref={ref} />
      </span>
      <span className="studio-page-thumb-label">
        <i className="ti ti-file"></i>
        {pageIndex + 1}
      </span>
    </div>
  );
}

export default function CompressTool() {
  const { t } = useLang();

  const LEVELS = LEVEL_KEYS.map((key) => ({
    key,
    icon: {
      light: 'ti-feather',
      balanced: 'ti-scale',
      strong: 'ti-bolt',
    }[key],
    hint: t(`cmp.${key}Sub`),
  }));

  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');

  const [fileName, setFileName] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [pdf, setPdf] = React.useState(null);
  const [pageCount, setPageCount] = React.useState(0);

  const [level, setLevel] = React.useState('balanced');
  const [grayscale, setGrayscale] = React.useState(false);
  const [stripMetadata, setStripMetadata] = React.useState(false);
  const [result, setResult] = React.useState(null);

  const resetPdf = () => {
    setFileName('');
    setBytes(null);
    setPdf(null);
    setPageCount(0);
    setResult(null);
    setNotice('');
  };

  const changeOption = (apply) => {
    apply();
    setResult(null);
    setNotice('');
    setError('');
  };

  const openPdf = async (file) => {
    setError('');
    setNotice('');
    setResult(null);
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
    if (!isPdf) {
      setError(t('cmp.errType'));
      return;
    }
    if (file.size > MAX_PDF) {
      setError(t('cmp.errSize'));
      return;
    }
    setBusy(true);
    resetPdf();
    try {
      const buffer = new Uint8Array(await file.arrayBuffer());
      const doc = await loadPdfDocument(buffer);
      setFileName(file.name);
      setBytes(buffer);
      setPdf(doc);
      setPageCount(doc.numPages);
    } catch (err) {
      console.error(err);
      setError(t('cmp.errRead'));
    } finally {
      setBusy(false);
    }
  };

  const runCompression = async () => {
    if (!bytes) return;
    setBusy(true);
    setError('');
    setNotice('');
    setResult(null);
    try {
      let blob;
      let filename;
      let local = false;

      const remote = await compressPdfRemote(bytes, fileName, { level, grayscale, stripMetadata });
      if (remote?.error) {
        setError(remote.error);
        return;
      }

      if (remote) {
        blob = remote.blob;
        filename = remote.filename;
      } else {
        local = true;
        const out = await compressPdfLocal(bytes);
        const optimised = new Uint8Array(out);
        blob = optimised.length < bytes.length
          ? new Blob([optimised], { type: 'application/pdf' })
          : new Blob([bytes], { type: 'application/pdf' });
        filename = `${(fileName || 'document').replace(/\.pdf$/i, '')}-compressed.pdf`;
      }

      setResult({ blob, filename, before: bytes.length, after: blob.size, local });
      if (local) setNotice(t('cmp.localNote'));
      else if (blob.size >= bytes.length) setNotice(t('cmp.noGain'));
      else setNotice(t('cmp.done'));
    } catch (err) {
      console.error(err);
      setError(t('cmp.errCompress'));
    } finally {
      setBusy(false);
    }
  };

  const savedPercent = result && result.before > 0
    ? Math.max(0, Math.round((1 - result.after / result.before) * 100))
    : 0;

  return (
    <React.Fragment>
      <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-start gap-3 mb-4">
        <div>
          <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
            <i className="ti ti-arrows-minimize fs-4 text-primary"></i>
            <h1 className="fs-3 mb-0">{t('studio.compressTitle')}</h1>
          </div>
          <p className="mb-0 text-secondary">{t('cmp.sub')}</p>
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
              <h2 className="h5 mb-1">{t('cmp.uploadHeading')}</h2>
              <p className="text-secondary small mb-0">{t('cmp.uploadHint')}</p>
            </div>
            <FileDrop
              accept="application/pdf,.pdf"
              title={busy ? t('wm.loading') : t('cmp.dropPdf')}
              hint={t('cmp.dropPdfHint')}
              icon="ti-file-type-pdf"
              onFile={openPdf}
              disabled={busy}
            />
          </div>
        </div>
      ) : null}

      {bytes ? (
        <React.Fragment>
          <div className="studio-toolbar">
            <div className="d-flex align-items-center gap-2 min-w-0">
              <i className="ti ti-file-type-pdf text-danger"></i>
              <strong className="text-truncate">{fileName}</strong>
              <span className="badge bg-secondary-subtle text-secondary">{pageCount} {t('cmp/pages')}</span>
              <span className="badge bg-secondary-subtle text-secondary">{formatBytes(bytes.length)}</span>
            </div>
            <button type="button" className="btn btn-sm btn-outline-secondary" onClick={resetPdf}>
              <i className="ti ti-refresh"></i> <span>{t('cmp.changeFile')}</span>
            </button>
          </div>

          {result ? (
            <div className="studio-panel mb-3">
              <div className="studio-panel-head">
                <h2 className="h6 mb-0">{t('cmp.result')}</h2>
                <span className="badge bg-secondary-subtle text-secondary">{t(`cmp.${level}`)}</span>
              </div>
              <div className="studio-compress-result">
                <div className="studio-compress-stat">
                  <span>{t('cmp.original')}</span>
                  <strong>{formatBytes(result.before)}</strong>
                </div>
                <i className="ti ti-arrow-right text-secondary"></i>
                <div className="studio-compress-stat">
                  <span>{t('cmp.compressed')}</span>
                  <strong>{formatBytes(result.after)}</strong>
                </div>
                <div className="studio-compress-saving">
                  <strong>{savedPercent}%</strong>
                  <span>{t('cmp.smaller')}</span>
                </div>
                <button
                  type="button"
                  className="btn btn-primary ms-auto"
                  onClick={() => downloadBlob(result.blob, result.filename)}
                >
                  <i className="ti ti-download"></i> {t('cmp.download')}
                </button>
              </div>
            </div>
          ) : null}

          <div className="row g-3">
            {/* --- LEFT COLUMN: Options --- */}
            <div className="col-12 col-lg-5">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('cmp.options')}</h2>
                </div>
                <div className="p-3">
                  <span className="form-label small d-block">{t('cmp.level')}</span>
                  <div className="studio-compress-levels">
                    {LEVELS.map((item) => (
                      <label
                        key={item.key}
                        className={`studio-compress-level${level === item.key ? ' is-selected' : ''}`}
                      >
                        <input
                          type="radio"
                          name="compress-level"
                          className="form-check-input mt-1"
                          value={item.key}
                          checked={level === item.key}
                          onChange={() => changeOption(() => setLevel(item.key))}
                        />
                        <span className="studio-compress-level-body">
                          <span className="studio-compress-level-title">
                            <i className={`ti ${item.icon}`}></i>
                            {t(`cmp.${item.key}`)}
                          </span>
                          <small>{t(`cmp.${item.key}Sub`)}</small>
                          {item.hint && <em className="text-secondary">{t(item.hint)}</em>}
                        </span>
                      </label>
                    ))}
                  </div>

                  <div className="form-check form-switch mt-3">
                    <input
                      id="cmp-grayscale"
                      type="checkbox"
                      className="form-check-input"
                      checked={grayscale}
                      onChange={(e) => changeOption(() => setGrayscale(e.target.checked))}
                    />
                    <label className="form-check-label small" htmlFor="cmp-grayscale">
                      {t('cmp.grayscale')}
                    </label>
                    <p className="small text-secondary mb-0">{t('cmp.grayscaleHint')}</p>
                  </div>

                  <div className="form-check form-switch mt-2">
                    <input
                      id="cmp-metadata"
                      type="checkbox"
                      className="form-check-input"
                      checked={stripMetadata}
                      onChange={(e) => changeOption(() => setStripMetadata(e.target.checked))}
                    />
                    <label className="form-check-label small" htmlFor="cmp-metadata">
                      {t('cmp.stripMetadata')}
                    </label>
                    <p className="small text-secondary mb-0">{t('cmp.stripMetadataHint')}</p>
                  </div>

                  {/* Compress button */}
                  <div className="d-grid gap-2 mt-3">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => runCompression()}
                      disabled={busy}
                    >
                      <i className="ti ti-arrows-minimize me-2"></i>
                      {busy ? t('cmp.compressing') : t('cmp.compress')}
                    </button>
                  </div>

                  {/* Savings tip inside options column */}
                  <div className="studio-savings-tip mt-3 p-3 rounded" style={{background: 'rgba(var(--bs-primary-rgb), .08)'}}>
                    <strong>{t('cmp.savingsNoteTitle')}</strong>
                    <p className="mb-0 small text-secondary">{t('cmp.savingsNoteBody')}</p>
                  </div>
                </div>
              </div>
            </div>

            {/* --- RIGHT COLUMN: Preview --- */}
            <div className="col-12 col-lg-7">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('cmp.preview')}</h2>
                  <span className="badge bg-secondary-subtle text-secondary">{pageCount} {t('cmp.pages')}</span>
                </div>
                <div className="studio-page-grid">
                  {Array.from({ length: Math.min(pageCount, PREVIEW_LIMIT) }, (_, pageIndex) => (
                    <PagePreview key={pageIndex} pdf={pdf} pageIndex={pageIndex} />
                  ))}
                </div>
                {pageCount > PREVIEW_LIMIT && (
                  <div className="px-3 pb-3">
                    <p className="small text-secondary mb-0">{t('cmp.previewNote')}</p>
                  </div>
                )}
              </div>
            </div>
          </div>
        </React.Fragment>
      ) : null}
    </React.Fragment>
  );
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
