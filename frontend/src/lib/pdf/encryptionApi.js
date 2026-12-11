import { backendBase } from '../store.js';

const TIMEOUT = 120000;

function filenameFromDisposition(header, fallback) {
  if (!header) return fallback;
  const match = header.match(/filename="?([^";]+)"?/i);
  return match ? match[1] : fallback;
}

async function postPdf(path, formData, fallbackName) {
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

  if (!type.includes('application/pdf')) {
    return { unavailable: true };
  }

  const blob = await res.blob();
  return {
    blob,
    filename: filenameFromDisposition(res.headers.get('content-disposition'), fallbackName),
  };
}

export async function encryptPdfRemote(bytes, name, { userPassword, ownerPassword, permissions }) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), name || 'document.pdf');
  form.append('user_password', userPassword || '');
  form.append('owner_password', ownerPassword || '');
  form.append('permissions', JSON.stringify(permissions || {}));
  const base = (name || 'document').replace(/\.pdf$/i, '') || 'document';
  return postPdf('/studio/encryption/encrypt', form, `${base}-encrypted.pdf`);
}

export async function decryptPdfRemote(bytes, name, { password }) {
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: 'application/pdf' }), name || 'document.pdf');
  form.append('password', password || '');
  const base = (name || 'document').replace(/\.pdf$/i, '') || 'document';
  return postPdf('/studio/encryption/decrypt', form, `${base}-decrypted.pdf`);
}
