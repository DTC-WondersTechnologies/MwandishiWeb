import { backendBase } from '../store.js';

// Server-side watermark work: PyMuPDF finds image watermarks the browser cannot
// see and deletes content instead of painting over it. Every call returns null
// when the backend is unreachable so the tool can fall back to its local
// preview path.
const SCAN_TIMEOUT = 45000;
const REMOVE_TIMEOUT = 60000;

async function postForm(path, form, timeout) {
  const base = backendBase();
  if (!base) return null;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    return await fetch(`${base}${path}`, {
      method: 'POST',
      body: form,
      signal: controller.signal,
    });
  } catch (e) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function scanWatermarksRemote(bytes) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), 'document.pdf');
  const res = await postForm('/studio/pdf/watermark/scan', form, SCAN_TIMEOUT);
  if (!res || !res.ok) return null;
  try {
    const body = await res.json();
    if (!body?.ok || !Array.isArray(body.candidates)) return null;
    return { candidates: body.candidates, pageCount: body.pageCount };
  } catch (e) {
    return null;
  }
}

export async function removeWatermarksRemote(bytes, candidates, filename = 'document.pdf') {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), filename);
  form.append('candidates', JSON.stringify(candidates.map((candidate) => ({
    pageIndex: candidate.pageIndex,
    kind: candidate.kind,
    xref: candidate.xref || 0,
    bbox: candidate.bbox,
  }))));
  const res = await postForm('/studio/pdf/watermark/remove', form, REMOVE_TIMEOUT);
  if (!res || !res.ok) return null;
  try {
    const out = new Uint8Array(await res.arrayBuffer());
    const match = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
    return { bytes: out, filename: match ? match[1] : null };
  } catch (e) {
    return null;
  }
}

export async function addWatermarksRemote(bytes, placements, images, filename = 'document.pdf') {
  const usedIds = new Set(placements.map((p) => p.imageId));
  const usedImages = images.filter((img) => usedIds.has(img.id));
  if (!placements.length || !usedImages.length) return null;

  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), filename);
  form.append('placements', JSON.stringify(placements.map((p) => ({
    pageIndex: p.pageIndex,
    imageId: p.imageId,
    bbox: { x: p.xPct, y: p.yPct, w: p.wPct, h: p.hPct },
    opacity: p.opacity ?? 0.4,
  }))));
  usedImages.forEach((img) => {
    form.append('images', new Blob([img.bytes], { type: 'image/png' }), `${img.id}.png`);
  });

  const res = await postForm('/studio/pdf/watermark/add', form, REMOVE_TIMEOUT);
  if (!res || !res.ok) return null;
  try {
    const out = new Uint8Array(await res.arrayBuffer());
    const match = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
    return { bytes: out, filename: match ? match[1] : null };
  } catch (e) {
    return null;
  }
}
