// Offline fallback for images -> PDF. pdf-lib only embeds PNG and JPEG, which
// is exactly what the picker accepts.
export async function imagesToPdfLocal(images, { pageSize = 'a4' } = {}) {
  const { PDFDocument } = await import('pdf-lib');
  const doc = await PDFDocument.create();

  for (const image of images) {
    const bytes = new Uint8Array(await image.file.arrayBuffer());
    const isPng = image.file.type === 'image/png' || /\.png$/i.test(image.file.name);
    const embedded = isPng ? await doc.embedPng(bytes) : await doc.embedJpg(bytes);

    if (pageSize === 'image') {
      const page = doc.addPage([embedded.width, embedded.height]);
      page.drawImage(embedded, { x: 0, y: 0, width: embedded.width, height: embedded.height });
      continue;
    }

    const landscape = embedded.width > embedded.height * 1.2;
    const pageW = landscape ? 842 : 595;
    const pageH = landscape ? 595 : 842;
    const margin = 24;
    const maxW = pageW - margin * 2;
    const maxH = pageH - margin * 2;
    const scale = Math.min(maxW / embedded.width, maxH / embedded.height);
    const width = embedded.width * scale;
    const height = embedded.height * scale;
    const page = doc.addPage([pageW, pageH]);
    page.drawImage(embedded, {
      x: (pageW - width) / 2,
      y: (pageH - height) / 2,
      width,
      height,
    });
  }

  return doc.save();
}
