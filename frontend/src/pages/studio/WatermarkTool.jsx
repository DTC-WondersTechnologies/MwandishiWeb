import React from 'react';
import { Link } from 'react-router-dom';
import { useLang } from '../../context.jsx';
import FileDrop from '../../components/studio/FileDrop.jsx';
import PdfPageViewer from '../../components/studio/PdfPageViewer.jsx';
import { loadPdfDocument, getPdfPageSizes } from '../../lib/pdf/pdfjs.js';
import { scanWatermarks } from '../../lib/pdf/watermarkDetect.js';
import { scanWatermarksRemote, removeWatermarksRemote, addWatermarksRemote } from '../../lib/pdf/watermarkApi.js';
import { applyImagePlacements } from '../../lib/pdf/watermarkApply.js';
import { coverCandidates } from '../../lib/pdf/watermarkRemove.js';

const MAX_PDF = 25 * 1024 * 1024;
const MAX_PNG = 10 * 1024 * 1024;
const clamp = (n, min, max) => Math.min(max, Math.max(min, n));
const uid = () => (window.crypto?.randomUUID ? window.crypto.randomUUID() : `id-${Date.now()}-${Math.random().toString(16).slice(2)}`);

function downloadBytes(data, filename) {
  const blob = new Blob([data], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function imageAspect(url) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img.naturalWidth / img.naturalHeight || 1);
    img.onerror = () => resolve(1);
    img.src = url;
  });
}

function WmChoicePreview({ kind }) {
  const doc = (extra = '', children = null) => (
    <span className={`studio-preview-doc${extra}`}>
      <i className="ti ti-file-type-pdf"></i>
      <small>PDF</small>
      {children}
    </span>
  );

  return (
    <span className="studio-choice-preview" aria-hidden="true">
      {kind === 'remove' ? (
        <>
          {doc(' is-marked', <span className="studio-preview-mark">SAMPLE</span>)}
          <i className="ti ti-arrow-right studio-preview-arrow"></i>
          {doc(' is-clean', <span className="studio-preview-badge"><i className="ti ti-check"></i></span>)}
        </>
      ) : (
        <>
          {doc()}
          <i className="ti ti-arrow-right studio-preview-arrow"></i>
          {doc(' is-stamped', <span className="studio-preview-stamp"><i className="ti ti-droplet"></i></span>)}
        </>
      )}
    </span>
  );
}

export default function WatermarkTool() {
  const { t } = useLang();

  const [mode, setMode] = React.useState(null); // null | 'remove' | 'add'
  const [fileName, setFileName] = React.useState('');
  const [bytes, setBytes] = React.useState(null);
  const [pdfState, setPdfState] = React.useState(null); // { pdf, sizes, pageCount }
  const [loading, setLoading] = React.useState(false);

  const [scanState, setScanState] = React.useState('idle'); // idle | scanning | done
  const [candidates, setCandidates] = React.useState([]);
  const [selectedCandidates, setSelectedCandidates] = React.useState([]);

  const [images, setImages] = React.useState([]);
  const [placements, setPlacements] = React.useState([]);
  const [selectedPlacementId, setSelectedPlacementId] = React.useState(null);
  const [activePage, setActivePage] = React.useState(0);
  const [zoom, setZoom] = React.useState(1);

  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const scanSeq = React.useRef(0);

  const stem = (fileName || 'document').replace(/\.pdf$/i, '');
  const selectedPlacement = placements.find((p) => p.id === selectedPlacementId);

  const clearModeData = () => {
    scanSeq.current += 1;
    setCandidates([]);
    setSelectedCandidates([]);
    setScanState('idle');
    setImages([]);
    setPlacements([]);
    setSelectedPlacementId(null);
    setActivePage(0);
    setNotice('');
  };

  const resetFile = () => {
    setFileName('');
    setBytes(null);
    setPdfState(null);
    setError('');
    clearModeData();
  };

  const openPdf = async (file) => {
    setError('');
    setNotice('');
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
    if (!isPdf) {
      setError(t('wm.errType'));
      return;
    }
    if (file.size > MAX_PDF) {
      setError(t('wm.errSize'));
      return;
    }

    setLoading(true);
    resetFile();
    try {
      const buffer = new Uint8Array(await file.arrayBuffer());
      const pdf = await loadPdfDocument(buffer);
      const sizes = await getPdfPageSizes(pdf);
      setFileName(file.name);
      setBytes(buffer);
      setPdfState({ pdf, sizes, pageCount: pdf.numPages });
      scanPdf(buffer);
    } catch (err) {
      console.error(err);
      setError(t('wm.errRead'));
    } finally {
      setLoading(false);
    }
  };

  const scanPdf = async (rawBytes) => {
    if (!rawBytes) return;
    const seq = ++scanSeq.current;
    setScanState('scanning');
    setError('');
    try {
      // The server sees image layers too; if it is unreachable, the text and
      // annotation layers are still scanned in the browser.
      let result = await scanWatermarksRemote(rawBytes);
      if (scanSeq.current !== seq) return;
      if (!result) result = await scanWatermarks(rawBytes);
      if (scanSeq.current !== seq) return;
      setCandidates(result.candidates);
      setSelectedCandidates(result.candidates.map((c) => c.id));
      setScanState('done');
    } catch (err) {
      if (scanSeq.current !== seq) return;
      console.error(err);
      setScanState('idle');
      setError(t('wm.errScan'));
    }
  };

  const chooseMode = (next) => {
    setMode(next);
    setError('');
    setNotice('');
    if (next === 'remove' && bytes && scanState === 'idle') scanPdf(bytes);
  };

  const backToModes = () => {
    setMode(null);
    setError('');
    setNotice('');
  };

  const makeImage = async (file) => {
    const isPng = file.type === 'image/png' || /\.png$/i.test(file.name || '');
    if (!isPng) throw new Error('not-png');
    if (file.size > MAX_PNG) throw new Error('too-big');
    const buffer = new Uint8Array(await file.arrayBuffer());
    const dataUrl = URL.createObjectURL(file);
    const aspect = await imageAspect(dataUrl);
    return { id: uid(), name: file.name, bytes: buffer, dataUrl, aspect };
  };

  const addPlacement = (image, pageIndex, point) => {
    const size = pdfState?.sizes?.[pageIndex] || { width: 595, height: 842 };
    let wPct = image.aspect >= 1 ? 0.35 : 0.25;
    let hPct = (wPct * size.width) / (image.aspect * size.height);
    if (hPct > 0.7) {
      const k = 0.7 / hPct;
      wPct *= k;
      hPct *= k;
    }
    const xPct = clamp((point?.x ?? 0.5) - wPct / 2, 0, 1 - wPct);
    const yPct = clamp((point?.y ?? 0.5) - hPct / 2, 0, 1 - hPct);
    const placement = {
      id: uid(),
      imageId: image.id,
      pageIndex,
      xPct,
      yPct,
      wPct,
      hPct,
      opacity: 0.4,
      dataUrl: image.dataUrl,
    };
    setPlacements((prev) => [...prev, placement]);
    setSelectedPlacementId(placement.id);
  };

  const handlePng = async (file, pageIndex = activePage, point = null) => {
    setError('');
    try {
      const image = await makeImage(file);
      setImages((prev) => [...prev, image]);
      addPlacement(image, Math.min(pageIndex, (pdfState?.pageCount || 1) - 1), point);
      setActivePage(Math.min(pageIndex, (pdfState?.pageCount || 1) - 1));
    } catch (err) {
      setError(err.message === 'too-big' ? t('wm.errImageSize') : t('wm.errImage'));
    }
  };

  const updatePlacement = (id, patch) => {
    setPlacements((prev) => prev.map((p) => (p.id === id ? { ...p, ...patch } : p)));
  };

  const deletePlacement = (id) => {
    setPlacements((prev) => prev.filter((p) => p.id !== id));
    setSelectedPlacementId((current) => (current === id ? null : current));
  };

  const exportAdd = async () => {
    if (!bytes || !placements.length) {
      setError(t('wm.errNoPlacement'));
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      // Backend engine first: PyMuPDF stamps the images server-side.
      const remote = await addWatermarksRemote(bytes, placements, images, fileName || 'document.pdf');
      if (remote) {
        downloadBytes(remote.bytes, remote.filename || `${stem}-watermarked.pdf`);
      } else {
        // Offline fallback keeps the tool usable without the backend.
        const out = await applyImagePlacements(bytes, placements, images);
        downloadBytes(out, `${stem}-watermarked.pdf`);
      }
      setNotice(t('wm.exported'));
    } catch (err) {
      console.error(err);
      setError(t('wm.errExport'));
    } finally {
      setBusy(false);
    }
  };

  const cleanSelected = async () => {
    const chosen = candidates.filter((c) => selectedCandidates.includes(c.id));
    if (!bytes || !chosen.length) {
      setError(t('wm.errNoCandidate'));
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const remote = await removeWatermarksRemote(bytes, chosen, fileName || 'document.pdf');
      if (remote) {
        downloadBytes(remote.bytes, remote.filename || `${stem}-cleaned.pdf`);
        setNotice(t('wm.cleanedServer'));
      } else {
        // Offline fallback: paint over the areas so the user still gets a file.
        const out = await coverCandidates(bytes, chosen);
        downloadBytes(out, `${stem}-cleaned-preview.pdf`);
        setNotice(t('wm.cleanDone'));
      }
    } catch (err) {
      console.error(err);
      setError(t('wm.errExport'));
    } finally {
      setBusy(false);
    }
  };

  const toggleCandidate = (id) => {
    setSelectedCandidates((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  return (
    <React.Fragment>
      <div className="d-flex flex-column flex-md-row justify-content-between align-items-md-start gap-3 mb-4">
        <div>
          <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
            <i className="ti ti-droplet fs-4 text-primary"></i>
            <h1 className="fs-3 mb-0">{t('studio.watermarkTitle')}</h1>
          </div>
          <p className="mb-0 text-secondary">{t('wm.sub')}</p>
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
            <p className="text-secondary mb-1">{t('wm.chooseHint')}</p>
          </div>
          <div className="col-12 col-md-6">
            <button type="button" className="studio-choice studio-choice-stacked" onClick={() => chooseMode('remove')}>
              <WmChoicePreview kind="remove" />
              <span className="studio-choice-row">
                <span className="studio-choice-icon"><i className="ti ti-eraser"></i></span>
                <span className="studio-choice-text">
                  <strong>{t('wm.removeTitle')}</strong>
                  <small>{t('wm.removeSub')}</small>
                </span>
                <i className="ti ti-arrow-right studio-choice-arrow"></i>
              </span>
            </button>
          </div>
          <div className="col-12 col-md-6">
            <button type="button" className="studio-choice studio-choice-stacked" onClick={() => chooseMode('add')}>
              <WmChoicePreview kind="add" />
              <span className="studio-choice-row">
                <span className="studio-choice-icon"><i className="ti ti-droplet"></i></span>
                <span className="studio-choice-text">
                  <strong>{t('wm.addTitle')}</strong>
                  <small>{t('wm.addSub')}</small>
                </span>
                <i className="ti ti-arrow-right studio-choice-arrow"></i>
              </span>
            </button>
          </div>
        </div>
      ) : null}

      {mode && !pdfState ? (
        <div className="card">
          <div className="card-body p-4">
            <div className="d-flex justify-content-between align-items-start gap-3 mb-3">
              <div>
                <h2 className="h5 mb-1">{mode === 'remove' ? t('wm.uploadRemoveHeading') : t('wm.uploadAddHeading')}</h2>
                <p className="text-secondary small mb-0">{t('wm.uploadPdfHint')}</p>
              </div>
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={backToModes}>
                {t('wm.backToModes')}
              </button>
            </div>
            <FileDrop
              accept="application/pdf,.pdf"
              title={loading ? t('wm.loading') : t('wm.dropPdf')}
              hint={t('wm.dropPdfHint')}
              icon="ti-file-type-pdf"
              onFile={openPdf}
              disabled={loading}
            />
          </div>
        </div>
      ) : null}

      {mode && pdfState ? (
        <React.Fragment>
          <div className="studio-toolbar">
            <div className="d-flex align-items-center gap-2 min-w-0">
              <i className="ti ti-file-type-pdf text-danger"></i>
              <strong className="text-truncate">{fileName}</strong>
              <span className="badge bg-secondary-subtle text-secondary">{pdfState.pageCount} {t('wm.pages')}</span>
            </div>
            <div className="d-flex align-items-center gap-2">
              <div className="btn-group btn-group-sm" role="group" aria-label={t('wm.zoom')}>
                <button type="button" className="btn btn-outline-secondary" onClick={() => setZoom((z) => clamp(z - 0.2, 0.6, 2))} aria-label={t('wm.zoomOut')}>
                  <i className="ti ti-minus"></i>
                </button>
                <button type="button" className="btn btn-outline-secondary" onClick={() => setZoom(1)}>
                  {Math.round(zoom * 100)}%
                </button>
                <button type="button" className="btn btn-outline-secondary" onClick={() => setZoom((z) => clamp(z + 0.2, 0.6, 2))} aria-label={t('wm.zoomIn')}>
                  <i className="ti ti-plus"></i>
                </button>
              </div>
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={resetFile}>
                <i className="ti ti-refresh"></i> <span>{t('wm.changeFile')}</span>
              </button>
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={backToModes}>
                {t('wm.backToModes')}
              </button>
            </div>
          </div>

          <div className="row g-3">
            <div className="col-12 col-lg-4">
              {mode === 'remove' ? (
                <div className="studio-panel">
                  <div className="studio-panel-head">
                    <h2 className="h6 mb-0">{t('wm.candidates')}</h2>
                    <span className="badge bg-secondary-subtle text-secondary">{candidates.length}</span>
                  </div>

                  {scanState === 'scanning' ? (
                    <div className="studio-empty">
                      <span className="spinner-border spinner-border-sm me-2" role="status"></span>
                      {t('wm.scanning')}
                    </div>
                  ) : null}

                  {scanState !== 'scanning' && candidates.length === 0 ? (
                    <div className="studio-empty">
                      <i className="ti ti-eye-off fs-3 d-block mb-2"></i>
                      <strong className="d-block">{t('wm.noCandidates')}</strong>
                      <span>{t('wm.noCandidatesSub')}</span>
                    </div>
                  ) : null}

                  {candidates.length ? (
                    <>
                      <div className="d-flex gap-2 px-3 py-2 border-bottom">
                        <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setSelectedCandidates(candidates.map((c) => c.id))}>
                          {t('wm.selectAll')}
                        </button>
                        <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setSelectedCandidates([])}>
                          {t('wm.selectNone')}
                        </button>
                        <button type="button" className="btn btn-sm btn-outline-primary ms-auto" onClick={() => scanPdf(bytes)}>
                          <i className="ti ti-refresh"></i>
                        </button>
                      </div>
                      <ul className="studio-candidate-list">
                        {candidates.map((candidate) => (
                          <li key={candidate.id}>
                            <label className="studio-candidate-row">
                              <input
                                type="checkbox"
                                className="form-check-input mt-1"
                                checked={selectedCandidates.includes(candidate.id)}
                                onChange={() => toggleCandidate(candidate.id)}
                              />
                              <span className="flex-grow-1 min-w-0">
                                <span className="d-flex align-items-center gap-2">
                                  <span className="badge bg-light text-secondary border">{t('wm.page')} {candidate.pageIndex + 1}</span>
                                  <span className="studio-confidence">{candidate.score}%</span>
                                </span>
                                <span className="d-block text-truncate mt-1">{candidate.text}</span>
                                <span className="d-block small text-secondary">
                                  {candidate.kind === 'annotation'
                                    ? t('wm.kindAnnotation')
                                    : candidate.kind === 'image'
                                      ? t('wm.kindImage')
                                      : t('wm.kindText')}
                                </span>
                              </span>
                            </label>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : null}

                  <div className="studio-panel-foot">
                    <p className="small text-secondary mb-2">{t('wm.cleanNote')}</p>
                    <button
                      type="button"
                      className="btn btn-primary w-100"
                      onClick={cleanSelected}
                      disabled={busy || !selectedCandidates.length}
                    >
                      {busy ? (
                        <><span className="spinner-border spinner-border-sm me-2"></span>{t('wm.cleaning')}</>
                      ) : (
                        <><i className="ti ti-eraser"></i> {t('wm.cleanSelected')}</>
                      )}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="studio-panel">
                  <div className="studio-panel-head">
                    <h2 className="h6 mb-0">{t('wm.images')}</h2>
                    <span className="badge bg-secondary-subtle text-secondary">{images.length}</span>
                  </div>

                  <div className="p-3 border-bottom">
                    <FileDrop
                      accept="image/png,.png"
                      title={t('wm.dropPng')}
                      hint={t('wm.dropPngHint')}
                      icon="ti-photo"
                      onFile={(file) => handlePng(file, activePage, null)}
                      compact
                    />
                    <div className="d-flex align-items-center gap-2 mt-2">
                      <label className="small text-secondary" htmlFor="wm-page">{t('wm.page')}</label>
                      <select
                        id="wm-page"
                        className="form-select form-select-sm"
                        value={activePage}
                        onChange={(e) => setActivePage(Number(e.target.value))}
                      >
                        {Array.from({ length: pdfState.pageCount }, (_, i) => (
                          <option key={i} value={i}>{i + 1}</option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {candidates.length ? (
                    <p className="small text-secondary px-3 pt-2 mb-0">{t('wm.existingNote')}</p>
                  ) : null}

                  {images.length ? (
                    <ul className="studio-image-list">
                      {images.map((image) => (
                        <li key={image.id}>
                          <img src={image.dataUrl} alt="" />
                          <span className="flex-grow-1 text-truncate small">{image.name}</span>
                          <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => addPlacement(image, activePage, null)}>
                            {t('wm.place')}
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="studio-empty">
                      <i className="ti ti-photo fs-3 d-block mb-2"></i>
                      <span>{t('wm.noImages')}</span>
                    </div>
                  )}

                  <div className="studio-panel-head border-top">
                    <h2 className="h6 mb-0">{t('wm.placements')}</h2>
                    <span className="badge bg-secondary-subtle text-secondary">{placements.length}</span>
                  </div>

                  {placements.length ? (
                    <ul className="studio-placement-list">
                      {placements.map((placement) => (
                        <li key={placement.id}>
                          <button
                            type="button"
                            className={`studio-placement-row${placement.id === selectedPlacementId ? ' is-selected' : ''}`}
                            onClick={() => setSelectedPlacementId(placement.id)}
                          >
                            <img src={placement.dataUrl} alt="" />
                            <span className="flex-grow-1 text-start">
                              <span className="d-block small">{t('wm.page')} {placement.pageIndex + 1}</span>
                              <span className="d-block text-secondary small">{Math.round((placement.opacity || 0) * 100)}%</span>
                            </span>
                          </button>
                          <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => deletePlacement(placement.id)} aria-label={t('wm.delete')}>
                            <i className="ti ti-trash"></i>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="studio-empty">
                      <span>{t('wm.noPlacements')}</span>
                    </div>
                  )}

                  {selectedPlacement ? (
                    <div className="px-3 py-2 border-top">
                      <label className="form-label small d-flex justify-content-between" htmlFor="wm-opacity">
                        <span>{t('wm.opacity')}</span>
                        <span>{Math.round((selectedPlacement.opacity || 0) * 100)}%</span>
                      </label>
                      <input
                        id="wm-opacity"
                        type="range"
                        className="form-range"
                        min="0.05"
                        max="1"
                        step="0.05"
                        value={selectedPlacement.opacity}
                        onChange={(e) => updatePlacement(selectedPlacement.id, { opacity: Number(e.target.value) })}
                      />
                    </div>
                  ) : null}

                  <div className="studio-panel-foot">
                    <p className="small text-secondary mb-2">{t('wm.addHint')}</p>
                    <button type="button" className="btn btn-primary w-100" onClick={exportAdd} disabled={busy || !placements.length}>
                      {busy ? (
                        <><span className="spinner-border spinner-border-sm me-2"></span>{t('wm.exporting')}</>
                      ) : (
                        <><i className="ti ti-download"></i> {t('wm.export')}</>
                      )}
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="col-12 col-lg-8">
              <div className="studio-viewer">
                {Array.from({ length: pdfState.pageCount }, (_, pageIndex) => (
                  <PdfPageViewer
                    key={pageIndex}
                    pdf={pdfState.pdf}
                    pageIndex={pageIndex}
                    zoom={zoom}
                    candidates={mode === 'remove' ? candidates : []}
                    selectedCandidateIds={mode === 'remove' ? selectedCandidates : []}
                    onToggleCandidate={mode === 'remove' ? toggleCandidate : undefined}
                    placements={mode === 'add' ? placements : []}
                    selectedPlacementId={selectedPlacementId}
                    onSelectPlacement={setSelectedPlacementId}
                    onChangePlacement={updatePlacement}
                    onDeletePlacement={deletePlacement}
                    onDropPng={mode === 'add' ? handlePng : undefined}
                  />
                ))}
              </div>
            </div>
          </div>
        </React.Fragment>
      ) : null}
    </React.Fragment>
  );
}
