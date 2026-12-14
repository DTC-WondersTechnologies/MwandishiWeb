import { backendBase } from './store.js';

const TIMEOUT = 120000;

async function postFile(path, form) {
  const base = backendBase();
  if (!base) return { unavailable: true };

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
  let res;
  try {
    res = await fetch(`${base}${path}`, { method: 'POST', body: form, signal: controller.signal });
  } catch {
    return { unavailable: true };
  } finally {
    clearTimeout(timer);
  }

  const type = (res.headers.get('content-type') || '').toLowerCase();
  if (!res.ok) {
    let message = '';
    if (type.includes('application/json')) {
      const data = await res.json().catch(() => null);
      message = data?.error || data?.detail || '';
    } else {
      message = await res.text().catch(() => '');
    }
    return { error: message || `Request failed (${res.status}).` };
  }

  if (type.includes('application/json')) {
    const data = await res.json().catch(() => null);
    if (!data?.ok) return { error: data?.error || 'The server returned an unexpected response.' };
    return data;
  }

  const disposition = res.headers.get('content-disposition') || '';
  const match = disposition.match(/filename="?([^";]+)"?/i);
  return { blob: await res.blob(), filename: match ? match[1] : 'file-metadata' };
}

export async function readMetadata(bytes, name, mime, lastModified) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: mime || 'application/octet-stream' }), name || 'file');
  if (lastModified) form.append('last_modified', String(lastModified));
  return postFile('/studio/metadata/read', form);
}

export async function writeMetadata(bytes, name, { updates, strip, mime } = {}) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: mime || 'application/octet-stream' }), name || 'file');
  form.append('updates', JSON.stringify(updates || {}));
  form.append('strip', strip ? 'true' : 'false');
  return postFile('/studio/metadata/write', form);
}
