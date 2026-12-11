let workerPromise = null;

async function getWorker(onProgress) {
  if (!workerPromise) {
    workerPromise = (async () => {
      const mod = await import('tesseract.js');
      const createWorker = mod.createWorker || mod.default?.createWorker;
      const worker = await createWorker('eng', 1, {
        logger: (m) => {
          if (onProgress && typeof m.progress === 'number') onProgress(m);
        },
      });
      return { worker, mod };
    })().catch((err) => {
      workerPromise = null;
      throw err;
    });
  }
  return workerPromise;
}

export async function recognizeImage(source, onProgress) {
  const { worker } = await getWorker(onProgress);
  const result = await worker.recognize(source);
  const text = (result?.data?.text || '').trim();
  return text;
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
  }
}
