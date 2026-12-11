// Frontend preview only: paints over the detected regions. True removal lives
// on the backend (PyMuPDF, with image-layer cleanup for picture watermarks).
export async function coverCandidates(originalBytes, candidates) {
  const { PDFDocument, rgb } = await import('pdf-lib');
  const doc = await PDFDocument.load(originalBytes);
  const pages = doc.getPages();

  for (const candidate of candidates) {
    const page = pages[candidate.pageIndex];
    if (!page) continue;

    const { width, height } = page.getSize();
    const padX = candidate.bbox.w * width * 0.02;
    const padY = candidate.bbox.h * height * 0.06;
    const x = Math.max(0, candidate.bbox.x * width - padX);
    const y = Math.max(0, height - candidate.bbox.y * height - candidate.bbox.h * height - padY);
    const w = Math.min(width - x, candidate.bbox.w * width + padX * 2);
    const h = Math.min(height - y, candidate.bbox.h * height + padY * 2);

    if (w <= 0 || h <= 0) continue;
    page.drawRectangle({ x, y, width: w, height: h, color: rgb(1, 1, 1), opacity: 1 });
  }

  return doc.save();
}
