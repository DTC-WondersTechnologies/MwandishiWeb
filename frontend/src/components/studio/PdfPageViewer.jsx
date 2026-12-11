import React from 'react';

const clamp = (n, min, max) => Math.min(max, Math.max(min, n));

export default function PdfPageViewer({
  pdf,
  pageIndex,
  zoom = 1,
  candidates = [],
  selectedCandidateIds = [],
  onToggleCandidate,
  placements = [],
  selectedPlacementId,
  onSelectPlacement,
  onChangePlacement,
  onDeletePlacement,
  onDropPng,
}) {
  const canvasRef = React.useRef(null);
  const pageRef = React.useRef(null);
  const [size, setSize] = React.useState({ width: 0, height: 0 });
  const [over, setOver] = React.useState(false);

  React.useEffect(() => {
    let cancelled = false;
    let task;
    const canvas = canvasRef.current;
    if (!canvas) return undefined;

    (async () => {
      try {
        const page = await pdf.getPage(pageIndex + 1);
        if (cancelled) return;
        const viewport = page.getViewport({ scale: 1.35 * zoom });
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.floor(viewport.width * dpr);
        canvas.height = Math.floor(viewport.height * dpr);
        canvas.style.width = `${viewport.width}px`;
        canvas.style.height = `${viewport.height}px`;
        setSize({ width: viewport.width, height: viewport.height });

        task = page.render({
          canvas,
          canvasContext: canvas.getContext('2d'),
          viewport,
          transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
        });
        await task.promise;
      } catch (err) {
        if (err?.name !== 'RenderingCancelledException') {
          // A page can fail to render without breaking the rest of the tool.
          console.error('PDF page render failed', err);
        }
      }
    })();

    return () => {
      cancelled = true;
      if (task) task.cancel();
    };
  }, [pdf, pageIndex, zoom]);

  const pagePlacements = placements.filter((p) => p.pageIndex === pageIndex);
  const pageCandidates = candidates.filter((c) => c.pageIndex === pageIndex);
  const CandidateTag = typeof onToggleCandidate === 'function' ? 'button' : 'div';

  const startDrag = (e, placement) => {
    e.preventDefault();
    e.stopPropagation();
    onSelectPlacement?.(placement.id);
    const rect = pageRef.current?.getBoundingClientRect();
    if (!rect) return;

    const start = { x: e.clientX, y: e.clientY, px: placement.xPct, py: placement.yPct, w: placement.wPct, h: placement.hPct };
    const move = (ev) => {
      onChangePlacement?.(placement.id, {
        xPct: clamp(start.px + (ev.clientX - start.x) / rect.width, 0, 1 - start.w),
        yPct: clamp(start.py + (ev.clientY - start.y) / rect.height, 0, 1 - start.h),
      });
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  };

  const startResize = (e, placement) => {
    e.preventDefault();
    e.stopPropagation();
    const rect = pageRef.current?.getBoundingClientRect();
    if (!rect) return;

    const ratio = placement.hPct / placement.wPct;
    const start = { x: e.clientX, w: placement.wPct, px: placement.xPct, py: placement.yPct };
    const move = (ev) => {
      const width = clamp(start.w + (ev.clientX - start.x) / rect.width, 0.04, 1 - start.px);
      const height = Math.min(ratio * width, 1 - start.py);
      onChangePlacement?.(placement.id, { wPct: height / ratio, hPct: height });
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  };

  const drop = (e) => {
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files?.[0];
    if (!file || !onDropPng) return;
    const rect = pageRef.current?.getBoundingClientRect();
    if (!rect) return;
    onDropPng(file, pageIndex, {
      x: (e.clientX - rect.left) / rect.width,
      y: (e.clientY - rect.top) / rect.height,
    });
  };

  return (
    <div className="studio-page-wrap">
      <div className="studio-page-label">{pageIndex + 1}</div>
      <div
        ref={pageRef}
        className={`studio-page${over ? ' is-over' : ''}`}
        style={{ width: size.width || undefined, height: size.height || undefined }}
        onPointerDown={(e) => {
          if (e.target === e.currentTarget) onSelectPlacement?.(null);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <canvas ref={canvasRef} className="studio-page-canvas" />

        <div className="studio-page-overlay" onPointerDown={(e) => { if (e.target === e.currentTarget) onSelectPlacement?.(null); }}>
          {pageCandidates.map((candidate) => (
            <CandidateTag
              key={candidate.id}
              {...(CandidateTag === 'button' ? {
                type: 'button',
                onClick: (e) => {
                  e.stopPropagation();
                  onToggleCandidate?.(candidate.id);
                },
              } : {})}
              className={`studio-candidate${CandidateTag === 'div' ? ' is-static' : ''}${selectedCandidateIds.includes(candidate.id) ? ' is-selected' : ''}`}
              style={{
                left: `${candidate.bbox.x * 100}%`,
                top: `${candidate.bbox.y * 100}%`,
                width: `${candidate.bbox.w * 100}%`,
                height: `${candidate.bbox.h * 100}%`,
              }}
              title={candidate.text}
            >
              <span>{candidate.text}</span>
            </CandidateTag>
          ))}

          {pagePlacements.map((placement) => {
            const selected = placement.id === selectedPlacementId;
            return (
              <div
                key={placement.id}
                className={`studio-placement${selected ? ' is-selected' : ''}`}
                style={{
                  left: `${placement.xPct * 100}%`,
                  top: `${placement.yPct * 100}%`,
                  width: `${placement.wPct * 100}%`,
                  height: `${placement.hPct * 100}%`,
                }}
                onPointerDown={(e) => startDrag(e, placement)}
              >
                <img src={placement.dataUrl} alt="" draggable={false} style={{ opacity: placement.opacity }} />
                {selected ? (
                  <>
                    <button
                      type="button"
                      className="studio-placement-delete"
                      onPointerDown={(e) => e.stopPropagation()}
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeletePlacement?.(placement.id);
                      }}
                      aria-label="Delete"
                    >
                      <i className="ti ti-x"></i>
                    </button>
                    <span
                      className="studio-placement-resize"
                      onPointerDown={(e) => startResize(e, placement)}
                      aria-hidden="true"
                    />
                  </>
                ) : null}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
