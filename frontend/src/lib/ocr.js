let workerPromise = null;
let workerLang = '';
let progressHandler = null;

export async function preprocessForOcr(source) {
  let objectUrl = '';
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error('image load failed'));
      if (source instanceof Blob) {
        objectUrl = URL.createObjectURL(source);
        el.src = objectUrl;
      } else {
        el.src = source;
      }
    });

    const maxDim = 2600;
    const scale = Math.min(2.8, Math.max(1.5, maxDim / Math.max(img.width, img.height)));
    const w = Math.max(1, Math.round(img.width * scale));
    const h = Math.max(1, Math.round(img.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, w, h);
    // Gentle enhancement: keep gray tones (no hard threshold) so decorative
    // graphics don't turn into high-contrast glyph-like noise for Tesseract.
    ctx.filter = 'grayscale(1) contrast(1.45) brightness(1.06)';
    ctx.drawImage(img, 0, 0, w, h);
    ctx.filter = 'none';

    // Normalize levels softly (stretch histogram) instead of binarizing.
    const imageData = ctx.getImageData(0, 0, w, h);
    const d = imageData.data;
    let min = 255;
    let max = 0;
    for (let i = 0; i < d.length; i += 4) {
      const v = d[i];
      if (v < min) min = v;
      if (v > max) max = v;
    }
    const range = Math.max(1, max - min);
    for (let i = 0; i < d.length; i += 4) {
      const v = Math.round(((d[i] - min) / range) * 255);
      // soft gamma to lift midtones/text
      const g = Math.round(255 * Math.pow(v / 255, 0.9));
      d[i] = d[i + 1] = d[i + 2] = g;
    }
    ctx.putImageData(imageData, 0, 0);

    // light sharpen (mild) to help edges without amplifying background noise too much
    const src = ctx.getImageData(0, 0, w, h);
    const dst = ctx.createImageData(w, h);
    dst.data.set(src.data);
    const s = src.data;
    const o = dst.data;
    const k = [0, -0.5, 0, -0.5, 3, -0.5, 0, -0.5, 0];
    for (let y = 1; y < h - 1; y++) {
      for (let x = 1; x < w - 1; x++) {
        for (let c = 0; c < 3; c++) {
          let val = 0;
          let ki = 0;
          for (let ky = -1; ky <= 1; ky++) {
            for (let kx = -1; kx <= 1; kx++) {
              val += s[((y + ky) * w + (x + kx)) * 4 + c] * k[ki++];
            }
          }
          o[(y * w + x) * 4 + c] = Math.max(0, Math.min(255, val));
        }
        o[(y * w + x) * 4 + 3] = 255;
      }
    }
    ctx.putImageData(dst, 0, 0);

    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    return blob || source;
  } finally {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
  }
}

async function createOcrWorker(lang, onProgress) {
  const mod = await import('tesseract.js');
  const createWorker = mod.createWorker || mod.default?.createWorker;
  const worker = await createWorker(lang, 1, {
    logger: (m) => {
      if (progressHandler && typeof m.progress === 'number') progressHandler(m);
      else if (onProgress && typeof m.progress === 'number') onProgress(m);
    },
  });
  await worker.setParameters({
    preserve_interword_spaces: '1',
    user_defined_dpi: '300',
  });
  return { worker, mod };
}

async function getWorker(onProgress, lang = 'eng+swa') {
  progressHandler = onProgress || null;
  if (workerPromise && workerLang !== lang) {
    try {
      const { worker } = await workerPromise;
      await worker.terminate();
    } catch { /* ignore */ }
    workerPromise = null;
    workerLang = '';
  }
  if (!workerPromise) {
    workerPromise = (async () => {
      try {
        const w = await createOcrWorker(lang, onProgress);
        workerLang = lang;
        return w;
      } catch (err) {
        // Fallback: if combined language fails (e.g. swa not available), try English only.
        if (lang !== 'eng') {
          const w = await createOcrWorker('eng', onProgress);
          workerLang = 'eng';
          return w;
        }
        throw err;
      }
    })().catch((err) => {
      workerPromise = null;
      workerLang = '';
      throw err;
    });
  }
  return workerPromise;
}

function cleanOcrText(raw) {
  const lines = String(raw || '').replace(/\r/g, '').split('\n');
  const out = [];
  for (let line of lines) {
    line = line.replace(/[ \t]+/g, ' ').trim();
    if (!line) {
      if (out.length && out[out.length - 1] !== '') out.push('');
      continue;
    }

    // Remove obvious OCR noise symbols while preserving normal punctuation.
    let cleaned = line
      .replace(/[|\\_~^`"“”'’·•©®™=<>[\]{}§¤¥€£«»¦]+/g, ' ')
      .replace(/[^\S\r\n]+/g, ' ')
      .trim();

    // Drop tokens that are pure symbols.
    cleaned = cleaned
      .split(' ')
      .filter((tok) => /[A-Za-z0-9\u00C0-\u024F@+%]/.test(tok))
      .join(' ')
      .replace(/\s{2,}/g, ' ')
      .trim();

    if (!cleaned) continue;

    const lettersDigits = (cleaned.match(/[A-Za-z0-9\u00C0-\u024F]/g) || []).length;
    const total = cleaned.length;
    const symbols = total - lettersDigits - (cleaned.match(/\s/g) || []).length;
    const symbolRatio = total ? symbols / total : 1;
    const words = cleaned.match(/[A-Za-z0-9\u00C0-\u024F]{2,}/g) || [];
    const hasUseful = /(\+?\d[\d\s().-]{6,}\d)|(\b\d{1,2}[\/.-]\d{1,2}[\/.-]\d{2,4}\b)|(@)|(\bhttps?:\/\/)/i.test(cleaned);

    // Keep lines with real content; drop mostly-garbage lines.
    if (!hasUseful) {
      if (lettersDigits < 3) continue;
      if (words.length === 0 && lettersDigits < 6) continue;
      if (symbolRatio > 0.4 && words.length < 2) continue;
      if (symbolRatio > 0.25 && words.length < 2 && lettersDigits < 8) continue;
    }

    out.push(cleaned);
  }

  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

export async function recognizeImage(source, onProgress, { lang = 'eng+swa', preprocess = true } = {}) {
  const { worker } = await getWorker(onProgress, lang);

  const run = async (input) => {
    const result = await worker.recognize(input);
    const raw = (result?.data?.text || '').trim();
    const cleaned = cleanOcrText(raw);
    const conf = typeof result?.data?.confidence === 'number' ? result.data.confidence : 0;
    return { raw, cleaned, conf };
  };

  let pre = null;
  if (preprocess) {
    try {
      pre = await preprocessForOcr(source);
    } catch {
      pre = null;
    }
  }

  const primary = await run(pre || source);
  let chosen = primary;

  // If preprocessing produced weak/empty output, retry with the original image.
  if (pre && (primary.cleaned.length < 12 || primary.conf < 45)) {
    try {
      const fallback = await run(source);
      if (fallback.cleaned.length > primary.cleaned.length + 10 || fallback.conf > primary.conf + 5) {
        chosen = fallback;
      }
    } catch {
      // keep primary
    }
  }

  const { raw, cleaned } = chosen;
  if (cleaned.length < Math.min(20, raw.length * 0.25) && raw.length > cleaned.length) {
    return raw.replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  }
  return cleaned;
}

export async function terminateOcr() {
  if (!workerPromise) return;
  try {
    const { worker } = await workerPromise;
    await worker.terminate();
  } catch {
    // ignore
  } finally {
    workerPromise = null;
    workerLang = '';
    progressHandler = null;
  }
}
