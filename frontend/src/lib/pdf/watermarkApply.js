// Writes the PNG placements into the original PDF. Coordinates are stored as
// fractions of the page (0–1, top-left origin) so zoom never changes the result.
export async function applyImagePlacements(originalBytes, placements, images) {
  const { PDFDocument } = await import('pdf-lib');
  const doc = await PDFDocument.load(originalBytes);
  const embedded = new Map();

  for (const placement of placements) {
    const image = images.find((item) => item.id === placement.imageId);
    if (!image) continue;

    const page = doc.getPage(placement.pageIndex);
    const { width, height } = page.getSize();

    let png = embedded.get(image.id);
    if (!png) {
      png = await doc.embedPng(image.bytes);
      embedded.set(image.id, png);
    }

    const w = placement.wPct * width;
    const h = placement.hPct * height;
    const x = placement.xPct * width;
    const y = height - placement.yPct * height - h;

    page.drawImage(png, {
      x,
      y,
      width: w,
      height: h,
      opacity: placement.opacity ?? 0.4,
    });
  }

  return doc.save();
}
