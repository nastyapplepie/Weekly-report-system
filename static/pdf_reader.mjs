const reader = document.getElementById('pdf-reader');
const canvas = document.getElementById('pdf-page');
const status = document.getElementById('pdf-status');
const previous = document.getElementById('pdf-previous');
const next = document.getElementById('pdf-next');

async function openReport() {
  const assets = new URL(reader.dataset.pdfjsRoot, document.baseURI);
  const module = await import(new URL('pdf.min.mjs', assets));
  module.GlobalWorkerOptions.workerSrc = new URL('pdf.worker.min.mjs', assets).href;
  const documentTask = module.getDocument({
    url: new URL(reader.dataset.pdfUrl, document.baseURI).href,
    cMapUrl: new URL('cmaps/', assets).href,
    iccUrl: new URL('iccs/', assets).href,
    standardFontDataUrl: new URL('standard_fonts/', assets).href,
    wasmUrl: new URL('wasm/', assets).href,
    disableRange: true,
    enableXfa: false,
  });
  const pdf = await documentTask.promise;
  let current = 1;

  async function display(pageNumber) {
    previous.disabled = true;
    next.disabled = true;
    try {
      const page = await pdf.getPage(pageNumber);
      const original = page.getViewport({scale: 1});
      const width = Math.max(1, reader.clientWidth - 48);
      const pixels = Math.min(window.devicePixelRatio || 1, 2);
      const scale = Math.min(width * pixels / original.width, 1800 / original.width, 3000 / original.height);
      if (!Number.isFinite(scale) || scale <= 0) throw new Error('Invalid PDF page dimensions');
      const viewport = page.getViewport({scale});
      canvas.width = Math.max(1, Math.ceil(viewport.width));
      canvas.height = Math.max(1, Math.ceil(viewport.height));
      canvas.style.width = `${Math.ceil(viewport.width / pixels)}px`;
      await page.render({canvas, viewport}).promise;
      page.cleanup();
      current = pageNumber;
      canvas.hidden = false;
      status.textContent = `第 ${current} / ${pdf.numPages} 页`;
    } catch {
      canvas.hidden = true;
      status.textContent = '这一页无法预览，可切换页面或下载原文件。';
      current = pageNumber;
    }
    previous.disabled = current === 1;
    next.disabled = current === pdf.numPages;
  }

  previous.addEventListener('click', () => display(current - 1));
  next.addEventListener('click', () => display(current + 1));
  await display(current);
}

openReport().catch(() => {
  status.textContent = 'PDF 无法在线预览，请下载原文件。';
});
