// Offline fallback: rewrite the PDF structure with object streams. It cannot
// re-encode images, so savings are modest, but the output is always a valid PDF.
export async function compressPdfLocal(bytes) {
  const { PDFDocument } = await import('pdf-lib');
  const doc = await PDFDocument.load(bytes, { updateMetadata: false });
  return doc.save({ useObjectStreams: true, addDefaultPage: false });
}
