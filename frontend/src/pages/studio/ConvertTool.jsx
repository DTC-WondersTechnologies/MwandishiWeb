import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import { loadPdfDocument } from '../../lib/pdf/pdfjs.js';
import { pdfToImagesRemote, imagesToPdfRemote } from '../../lib/pdf/convertApi.js';
import { imagesToPdfLocal } from '../../lib/pdf/imagesToPdf.js';

const MAX_PDF = 25 * 1024 * 1024;
const MAX_IMAGE = 10 * 1024 * 1024;
const MAX_IMAGES = 30;
const uid = () => (window.crypto?.randomUUID ? window.crypto.randomUUID() : `id-${Date.now()}-${Math.random().toString(16).slice(2)}`);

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

function PdfThumb({ pdf, pageIndex, selected, onToggle }) {
  const ref = React.useRef(null);

  React.useEffect(() => {
    let cancelled = false;
    let task;
    (async () => {
      const page = await pdf.getPage(pageIndex + 1);
      if (cancelled) return;
      const viewport = page.getViewport({ scale: 1.6 });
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
    <button
      type="button"
      className={`studio-page-thumb${selected ? ' is-selected' : ''}`}
      onClick={() => onToggle(pageIndex)}
      aria-pressed={selected}
      title={`${pageIndex + 1}`}
    >
      <span className="studio-page-thumb-canvas">
        <canvas ref={ref} />
      </span>
      <span className="studio-page-thumb-label">
        <i className={`ti ${selected ? 'ti-check' : 'ti-plus'}`}></i>
        {pageIndex + 1}
      </span>
    </button>
  );
}

function imageSize(url) {
  return new Promise((resolve) => {
    const image = new Image();
    image.onload = () => resolve({ width: image.naturalWidth || 1, height: image.naturalHeight || 1 });
    image.onerror = () => resolve({ width: 1, height: 1 });
    image.src = url;
  });
}

function ChoicePreview({ kind }) {
  const doc = (
    <span className="studio-preview-doc">
      <i className="ti ti-file-type-pdf"></i>
      <small>PDF</small>
    </span>
  );
  const tiles = (
    <span className="studio-preview-tiles">
      <span><i className="ti ti-photo"></i></span>
      <span><i className="ti ti-photo"></i></span>
      <span><i className="ti ti-photo"></i></span>
      <span><i className="ti ti-photo"></i></span>
    </span>
  );
  return (
    <span className="studio-choice-preview" aria-hidden="true">
      {kind === 'toImages' ? (
        <>{doc}<i className="ti ti-arrow-right studio-preview-arrow"></i>{tiles}</>
      ) : (
        <>{tiles}<i className="ti ti-arrow-right studio-preview-arrow"></i>{doc}</>
      )}
    </span>
  );
}

export default function ConvertTool() {
  const { t } = useLang();

  const [mode, setMode] = React.useState(null); // null | 'toImages' | 'toPdf'
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');

  const [fileName, setFileName] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [pdf, setPdf] = React.useState(null);
  const [pageCount, setPageCount] = React.useState(0);
  const [selectedPages, setSelectedPages] = React.useState([]);
  const [format, setFormat] = React.useState('png');
  const [dpi, setDpi] = React.useState(150);
  const [quality, setQuality] = React.useState(85);

  const [images, setImages] = React.useState([]);
  const [pageSize, setPageSize] = React.useState('a4');

  const resetPdf = () => {
    setFileName('');
    setBytes(null);
    setPdf(null);
    setPageCount(0);
    setSelectedPages([]);
  };

  const chooseMode = (next) => {
    setMode(next);
    setError('');
    setNotice('');
  };

  const backToModes = () => {
    setMode(null);
    setError('');
    setNotice('');
  };

  const openPdf = async (file) => {
    setError('');
    setNotice('');
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
    if (!isPdf) {
      setError(t('conv.errPdfType'));
      return;
    }
    if (file.size > MAX_PDF) {
      setError(t('conv.errPdfSize'));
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
      setSelectedPages(Array.from({ length: doc.numPages }, (_, index) => index));
    } catch (err) {
      console.error(err);
      setError(t('conv.errRead'));
    } finally {
      setBusy(false);
    }
  };

  const addImages = async (files) => {
    setError('');
    setNotice('');
    const accepted = [];
    let message = '';
    for (const file of files) {
      const okType = file.type === 'image/png' || file.type === 'image/jpeg' || /\.(png|jpe?g)$/i.test(file.name || '');
      if (!okType) {
        message = t('conv.errImageType');
        continue;
      }
      if (file.size > MAX_IMAGE) {
        message = t('conv.errImageSize');
        continue;
      }
      const url = URL.createObjectURL(file);
      const size = await imageSize(url);
      accepted.push({ id: uid(), file, name: file.name || 'image', url, width: size.width, height: size.height });
    }
    if (images.length + accepted.length > MAX_IMAGES) {
      message = t('conv.errMaxImages');
    }
    setImages((prev) => [...prev, ...accepted].slice(0, MAX_IMAGES));
    if (message) setError(message);
  };

  const togglePage = (index) => {
    setSelectedPages((prev) => (
      prev.includes(index)
        ? prev.filter((item) => item !== index)
        : [...prev, index].sort((a, b) => a - b)
    ));
  };

  const selectAllPages = () => setSelectedPages(Array.from({ length: pageCount }, (_, index) => index));

  const removeImage = (id) => {
    setImages((prev) => {
      const target = prev.find((image) => image.id === id);
      if (target) URL.revokeObjectURL(target.url);
      return prev.filter((image) => image.id !== id);
    });
  };

  const moveImage = (id, direction) => {
    setImages((prev) => {
      const index = prev.findIndex((image) => image.id === id);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= prev.length) return prev;
      const next = [...prev];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const convertPdf = async () => {
    if (!bytes) return;
    if (!selectedPages.length) {
      setError(t('conv.errNoPages'));
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await pdfToImagesRemote(bytes, fileName, {
        format,
        dpi,
        quality,
        pages: selectedPages,
      });
      if (!result) {
        setError(t('conv.errBackend'));
        return;
      }
      if (result.error) {
        setError(result.error);
        return;
      }
      downloadBlob(result.blob, result.filename);
      setNotice(t('conv.doneImages'));
    } catch (err) {
      console.error(err);
      setError(t('conv.errConvert'));
    } finally {
      setBusy(false);
    }
  };

  const convertImages = async () => {
    if (!images.length) {
      setError(t('conv.errNoImages'));
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const remote = await imagesToPdfRemote(images, { pageSize });
      if (remote?.error) {
        setError(remote.error);
        return;
      }
      if (remote) {
        downloadBlob(remote.blob, remote.filename);
      } else {
        const out = await imagesToPdfLocal(images, { pageSize });
        downloadBlob(new Blob([out], { type: 'application/pdf' }), 'images-converted.pdf');
      }
      setNotice(t('conv.donePdf'));
    } catch (err) {
      console.error(err);
      setError(t('conv.errConvert'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <React.Fragment>
      <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-start gap-3 mb-4">
        <div>
          <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
            <i className="ti ti-photo fs-4 text-primary"></i>
            <h1 className="fs-3 mb-0">{t('studio.imageTitle')}</h1>
          </div>
          <p className="mb-0 text-secondary">{t('conv.sub')}</p>
        </div>
        <Link to="/studio" className="btn btn-outline-secondary">
          <i className="ti ti-arrow-left"></i> <span>{t('studio.backToStudio')}</span>
        </Link>
      </div>

      {error ? <div className="alert alert-danger py-2">{error}</div> : null}
      {notice ? <div className="alert alert-success py-2">{notice}</div> : null}

      {!mode ? (
        <div className="row g-3">
          <div className="col-12">
            <p className="text-secondary mb-1">{t('conv.chooseHint')}</p>
          </div>
          <div className="col-12 col-md-6">
            <button type="button" className="studio-choice studio-choice-stacked" onClick={() => chooseMode('toImages')}>
              <ChoicePreview kind="toImages" />
              <span className="studio-choice-row">
                <span className="studio-choice-icon"><i className="ti ti-photo"></i></span>
                <span className="studio-choice-text">
                  <strong>{t('conv.toImagesTitle')}</strong>
                  <small>{t('conv.toImagesSub')}</small>
                </span>
                <i className="ti ti-arrow-right studio-choice-arrow"></i>
              </span>
            </button>
          </div>
          <div className="col-12 col-md-6">
            <button type="button" className="studio-choice studio-choice-stacked" onClick={() => chooseMode('toPdf')}>
              <ChoicePreview kind="toPdf" />
              <span className="studio-choice-row">
                <span className="studio-choice-icon"><i className="ti ti-file-type-pdf"></i></span>
                <span className="studio-choice-text">
                  <strong>{t('conv.toPdfTitle')}</strong>
                  <small>{t('conv.toPdfSub')}</small>
                </span>
                <i className="ti ti-arrow-right studio-choice-arrow"></i>
              </span>
            </button>
          </div>
        </div>
      ) : null}

      {mode === 'toImages' && !pdf ? (
        <div className="card">
          <div className="card-body p-4">
            <div className="d-flex justify-content-between align-items-start gap-3 mb-3">
              <div>
                <h2 className="h5 mb-1">{t('conv.uploadPdfHeading')}</h2>
                <p className="text-secondary small mb-0">{t('conv.uploadPdfHint')}</p>
              </div>
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={backToModes}>
                {t('conv.backToModes')}
              </button>
            </div>
            <FileDrop
              accept="application/pdf,.pdf"
              title={busy ? t('wm.loading') : t('conv.dropPdf')}
              hint={t('conv.dropPdfHint')}
              icon="ti-file-type-pdf"
              onFile={openPdf}
              disabled={busy}
            />
          </div>
        </div>
      ) : null}

      {mode === 'toImages' && pdf ? (
        <React.Fragment>
          <div className="studio-toolbar">
            <div className="d-flex align-items-center gap-2 min-w-0">
              <i className="ti ti-file-type-pdf text-danger"></i>
              <strong className="text-truncate">{fileName}</strong>
              <span className="badge bg-secondary-subtle text-secondary">{pageCount} {t('conv.pages')}</span>
            </div>
            <div className="d-flex align-items-center gap-2">
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => { resetPdf(); }}>
                <i className="ti ti-refresh"></i> <span>{t('conv.changeFile')}</span>
              </button>
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={backToModes}>
                {t('conv.backToModes')}
              </button>
            </div>
          </div>

          <div className="row g-3">
            <div className="col-12 col-lg-5 col-xl-4">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('conv.options')}</h2>
                </div>
                <div className="p-3">
                  <label className="form-label small" htmlFor="conv-format">{t('conv.format')}</label>
                  <select id="conv-format" className="form-select form-select-sm mb-3" value={format} onChange={(e) => setFormat(e.target.value)}>
                    <option value="png">PNG</option>
                    <option value="jpg">JPG</option>
                  </select>

                  <label className="form-label small" htmlFor="conv-dpi">{t('conv.dpi')}</label>
                  <select id="conv-dpi" className="form-select form-select-sm mb-3" value={dpi} onChange={(e) => setDpi(Number(e.target.value))}>
                    <option value={96}>96</option>
                    <option value={150}>150</option>
                    <option value={200}>200</option>
                    <option value={300}>300</option>
                  </select>

                  {format === 'jpg' ? (
                    <>
                      <label className="form-label small d-flex justify-content-between" htmlFor="conv-quality">
                        <span>{t('conv.quality')}</span>
                        <span>{quality}%</span>
                      </label>
                      <input
                        id="conv-quality"
                        type="range"
                        className="form-range"
                        min="40"
                        max="100"
                        step="5"
                        value={quality}
                        onChange={(e) => setQuality(Number(e.target.value))}
                      />
                    </>
                  ) : null}

                  <p className="small text-secondary mb-0 mt-2">{t('conv.imagesNote')}</p>
                </div>
                <div className="studio-panel-foot">
                  <button type="button" className="btn btn-primary w-100" onClick={convertPdf} disabled={busy || !selectedPages.length}>
                    {busy ? (
                      <><span className="spinner-border spinner-border-sm me-2"></span>{t('conv.converting')}</>
                    ) : (
                      <><i className="ti ti-download"></i> {t('conv.downloadImages')}</>
                    )}
                  </button>
                </div>
              </div>
            </div>

            <div className="col-12 col-lg-7 col-xl-8">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('conv.preview')}</h2>
                  <span className="badge bg-secondary-subtle text-secondary">
                    {selectedPages.length} / {pageCount} {t('conv.pages')}
                  </span>
                </div>
                <div className="d-flex gap-2 px-3 py-2 border-bottom">
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={selectAllPages}>
                    {t('conv.selectAll')}
                  </button>
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setSelectedPages([])}>
                    {t('conv.selectNone')}
                  </button>
                </div>
                <div className="studio-page-grid">
                  {Array.from({ length: pageCount }, (_, pageIndex) => (
                    <PdfThumb
                      key={pageIndex}
                      pdf={pdf}
                      pageIndex={pageIndex}
                      selected={selectedPages.includes(pageIndex)}
                      onToggle={togglePage}
                    />
                  ))}
                </div>
              </div>
            </div>
          </div>
        </React.Fragment>
      ) : null}

      {mode === 'toPdf' ? (
        <React.Fragment>
          <div className="studio-toolbar">
            <div className="d-flex align-items-center gap-2">
              <i className="ti ti-photo text-primary"></i>
              <strong>{t('conv.toPdfTitle')}</strong>
              <span className="badge bg-secondary-subtle text-secondary">{images.length} {t('conv.images')}</span>
            </div>
            <button type="button" className="btn btn-sm btn-outline-secondary" onClick={backToModes}>
              {t('conv.backToModes')}
            </button>
          </div>

          <div className="row g-3">
            <div className="col-12 col-lg-8">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('conv.images')}</h2>
                  <span className="badge bg-secondary-subtle text-secondary">{images.length}</span>
                </div>
                <div className="p-3 border-bottom">
                  <FileDrop
                    accept="image/png,image/jpeg,.png,.jpg,.jpeg"
                    title={t('conv.dropImages')}
                    hint={t('conv.dropImagesHint')}
                    icon="ti-photo-up"
                    onFiles={addImages}
                    multiple
                    compact
                  />
                </div>

                {images.length ? (
                  <div className="studio-image-grid">
                    {images.map((image, index) => (
                      <div className="studio-image-card" key={image.id}>
                        <img src={image.url} alt={image.name} />
                        <div className="studio-image-meta">
                          <span className="text-truncate">{image.name}</span>
                          <div className="d-flex gap-1">
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-secondary"
                              onClick={() => moveImage(image.id, -1)}
                              disabled={index === 0}
                              aria-label={t('conv.moveUp')}
                              title={t('conv.moveUp')}
                            >
                              <i className="ti ti-arrow-up"></i>
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-secondary"
                              onClick={() => moveImage(image.id, 1)}
                              disabled={index === images.length - 1}
                              aria-label={t('conv.moveDown')}
                              title={t('conv.moveDown')}
                            >
                              <i className="ti ti-arrow-down"></i>
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-danger"
                              onClick={() => removeImage(image.id)}
                              aria-label={t('conv.remove')}
                              title={t('conv.remove')}
                            >
                              <i className="ti ti-trash"></i>
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="studio-empty">
                    <i className="ti ti-photo fs-3 d-block mb-2"></i>
                    <span>{t('conv.noImages')}</span>
                  </div>
                )}
              </div>
            </div>

            <div className="col-12 col-lg-4">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('conv.options')}</h2>
                </div>
                <div className="p-3">
                  <label className="form-label small" htmlFor="conv-page-size">{t('conv.pageSize')}</label>
                  <select id="conv-page-size" className="form-select form-select-sm" value={pageSize} onChange={(e) => setPageSize(e.target.value)}>
                    <option value="a4">{t('conv.a4')}</option>
                    <option value="image">{t('conv.matchImage')}</option>
                  </select>
                  <p className="small text-secondary mb-0 mt-3">{t('conv.pdfNote')}</p>
                </div>
                <div className="studio-panel-foot">
                  <button type="button" className="btn btn-primary w-100" onClick={convertImages} disabled={busy || !images.length}>
                    {busy ? (
                      <><span className="spinner-border spinner-border-sm me-2"></span>{t('conv.converting')}</>
                    ) : (
                      <><i className="ti ti-file-type-pdf"></i> {t('conv.buildPdf')}</>
                    )}
                  </button>
                </div>
              </div>
            </div>
          </div>

          <div className="row g-3 mt-1">
            <div className="col-12">
              <div className="studio-panel">
                <div className="studio-panel-head">
                  <h2 className="h6 mb-0">{t('conv.pdfPreview')}</h2>
                  <span className="badge bg-secondary-subtle text-secondary">{images.length} {t('conv.pages')}</span>
                </div>
                {images.length ? (
                  <div className="studio-pdf-grid">
                    {images.map((image, index) => {
                      const landscape = image.width > image.height * 1.2;
                      const a4 = pageSize === 'a4';
                      const ratio = a4
                        ? (landscape ? '842 / 595' : '595 / 842')
                        : `${image.width} / ${image.height}`;
                      return (
                        <div
                          className={`studio-pdf-sheet${a4 ? '' : ' is-full'}`}
                          style={{ aspectRatio: ratio }}
                          key={image.id}
                        >
                          <img src={image.url} alt="" />
                          <span className="studio-pdf-sheet-number">{index + 1}</span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="studio-empty">
                    <span>{t('conv.noImages')}</span>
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
