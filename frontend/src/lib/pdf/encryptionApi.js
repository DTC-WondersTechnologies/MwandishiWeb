import { backendBase } from '../store.js';

const TIMEOUT = 180000;

function filenameFromDisposition(header, fallback) {
  if (!header) return fallback;
  const match = header.match(/filename="?([^";]+)"?/i);
  return match ? match[1] : fallback;
}

async function postFile(path, formData, fallbackName) {
  const base = backendBase();
  if (!base) return { unavailable: true };

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
  let res;
  try {
    res = await fetch(`${base}${path}`, {
      method: 'POST',
      body: formData,
      signal: controller.signal,
    });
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
    return { error: data?.error || 'The server returned an unexpected response.' };
  }

  const blob = await res.blob();
  return {
    blob,
    mime: blob.type || type || 'application/octet-stream',
    filename: filenameFromDisposition(res.headers.get('content-disposition'), fallbackName),
  };
}

export async function encryptFileRemote(
  bytes,
  name,
  { mode = 'auto', userPassword, ownerPassword, permissions, mime } = {},
) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: mime || 'application/octet-stream' }), name || 'file');
  form.append('mode', mode || 'auto');
  form.append('user_password', userPassword || '');
  form.append('owner_password', ownerPassword || '');
  form.append('permissions', JSON.stringify(permissions || {}));

  const isPdf = mode === 'pdf-aes256';
  const stem = (name || 'file').replace(/\.[^.]+$/, '') || 'file';
  return postFile(
    '/studio/encryption/encrypt',
    form,
    `${stem}-encrypted.${isPdf ? 'pdf' : 'mwenc'}`,
  );
}

export async function decryptFileRemote(bytes, name, { password, mime } = {}) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: mime || 'application/octet-stream' }), name || 'file');
  form.append('password', password || '');
  const stem = (name || 'file').replace(/\.[^.]+$/, '') || 'file';
  return postFile('/studio/encryption/decrypt', form, `${stem}-decrypted`);
}

export async function inspectFileEncryption(bytes, name, mime) {
  const base = backendBase();
  if (!base) return { unavailable: true };

  const form = new FormData();
  form.append('file', new Blob([bytes], { type: mime || 'application/octet-stream' }), name || 'file');

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  let res;
  try {
    res = await fetch(`${base}/studio/encryption/info`, {
      method: 'POST',
      body: form,
      signal: controller.signal,
    });
  } catch {
    return { unavailable: true };
  } finally {
    clearTimeout(timer);
  }

  if (!res.ok) {
    const data = await res.json().catch(() => null);
    return { error: data?.error || data?.detail || `Request failed (${res.status}).` };
  }
  return res.json().catch(() => ({ unavailable: true }));
}
