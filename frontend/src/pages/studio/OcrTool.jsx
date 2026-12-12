import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { loadPdfDocument } from '../../lib/pdf/pdfjs.js';
import { recognizeImage } from '../../lib/ocr.js';
import { ocrImageRemote, ocrPdfRemote } from '../../lib/ocrApi.js';

const MAX_FILE = 15 * 1024 * 1024;

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function ScanOverlay({ label }) {
  return (
    <div className="ocr-scan-overlay" aria-hidden="true">
      <div className="ocr-scan-ray" />
      <div className="ocr-scan-label">
        <span className="spinner-border spinner-border-sm me-2" role="status"></span>
        {label}
      </div>
    </div>
  );
}

export default function OcrTool({ mode = 'image' }) {
  const { t } = useLang();
  const isPdf = mode === 'pdf';

  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [fileName, setFileName] = React.useState('');
  const [fileSize, setFileSize] = React.useState(0);
  const [previewUrl, setPreviewUrl] = React.useState(''); // for image
  const [pdfPages, setPdfPages] = React.useState([]); // [{url, pageIndex}]
  const [text, setText] = React.useState('');
  const [progress, setProgress] = React.useState('');
  const [copied, setCopied] = React.useState(false);

  React.useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      pdfPages.forEach((p) => { if (p.url) URL.revokeObjectURL(p.url); });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const reset = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    pdfPages.forEach((p) => { if (p.url) URL.revokeObjectURL(p.url); });
    setPreviewUrl('');
    setPdfPages([]);
    setText('');
    setError('');
    setProgress('');
    setCopied(false);
    setFileName('');
    setFileSize(0);
  };

  const renderPdfToImages = async (file) => {
    const buffer = new Uint8Array(await file.arrayBuffer());
    const pdf = await loadPdfDocument(buffer);
    const pages = [];
    const maxPages = Math.min(pdf.numPages, 8);
    for (let i = 1; i <= maxPages; i++) {
      const page = await pdf.getPage(i);
      const viewport = page.getViewport({ scale: 1.6 });
      const canvas = document.createElement('canvas');
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      await page.render({ canvas, canvasContext: ctx, viewport }).promise;
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
      pages.push({ url: URL.createObjectURL(blob), blob, pageIndex: i });
    }
    return { pages, total: pdf.numPages };
  };

  const handleFile = async (file) => {
    setError('');
    setCopied(false);
    setText('');
    setProgress('');
    if (!file) return;

    if (file.size > MAX_FILE) {
      setError(t('cmp.errSize'));
      return;
    }

    if (isPdf) {
      const ok = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
      if (!ok) { setError(t('studio.ocrErrTypePdf')); return; }
    } else {
      const ok = /^image\/(png|jpe?g|webp|bmp|gif|tiff?|webp)$/i.test(file.type) || /\.(png|jpe?g|webp|bmp|gif|tif|tiff|webp)$/i.test(file.name || '');
      if (!ok) { setError(t('studio.ocrErrTypeImage')); return; }
    }

    reset();
    setBusy(true);
    setFileName(file.name || (isPdf ? 'document.pdf' : 'image'));
    setFileSize(file.size);

    try {
      if (isPdf) {
        setProgress(t('wm.loading'));
        const { pages, total } = await renderPdfToImages(file);
        setPdfPages(pages);

        // Prefer backend OCR (faster/better for scans; also extracts digital text).
        setProgress(t('studio.ocrScanning'));
        const remote = await ocrPdfRemote(file, { mode: 'auto', maxPages: pages.length || 12 });
        if (remote?.error) throw new Error(remote.error);
        if (remote?.text) {
          // If backend processed fewer pages than we rendered locally, keep the note.
          let out = String(remote.text || '').trim();
          if (total > (remote.pagesProcessed || pages.length)) {
            // backend already appends omission note; keep as-is
          }
          setText(out);
          return;
        }

        // Fallback: browser-side OCR per rendered page.
        let out = '';
        for (let i = 0; i < pages.length; i++) {
          setProgress(`${t('studio.ocrScanRay')} — ${t('studio.ocrPage')} ${i + 1}/${pages.length}`);
          const pageText = await recognizeImage(pages[i].blob, (m) => {
            if (typeof m?.progress === 'number') {
              const pct = Math.round(m.progress * 100);
              if (m.status === 'recognizing text') {
                setProgress(`${t('studio.ocrScanRay')} — ${t('studio.ocrPage')} ${i + 1}/${pages.length} (${pct}%)`);
              } else if (m.status === 'loading language traineddata') {
                setProgress(`${t('studio.ocrScanning')} (${pct}%)`);
              } else {
                setProgress(`${t('studio.ocrScanning')} — ${t('studio.ocrPage')} ${i + 1}/${pages.length}`);
              }
            } else if (m?.status) {
              setProgress(`${t('studio.ocrScanning')} — ${t('studio.ocrPage')} ${i + 1}/${pages.length}`);
            }
          }, { lang: 'eng+swa', preprocess: true });
          if (pageText) {
            out += (out ? '\n\n' : '') + (pages.length > 1 ? `--- ${t('studio.ocrPage')} ${i + 1} ---\n` : '') + pageText;
          }
        }
        if (total > pages.length) {
          out += (out ? '\n\n' : '') + `--- ${t('studio.ocrPage')} ${pages.length + 1}+ omitted (max ${pages.length} pages) ---`;
        }
        setText(out.trim());
      } else {
        const url = URL.createObjectURL(file);
        setPreviewUrl(url);
        setProgress(t('studio.ocrScanning'));

        // Prefer backend OCR (better quality for noisy posters/photos).
        const remote = await ocrImageRemote(file, { mode: 'auto' });
        if (remote?.error) throw new Error(remote.error);
        if (remote?.text) {
          setText(String(remote.text || '').trim());
          return;
        }

        // Fallback: browser-side OCR.
        setProgress(t('studio.ocrScanning'));
        const out = await recognizeImage(file, (m) => {
          if (typeof m?.progress === 'number') {
            const pct = Math.round(m.progress * 100);
            if (m.status === 'recognizing text') {
              setProgress(`${t('studio.ocrScanRay')} (${pct}%)`);
            } else if (m.status === 'loading language traineddata') {
              setProgress(`${t('studio.ocrScanning')} (${pct}%)`);
            } else {
              setProgress(t('studio.ocrScanning'));
            }
          } else if (m?.status) {
            setProgress(t('studio.ocrScanning'));
          }
        }, { lang: 'eng+swa', preprocess: true });
        setText(out.trim());
      }
    } catch (err) {
      console.error(err);
      setError(err?.message && err.message !== 'OCR failed.' ? err.message : t('studio.ocrErrScan'));
    } finally {
      setBusy(false);
      setProgress('');
    }
  };

  const copyText = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // fallback
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }
  };

  const downloadText = () => {
    if (!text) return;
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${(fileName || 'ocr').replace(/\.[^.]+$/, '')}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  const hasSource = !!previewUrl || pdfPages.length > 0;

  return (
    <React.Fragment>
      <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-start gap-3 mb-4">
        <div>
          <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
            <i className={`ti ${isPdf ? 'ti-file-type-pdf' : 'ti-photo-scan'} fs-4 text-primary`}></i>
            <h1 className="fs-3 mb-0">{t(isPdf ? 'studio.ocrPdfTitle' : 'studio.ocrImageTitle')}</h1>
          </div>
          <p className="mb-0 text-secondary">{t(isPdf ? 'studio.ocrPdfSub' : 'studio.ocrImageSub')}</p>
        </div>
        <Link to="/studio?cat=ocr" className="btn btn-outline-secondary">
          <i className="ti ti-arrow-left"></i> <span>{t('studio.backToStudio')}</span>
        </Link>
      </div>

      {error ? <div className="alert alert-danger py-2">{error}</div> : null}

      <div className="row g-4">
        <div className="col-12 col-xl-6">
          <div className="card h-100">
            <div className="card-body p-4">
              <div className="d-flex justify-content-between align-items-start gap-2 mb-3">
                <div>
                  <h2 className="h6 mb-1">{isPdf ? t('studio.ocrPdfTitle') : t('studio.ocrImageTitle')}</h2>
                  <p className="text-secondary small mb-0">{t('studio.ocrDropHint')}</p>
                </div>
                {hasSource ? (
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={reset} disabled={busy}>
                    <i className="ti ti-x"></i> {t('studio.ocrClear')}
                  </button>
                ) : null}
              </div>

              {!hasSource ? (
                <FileDrop
                  accept={isPdf ? 'application/pdf,.pdf' : 'image/png,image/jpeg,image/webp,image/bmp,image/gif,.png,.jpg,.jpeg,.webp,.bmp,.gif'}
                  title={t(isPdf ? 'studio.ocrDropPdf' : 'studio.ocrDropImage')}
                  hint={t('studio.ocrDropHint')}
                  icon={isPdf ? 'ti-file-type-pdf' : 'ti-photo-scan'}
                  onFile={handleFile}
                  disabled={busy}
                />
              ) : (
                <div className="ocr-preview-wrap">
                  <div className="ocr-preview">
                    {busy ? <ScanOverlay label={progress || t('studio.ocrScanning')} /> : null}
                    {previewUrl ? (
                      <img src={previewUrl} alt={fileName} className="ocr-preview-image" />
                    ) : null}
                    {pdfPages.length > 0 ? (
                      <div className="ocr-preview-pages">
                        {pdfPages.map((p) => (
                          <div className="ocr-preview-page" key={p.pageIndex}>
                            <img src={p.url} alt={`${t('studio.ocrPage')} ${p.pageIndex}`} className="ocr-preview-image" />
                            <span className="ocr-preview-page-label">{t('studio.ocrPage')} {p.pageIndex}</span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                  <div className="d-flex flex-wrap align-items-center gap-2 mt-3 small text-secondary">
                    <i className={`ti ${isPdf ? 'ti-file-type-pdf' : 'ti-photo'}`}></i>
                    <span className="text-truncate" style={{ maxWidth: 260 }}>{fileName}</span>
                    <span>·</span>
                    <span>{formatBytes(fileSize)}</span>
                    {busy && progress ? <span className="ms-auto text-primary">{progress}</span> : null}
                  </div>
                  <div className="mt-3">
                    <label className="btn btn-outline-primary btn-sm mb-0">
                      <i className="ti ti-upload"></i> <span>{isPdf ? t('studio.ocrDropPdf') : t('studio.ocrDropImage')}</span>
                      <input
                        type="file"
                        accept={isPdf ? 'application/pdf,.pdf' : 'image/png,image/jpeg,image/webp,image/bmp,image/gif,.png,.jpg,.jpeg,.webp,.bmp,.gif'}
                        hidden
                        disabled={busy}
                        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) handleFile(f); }}
                      />
                    </label>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="col-12 col-xl-6">
          <div className="card h-100">
            <div className="card-body p-4 d-flex flex-column">
              <div className="d-flex justify-content-between align-items-start gap-2 mb-3">
                <div>
                  <h2 className="h6 mb-1">{t('studio.ocrResult')}</h2>
                  <p className="text-secondary small mb-0">{busy ? (progress || t('studio.ocrScanning')) : (text ? `${text.length} chars` : t('studio.ocrDropHint'))}</p>
                </div>
                <div className="d-flex gap-2">
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={copyText} disabled={!text}>
                    <i className={`ti ${copied ? 'ti-check' : 'ti-copy'}`}></i> {copied ? t('studio.ocrCopied') : t('studio.ocrCopy')}
                  </button>
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={downloadText} disabled={!text}>
                    <i className="ti ti-download"></i> {t('studio.ocrDownload')}
                  </button>
                </div>
              </div>

              <textarea
                className="form-control flex-grow-1 ocr-result-text"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={busy ? t('studio.ocrScanning') : t('studio.ocrResult')}
                style={{ minHeight: 360, resize: 'vertical' }}
              />
              {!busy && hasSource && !text ? (
                <p className="small text-secondary mt-2 mb-0">{t('studio.ocrEmpty')}</p>
              ) : null}
            </div>
          </div>
        </div>
      </div>
    </React.Fragment>
  );
}
