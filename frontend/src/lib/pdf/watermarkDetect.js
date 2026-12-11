import { getPdfjs, loadPdfDocument } from './pdfjs.js';

// Words and patterns that almost always mean "this text is a watermark".
const WATERMARK_WORDS = [
  'draft', 'sample', 'specimen', 'confidential', 'watermark', 'do not copy',
  'trial', 'evaluation', 'unregistered', 'demo', 'copy', 'www.', 'http',
];

const clamp01 = (n) => Math.min(1, Math.max(0, n));

function scoreText(text, fontHeight, pageHeight, angle, pageCount) {
  let score = 10;
  const lower = text.toLowerCase();

  if (WATERMARK_WORDS.some((word) => lower.includes(word))) score += 50;
  if (text.length > 6) score += 5;
  if (text.length < 3) score -= 15;

  const relative = fontHeight / pageHeight;
  if (relative > 0.05) score += 30;
  else if (relative > 0.025) score += 18;
  else if (relative > 0.015) score += 8;

  const absAngle = Math.abs(angle) % 180;
  if (absAngle > 8 && absAngle < 82) score += 22;
  if (pageCount > 1) score += 20;
  if (text === text.toUpperCase() && /[A-Z]/.test(text)) score += 5;

  return Math.min(100, Math.max(0, score));
}

// Reads the text and annotation layers with pdf.js and scores watermark-like
// items. Image-only watermarks are left to the backend (PyMuPDF + image-layer
// cleanup), because the browser cannot inspect image pixels reliably.
export async function scanWatermarks(bytes) {
  const pdfjs = await getPdfjs();
  const pdf = await loadPdfDocument(bytes);
  const raw = [];
  const repeats = new Map();

  for (let pageIndex = 0; pageIndex < pdf.numPages; pageIndex += 1) {
    const page = await pdf.getPage(pageIndex + 1);
    const viewport = page.getViewport({ scale: 1 });

    const content = await page.getTextContent();
    content.items.forEach((item, itemIndex) => {
      const text = (item.str || '').trim();
      if (!text) return;

      const tx = pdfjs.Util.transform(viewport.transform, item.transform);
      const fontHeight = Math.hypot(tx[2], tx[3]);
      const width = Math.abs(item.width * viewport.scale);
      if (!fontHeight || !width) return;

      // Text may be rotated (diagonal watermarks). Build the four corners of
      // the text box, then take the axis-aligned bounds for the highlight.
      const hLen = Math.hypot(tx[0], tx[1]) || 1;
      const vLen = Math.hypot(tx[2], tx[3]) || 1;
      const ux = tx[0] / hLen;
      const uy = tx[1] / hLen;
      const vx = tx[2] / vLen;
      const vy = tx[3] / vLen;
      const ox = tx[4];
      const oy = tx[5];
      const p1x = ox + ux * width;
      const p1y = oy + uy * width;
      const p3x = ox + vx * fontHeight;
      const p3y = oy + vy * fontHeight;
      const p2x = p1x + vx * fontHeight;
      const p2y = p1y + vy * fontHeight;
      const xs = [ox, p1x, p2x, p3x];
      const ys = [oy, p1y, p2y, p3y];
      const left = Math.min(...xs);
      const top = Math.min(...ys);

      const angle = (Math.atan2(tx[1], tx[0]) * 180) / Math.PI;
      const bbox = {
        x: clamp01(left / viewport.width),
        y: clamp01(top / viewport.height),
        w: clamp01((Math.max(...xs) - left) / viewport.width),
        h: clamp01((Math.max(...ys) - top) / viewport.height),
      };

      raw.push({
        id: `text-${pageIndex}-${itemIndex}`,
        pageIndex,
        kind: 'text',
        text,
        bbox,
        fontHeight,
        angle,
        pageHeight: viewport.height,
      });

      const key = text.toLowerCase();
      if (!repeats.has(key)) repeats.set(key, new Set());
      repeats.get(key).add(pageIndex);
    });

    const annotations = await page.getAnnotations();
    annotations.forEach((a, i) => {
      const kind = String(a.subtype || '').toLowerCase();
      if (!['stamp', 'watermark', 'freetext'].includes(kind)) return;
      const [x1, y1, x2, y2] = a.rect || [];
      if ([x1, y1, x2, y2].some((n) => typeof n !== 'number')) return;

      const [vx1, vy1] = viewport.convertToViewportPoint(x1, y1);
      const [vx2, vy2] = viewport.convertToViewportPoint(x2, y2);
      raw.push({
        id: `annot-${pageIndex}-${i}`,
        pageIndex,
        kind: 'annotation',
        text: a.title || a.subtype || 'Watermark annotation',
        bbox: {
          x: clamp01(Math.min(vx1, vx2) / viewport.width),
          y: clamp01(Math.min(vy1, vy2) / viewport.height),
          w: clamp01(Math.abs(vx2 - vx1) / viewport.width),
          h: clamp01(Math.abs(vy2 - vy1) / viewport.height),
        },
        score: 100,
      });
    });
  }

  const candidates = raw
    .map((item) => {
      if (item.kind === 'annotation') return item;
      return {
        ...item,
        score: scoreText(
          item.text,
          item.fontHeight,
          item.pageHeight,
          item.angle,
          repeats.get(item.text.toLowerCase())?.size || 1,
        ),
      };
    })
    .filter((item) => item.score >= 55)
    .sort((a, b) => b.score - a.score || a.pageIndex - b.pageIndex)
    .slice(0, 100);

  return { candidates, pageCount: pdf.numPages };
}
