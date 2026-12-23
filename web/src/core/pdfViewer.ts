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

export interface PdfDetectedTextStyle {
  text: string;
  fontSize: number;
  fontFamily: 'sans' | 'serif' | 'mono';
  bold: boolean;
  detectedFontName: string;
}

export interface PdfSearchMatch {
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
  snippet: string;
}

export interface PdfExistingNote {
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
  author: string;
  contents: string;
}

function multiplyTransform(m1: number[], m2: number[]): number[] {
  return [
    m1[0] * m2[0] + m1[2] * m2[1],
    m1[1] * m2[0] + m1[3] * m2[1],
    m1[0] * m2[2] + m1[2] * m2[3],
    m1[1] * m2[2] + m1[3] * m2[3],
    m1[0] * m2[4] + m1[2] * m2[5] + m1[4],
    m1[1] * m2[4] + m1[3] * m2[5] + m1[5],
  ];
}

function classifyFontFamily(fontHint: string): 'sans' | 'serif' | 'mono' {
  if (/mono|courier|consolas|d2coding|code|menlo|jetbrains/i.test(fontHint)) return 'mono';
  if (/times|serif|batang|myungjo|myeongjo|바탕|명조|궁서|georgia/i.test(fontHint)) return 'serif';
  return 'sans';
}

export async function inspectPdfTextAtRegion(
  pdfDoc: PDFDocumentProxy,
  pageNum: number,
  rect: { x: number; y: number; width: number; height: number },
): Promise<PdfDetectedTextStyle | null> {
  const safePage = Math.max(1, Math.min(pageNum, pdfDoc.numPages));
  const page = await pdfDoc.getPage(safePage);
  const vp = page.getViewport({ scale: 1 });
  const tc = await page.getTextContent();
  const styles = (tc.styles ?? {}) as Record<string, { fontFamily?: string }>;

  interface SpanInfo {
    str: string;
    x: number;
    y: number;
    w: number;
    h: number;
    fontSize: number;
    fontName: string;
    fontHint: string;
  }

  const spans: SpanInfo[] = [];
  for (const raw of tc.items) {
    if (!('str' in raw) || !Array.isArray(raw.transform)) continue;
    if (!raw.str || !raw.str.trim()) continue;
    const m = multiplyTransform(vp.transform as number[], raw.transform as number[]);
    const fontSize = Math.round(Math.max(8, Math.min(60, Math.hypot(m[0], m[1]) || raw.height || 12)));
    const h = Math.max(fontSize, raw.height || fontSize);
    const w = Math.max(6, raw.width || fontSize * 0.6 * raw.str.length);
    const x = m[4];
    const y = m[5] - h;
    const fontHint = `${raw.fontName ?? ''} ${styles[raw.fontName]?.fontFamily ?? ''}`;
    spans.push({ str: raw.str, x, y, w, h, fontSize, fontName: raw.fontName ?? '', fontHint });
  }

  if (spans.length === 0) return null;

  const rx1 = rect.x;
  const ry1 = rect.y;
  const rx2 = rect.x + rect.width;
  const ry2 = rect.y + rect.height;

  let matched = spans.filter(
    (s) => s.x + s.w >= rx1 && s.x <= rx2 && s.y + s.h >= ry1 && s.y <= ry2,
  );

  if (matched.length === 0) {
    const cx = (rx1 + rx2) / 2;
    const cy = (ry1 + ry2) / 2;
    let best: SpanInfo | null = null;
    let bestDist = 28;
    for (const s of spans) {
      const dx = Math.max(s.x - cx, 0, cx - (s.x + s.w));
      const dy = Math.max(s.y - cy, 0, cy - (s.y + s.h));
      const d = Math.hypot(dx, dy);
      if (d <= bestDist) {
        bestDist = d;
        best = s;
      }
    }
    if (best) matched = [best];
  }

  if (matched.length === 0) return null;

  matched.sort((a, b) => (Math.abs(a.y - b.y) > 6 ? a.y - b.y : a.x - b.x));
  const lines: string[] = [];
  let curLine = '';
  let lastY: number | null = null;
  for (const s of matched) {
    if (lastY !== null && Math.abs(s.y - lastY) > Math.max(6, s.fontSize * 0.55)) {
      if (curLine.trim()) lines.push(curLine.trim());
      curLine = s.str;
    } else {
      if (curLine && !curLine.endsWith(' ') && !s.str.startsWith(' ')) curLine += ' ';
      curLine += s.str;
    }
    lastY = s.y;
  }
  if (curLine.trim()) lines.push(curLine.trim());

  const first = matched[0];
  return {
    text: lines.join('\n'),
    fontSize: first.fontSize,
    fontFamily: classifyFontFamily(first.fontHint),
    bold: /bold|black|heavy|semibold|demibold|700/i.test(first.fontHint),
    detectedFontName: first.fontName || styles[first.fontName]?.fontFamily || '기본 글꼴',
  };
}

export async function searchPdfText(
  pdfDoc: PDFDocumentProxy,
  query: string,
): Promise<PdfSearchMatch[]> {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const matches: PdfSearchMatch[] = [];

  for (let p = 1; p <= pdfDoc.numPages; p += 1) {
    const page = await pdfDoc.getPage(p);
    const vp = page.getViewport({ scale: 1 });
    const tc = await page.getTextContent();
    for (const raw of tc.items) {
      if (!('str' in raw) || !Array.isArray(raw.transform)) continue;
      const text = raw.str;
      if (!text) continue;
      const low = text.toLowerCase();
      let idx = 0;
      while ((idx = low.indexOf(needle, idx)) !== -1) {
        const m = multiplyTransform(vp.transform as number[], raw.transform as number[]);
        const h = Math.max(10, Math.hypot(m[0], m[1]) || raw.height || 12);
        const totalW = Math.max(8, raw.width || h * 0.55 * text.length);
        const ratioStart = idx / Math.max(1, text.length);
        const ratioLen = needle.length / Math.max(1, text.length);
        matches.push({
          page: p,
          x: m[4] + totalW * ratioStart,
          y: m[5] - h,
          width: Math.max(12, totalW * ratioLen),
          height: h + 2,
          snippet: text.trim().slice(0, 60),
        });
        idx += needle.length;
      }
    }
  }
  return matches;
}

export async function readExistingPdfNotes(
  pdfDoc: PDFDocumentProxy,
  pageNum: number,
): Promise<PdfExistingNote[]> {
  const safePage = Math.max(1, Math.min(pageNum, pdfDoc.numPages));
  const page = await pdfDoc.getPage(safePage);
  const vp = page.getViewport({ scale: 1 });
  const annots = await page.getAnnotations();
  const notes: PdfExistingNote[] = [];

  for (const ann of annots) {
    const rec = ann as {
      subtype?: string;
      rect?: number[];
      contents?: string;
      contentsObj?: { str?: string };
      titleObj?: { str?: string };
      title?: string;
    };
    if (rec.subtype !== 'Text') continue;
    const contents = (rec.contentsObj?.str ?? rec.contents ?? '').trim();
    if (!contents || !Array.isArray(rec.rect) || rec.rect.length < 4) continue;
    const vr = vp.convertToViewportRectangle(rec.rect);
    const x = Math.min(vr[0], vr[2]);
    const y = Math.min(vr[1], vr[3]);
    const w = Math.max(20, Math.abs(vr[2] - vr[0]));
    const h = Math.max(20, Math.abs(vr[3] - vr[1]));
    notes.push({
      page: safePage,
      x,
      y,
      width: w,
      height: h,
      author: (rec.titleObj?.str ?? rec.title ?? 'PDF 메모').trim(),
      contents,
    });
  }
  return notes;
}
