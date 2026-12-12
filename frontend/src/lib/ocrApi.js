import { backendBase } from './store.js';

const TIMEOUT = 180000;

export async function ocrImageRemote(file, { mode = 'auto' } = {}) {
  const base = backendBase();
  if (!base) return null;
  const form = new FormData();
  form.append('file', file, file.name || 'image.png');
  form.append('mode', mode);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
  let res;
  try {
    res = await fetch(`${base}/studio/ocr/image`, {
      method: 'POST',
      body: form,
      signal: controller.signal,
    });
  } catch {
    return null; // backend unreachable -> caller may fallback
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).detail || ''; } catch { /* ignore */ }
    // Old backend / missing endpoint / engine down: fall back to browser OCR.
    if ([404, 405, 500, 501, 503].includes(res.status)) return null;
    return { error: detail || 'OCR failed.' };
  }
  return await res.json();
}

export async function ocrPdfRemote(file, { mode = 'auto', maxPages = 12 } = {}) {
  const base = backendBase();
  if (!base) return null;
  const form = new FormData();
  form.append('file', file, file.name || 'document.pdf');
  form.append('mode', mode);
  form.append('max_pages', String(maxPages));
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
  let res;
  try {
    res = await fetch(`${base}/studio/ocr/pdf`, {
      method: 'POST',
      body: form,
      signal: controller.signal,
    });
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).detail || ''; } catch { /* ignore */ }
    // Old backend / missing endpoint / engine down: fall back to browser OCR.
    if ([404, 405, 500, 501, 503].includes(res.status)) return null;
    return { error: detail || 'OCR failed.' };
  }
  return await res.json();
}
