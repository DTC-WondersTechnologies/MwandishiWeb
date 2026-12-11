// pdf.js is heavy, so it is loaded only when a studio PDF tool is opened.
let pdfjsPromise;

export async function getPdfjs() {
  if (!pdfjsPromise) {
    pdfjsPromise = (async () => {
      const lib = await import('pdfjs-dist');
      const worker = await import('pdfjs-dist/build/pdf.worker.min.mjs?url');
      lib.GlobalWorkerOptions.workerSrc = worker.default;
      return lib;
    })();
  }
  return pdfjsPromise;
}

// pdf.js transfers the buffer to its worker, which would make it unusable for
// pdf-lib afterwards — always hand it a copy.
export async function loadPdfDocument(bytes) {
  const pdfjs = await getPdfjs();
  const task = pdfjs.getDocument({ data: bytes.slice(0) });
  return task.promise;
}

export async function getPdfPageSizes(pdf) {
  const sizes = [];
  for (let i = 1; i <= pdf.numPages; i += 1) {
    const page = await pdf.getPage(i);
    const viewport = page.getViewport({ scale: 1 });
    sizes.push({ width: viewport.width, height: viewport.height });
  }
  return sizes;
}
