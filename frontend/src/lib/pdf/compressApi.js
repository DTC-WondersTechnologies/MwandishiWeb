import { backendBase } from '../store.js';

// Image-first compression runs on the server. The browser fallback only
// rewrites the PDF structure, so it is used when the backend is unreachable.
const TIMEOUT = 180000;

export async function compressPdfRemote(bytes, filename, { level, grayscale, stripMetadata }) {
  const base = backendBase();
  if (!base) return null;

  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), filename || 'document.pdf');
  form.append('level', level);
  form.append('grayscale', String(Boolean(grayscale)));
  form.append('stripMetadata', String(Boolean(stripMetadata)));

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
  let res;
  try {
    res = await fetch(`${base}/studio/pdf/compress`, {
      method: 'POST',
      body: form,
      signal: controller.signal,
    });
  } catch (e) {
    return null;
  } finally {
    clearTimeout(timer);
  }

  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).detail || ''; } catch (e) { /* not JSON */ }
    return { error: detail || 'Compression failed.' };
  }

  const match = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
  return {
    blob: await res.blob(),
    filename: match ? match[1] : 'document-compressed.pdf',
  };
}
