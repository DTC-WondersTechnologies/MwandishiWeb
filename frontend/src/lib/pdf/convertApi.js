import { backendBase } from '../store.js';

// Server-side conversion. PyMuPDF handles page rendering and JPEG quality;
// the browser path below covers images -> PDF when the server is unreachable.
const TIMEOUT = 120000;

async function postForm(path, form) {
  const base = backendBase();
  if (!base) return null;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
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

function filenameFrom(res, fallback) {
  const match = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
  return match ? match[1] : fallback;
}

export async function pdfToImagesRemote(bytes, filename, { format, dpi, quality, pages }) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), filename || 'document.pdf');
  form.append('format', format);
  form.append('dpi', String(dpi));
  form.append('quality', String(quality));
  form.append('pages', JSON.stringify(pages || []));
  const res = await postForm('/studio/pdf/convert/pdf-to-images', form);
  if (!res) return null;
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).detail || ''; } catch (e) { /* not JSON */ }
    return { error: detail || 'Conversion failed.' };
  }
  const blob = await res.blob();
  return { blob, filename: filenameFrom(res, 'images.zip') };
}

export async function imagesToPdfRemote(images, { pageSize }) {
  const form = new FormData();
  for (const image of images) {
    form.append('images', image.file, image.name);
  }
  form.append('pageSize', pageSize);
  const res = await postForm('/studio/pdf/convert/images-to-pdf', form);
  if (!res) return null;
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).detail || ''; } catch (e) { /* not JSON */ }
    return { error: detail || 'Conversion failed.' };
  }
  const blob = await res.blob();
  return { blob, filename: filenameFrom(res, 'images-converted.pdf') };
}
