import type { PDFDocumentProxy } from 'pdfjs-dist';

let workerConfigured = false;

async function loadPdfJs() {
  const pdfjs = await import('pdfjs-dist');
  if (!workerConfigured) {
    pdfjs.GlobalWorkerOptions.workerSrc = new URL(
      'pdfjs-dist/build/pdf.worker.min.mjs',
      import.meta.url,
    ).toString();
    workerConfigured = true;
  }
  return pdfjs;
}

export async function openPdfDocument(bytes: Uint8Array): Promise<PDFDocumentProxy> {
  const pdfjs = await loadPdfJs();
  const cloned = bytes.slice();
  return pdfjs.getDocument({ data: cloned }).promise;
}

export async function renderPdfPageToCanvas(
  pdfDoc: PDFDocumentProxy,
  pageNum: number,
  canvas: HTMLCanvasElement,
  zoom: number,
): Promise<void> {
  const safePage = Math.max(1, Math.min(pageNum, pdfDoc.numPages));
  const page = await pdfDoc.getPage(safePage);
  const dpr = Math.max(1, Math.min(window.devicePixelRatio || 1, 2.5));
  const viewport = page.getViewport({ scale: zoom });

  canvas.width = Math.floor(viewport.width * dpr);
  canvas.height = Math.floor(viewport.height * dpr);
  canvas.style.width = `${Math.floor(viewport.width)}px`;
  canvas.style.height = `${Math.floor(viewport.height)}px`;

  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  await page.render({ canvas, canvasContext: ctx, viewport }).promise;
}

export async function extractPdfToMarkdown(bytes: Uint8Array, filename: string): Promise<string> {
  const pdfDoc = await openPdfDocument(bytes);
  const baseTitle = filename.replace(/\.pdf$/i, '');
  const sections: string[] = [`# ${baseTitle}`, ''];

  try {
    for (let i = 1; i <= pdfDoc.numPages; i += 1) {
      const page = await pdfDoc.getPage(i);
      const content = await page.getTextContent();
      const lines: string[] = [];
      let currentLine = '';
      let lastY: number | null = null;

      for (const item of content.items) {
        if (!('str' in item)) continue;
        const text = item.str;
        const y = Array.isArray(item.transform) ? Math.round(item.transform[5]) : null;
        if (lastY !== null && y !== null && Math.abs(y - lastY) > 6) {
          if (currentLine.trim()) lines.push(currentLine.trim());
          currentLine = text;
        } else {
          if (currentLine && text && !currentLine.endsWith(' ') && !text.startsWith(' ')) {
            currentLine += ' ';
          }
          currentLine += text;
        }
        if (item.hasEOL) {
          if (currentLine.trim()) lines.push(currentLine.trim());
          currentLine = '';
          lastY = null;
        } else {
          lastY = y;
        }
      }
      if (currentLine.trim()) lines.push(currentLine.trim());

      sections.push(`## 페이지 ${i}`);
      sections.push('');
      sections.push(lines.length > 0 ? lines.join('\n') : '*(추출된 텍스트 없음)*');
      sections.push('');
    }
  } finally {
    await pdfDoc.destroy();
  }

  return sections.join('\n').trim() + '\n';
}
