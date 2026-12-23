/**
 * Offline PDF annotation model, page operations, and annotation baking via lazy-loaded pdf-lib.
 * Coordinates are stored in page top-left unzoomed PDF points (1 unit = 1 pt at zoom 1.0).
 */

export type PdfTool =
  | 'select'
  | 'freetext'
  | 'replace'
  | 'highlight'
  | 'underline'
  | 'strikeout'
  | 'note'
  | 'ink'
  | 'stamp'
  | 'eraser';

export type PdfFontFamily = 'sans' | 'serif' | 'mono';

export interface PdfFreeTextAnnotation {
  id: string;
  type: 'freetext';
  page: number; // 1-based
  x: number;
  y: number;
  width: number;
  height: number;
  text: string;
  fontSize: number;
  fontFamily: PdfFontFamily;
  bold: boolean;
  color: string;
  redactBg?: boolean;
  bgColor?: string;
}

export interface PdfMarkAnnotation {
  id: string;
  type: 'highlight' | 'underline' | 'strikeout';
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
  color: string;
}

export interface PdfNoteAnnotation {
  id: string;
  type: 'note';
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
  text: string;
  color: string;
}

export interface PdfInkPoint {
  x: number;
  y: number;
}

export interface PdfInkAnnotation {
  id: string;
  type: 'ink';
  page: number;
  points: PdfInkPoint[];
  color: string;
  strokeWidth: number;
}

export interface PdfStampAnnotation {
  id: string;
  type: 'stamp';
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
  imageDataUrl: string;
}

export type PdfAnnotation =
  | PdfFreeTextAnnotation
  | PdfMarkAnnotation
  | PdfNoteAnnotation
  | PdfInkAnnotation
  | PdfStampAnnotation;

export interface PdfStyleMemory {
  color: string;
  fontSize: number;
  fontFamily: PdfFontFamily;
  bold: boolean;
  penWidth: number;
}

export type PdfPageOp =
  | { type: 'rotate'; page: number; deltaDeg: 90 | -90 }
  | { type: 'delete'; page: number }
  | { type: 'move'; page: number; direction: -1 | 1 };

const STYLE_STORAGE_KEY = 'maru.pdfStyles.v1';

export const DEFAULT_PDF_STYLE: PdfStyleMemory = {
  color: '#111827',
  fontSize: 14,
  fontFamily: 'sans',
  bold: false,
  penWidth: 3,
};

export const PDF_COLOR_SWATCHES = [
  { hex: '#FACC15', label: '노랑' },
  { hex: '#2563EB', label: '파랑' },
  { hex: '#DC2626', label: '빨강' },
  { hex: '#111827', label: '검정' },
  { hex: '#16A34A', label: '초록' },
];

export function loadPdfStyleMemory(docKey: string): PdfStyleMemory {
  try {
    const raw = localStorage.getItem(STYLE_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_PDF_STYLE };
    const map = JSON.parse(raw) as Record<string, Partial<PdfStyleMemory>>;
    return { ...DEFAULT_PDF_STYLE, ...(map[docKey] ?? {}) };
  } catch {
    return { ...DEFAULT_PDF_STYLE };
  }
}

export function savePdfStyleMemory(docKey: string, style: PdfStyleMemory): void {
  try {
    const raw = localStorage.getItem(STYLE_STORAGE_KEY);
    const map = raw ? (JSON.parse(raw) as Record<string, Partial<PdfStyleMemory>>) : {};
    map[docKey] = { ...style };
    localStorage.setItem(STYLE_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // Ignore storage quota errors
  }
}

export function parseHexColor(hex: string): { r: number; g: number; b: number } {
  const clean = hex.replace('#', '').trim();
  const full = clean.length === 3
    ? clean.split('').map((c) => c + c).join('')
    : clean.padEnd(6, '0').slice(0, 6);
  const n = Number.parseInt(full, 16);
  if (Number.isNaN(n)) return { r: 0.07, g: 0.09, b: 0.15 };
  return {
    r: ((n >> 16) & 255) / 255,
    g: ((n >> 8) & 255) / 255,
    b: (n & 255) / 255,
  };
}

export function isPureAscii(text: string): boolean {
  return /^[\x09\x0a\x0d\x20-\x7e]*$/.test(text);
}

export function getInkBounds(ann: PdfInkAnnotation): { x: number; y: number; width: number; height: number } {
  if (ann.points.length === 0) return { x: 0, y: 0, width: 0, height: 0 };
  let minX = ann.points[0].x;
  let maxX = ann.points[0].x;
  let minY = ann.points[0].y;
  let maxY = ann.points[0].y;
  for (const pt of ann.points) {
    if (pt.x < minX) minX = pt.x;
    if (pt.x > maxX) maxX = pt.x;
    if (pt.y < minY) minY = pt.y;
    if (pt.y > maxY) maxY = pt.y;
  }
  const pad = Math.max(4, ann.strokeWidth);
  return {
    x: minX - pad,
    y: minY - pad,
    width: Math.max(12, maxX - minX + pad * 2),
    height: Math.max(12, maxY - minY + pad * 2),
  };
}

export function getAnnotationBounds(ann: PdfAnnotation): { x: number; y: number; width: number; height: number } {
  if (ann.type === 'ink') return getInkBounds(ann);
  return { x: ann.x, y: ann.y, width: ann.width, height: ann.height };
}

export async function applyPdfPageOp(bytes: Uint8Array, op: PdfPageOp): Promise<Uint8Array> {
  const { PDFDocument, degrees } = await import('pdf-lib');
  const doc = await PDFDocument.load(bytes);
  const count = doc.getPageCount();
  const idx = op.page - 1;
  if (idx < 0 || idx >= count) {
    throw new Error('유효하지 않은 페이지 번호입니다.');
  }

  if (op.type === 'rotate') {
    const page = doc.getPage(idx);
    const current = page.getRotation().angle;
    const nextAngle = ((current + op.deltaDeg) % 360 + 360) % 360;
    page.setRotation(degrees(nextAngle));
    return doc.save();
  }

  if (op.type === 'delete') {
    if (count <= 1) {
      throw new Error('마지막 남은 1페이지는 삭제할 수 없습니다.');
    }
    doc.removePage(idx);
    return doc.save();
  }

  // move
  const targetIdx = idx + op.direction;
  if (targetIdx < 0 || targetIdx >= count) {
    return doc.save();
  }
  const order = Array.from({ length: count }, (_, i) => i);
  const tmp = order[idx];
  order[idx] = order[targetIdx];
  order[targetIdx] = tmp;

  const reordered = await PDFDocument.create();
  const copied = await reordered.copyPages(doc, order);
  copied.forEach((p) => reordered.addPage(p));
  return reordered.save();
}

function cssFontFamily(family: PdfFontFamily): string {
  if (family === 'serif') return '"Noto Serif KR", "Batang", Georgia, serif';
  if (family === 'mono') return '"D2Coding", "Consolas", monospace';
  return '"Pretendard", "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif';
}

function renderUnicodeTextToPngBytes(ann: PdfFreeTextAnnotation): Uint8Array | null {
  if (typeof document === 'undefined') return null;
  const scale = 3;
  const widthPx = Math.max(24, Math.ceil(ann.width * scale));
  const heightPx = Math.max(24, Math.ceil(ann.height * scale));
  const canvas = document.createElement('canvas');
  canvas.width = widthPx;
  canvas.height = heightPx;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  ctx.clearRect(0, 0, widthPx, heightPx);
  const fontWeight = ann.bold ? '700' : '400';
  const fontSizePx = ann.fontSize * scale;
  const lineHeight = fontSizePx * 1.3;
  ctx.font = `${fontWeight} ${fontSizePx}px ${cssFontFamily(ann.fontFamily)}`;
  ctx.fillStyle = ann.color;
  ctx.textBaseline = 'top';

  const pad = 2 * scale;
  const maxWidth = Math.max(10, widthPx - pad * 2);
  const rawLines = ann.text.replace(/\r\n/g, '\n').split('\n');
  let y = pad;

  for (const rawLine of rawLines) {
    let line = '';
    for (const ch of rawLine) {
      const candidate = line + ch;
      if (line && ctx.measureText(candidate).width > maxWidth) {
        ctx.fillText(line, pad, y);
        y += lineHeight;
        line = ch;
      } else {
        line = candidate;
      }
    }
    ctx.fillText(line, pad, y);
    y += lineHeight;
  }

  const dataUrl = canvas.toDataURL('image/png');
  return dataUrlToBytes(dataUrl).bytes;
}

export function dataUrlToBytes(dataUrl: string): { mime: string; bytes: Uint8Array } {
  const m = dataUrl.match(/^data:([^;]+);base64,(.*)$/);
  if (!m) throw new Error('올바르지 않은 이미지 데이터 형식입니다.');
  const mime = m[1];
  const bin = atob(m[2]);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return { mime, bytes };
}

function wrapAsciiText(text: string, maxCharsPerLine: number): string[] {
  const result: string[] = [];
  const cap = Math.max(6, maxCharsPerLine);
  for (const rawLine of text.replace(/\r\n/g, '\n').split('\n')) {
    if (rawLine.length <= cap) {
      result.push(rawLine);
      continue;
    }
    const words = rawLine.split(' ');
    let cur = '';
    for (const w of words) {
      const next = cur ? `${cur} ${w}` : w;
      if (cur && next.length > cap) {
        result.push(cur);
        cur = w;
      } else {
        cur = next;
      }
    }
    if (cur) result.push(cur);
  }
  return result;
}

export function parsePageRangeSpec(spec: string, totalPages: number): number[] {
  const clean = spec.trim();
  if (!clean) {
    throw new Error('추출할 페이지 번호를 입력해 주세요. (예: 1-3, 5)');
  }
  const seen = new Set<number>();
  const result: number[] = [];
  for (const part of clean.split(',')) {
    const token = part.trim();
    if (!token) continue;
    const rangeMatch = token.match(/^(\d+)\s*-\s*(\d+)$/);
    if (rangeMatch) {
      const start = Number.parseInt(rangeMatch[1], 10);
      const end = Number.parseInt(rangeMatch[2], 10);
      if (start < 1 || end < 1 || start > totalPages || end > totalPages) {
        throw new Error(`페이지 범위(${token})가 전체 페이지(1~${totalPages})를 벗어납니다.`);
      }
      const step = start <= end ? 1 : -1;
      for (let p = start; step === 1 ? p <= end : p >= end; p += step) {
        if (!seen.has(p)) {
          seen.add(p);
          result.push(p);
        }
      }
      continue;
    }
    if (/^\d+$/.test(token)) {
      const p = Number.parseInt(token, 10);
      if (p < 1 || p > totalPages) {
        throw new Error(`페이지 번호(${p})가 전체 페이지(1~${totalPages})를 벗어납니다.`);
      }
      if (!seen.has(p)) {
        seen.add(p);
        result.push(p);
      }
      continue;
    }
    throw new Error(`올바르지 않은 페이지 형식입니다: "${token}"`);
  }
  if (result.length === 0) {
    throw new Error('추출할 페이지 번호를 입력해 주세요. (예: 1-3, 5)');
  }
  return result;
}

export async function mergePdfBytes(
  baseBytes: Uint8Array,
  extraBytesList: Uint8Array[],
): Promise<Uint8Array> {
  const { PDFDocument } = await import('pdf-lib');
  const merged = await PDFDocument.load(baseBytes);
  for (const extra of extraBytesList) {
    const src = await PDFDocument.load(extra);
    const indices = src.getPageIndices();
    const copied = await merged.copyPages(src, indices);
    copied.forEach((p) => merged.addPage(p));
  }
  return merged.save();
}

export async function extractPdfPages(bytes: Uint8Array, pages: number[]): Promise<Uint8Array> {
  if (pages.length === 0) {
    throw new Error('추출할 페이지가 없습니다.');
  }
  const { PDFDocument } = await import('pdf-lib');
  const src = await PDFDocument.load(bytes);
  const total = src.getPageCount();
  const zeroBased = pages.map((p) => {
    if (p < 1 || p > total) {
      throw new Error(`페이지 번호(${p})가 전체 페이지(1~${total})를 벗어납니다.`);
    }
    return p - 1;
  });
  const out = await PDFDocument.create();
  const copied = await out.copyPages(src, zeroBased);
  copied.forEach((p) => out.addPage(p));
  return out.save();
}

export async function bakePdfAnnotations(
  bytes: Uint8Array,
  annotations: PdfAnnotation[],
  pageViewSizes?: Map<number, { width: number; height: number }>,
): Promise<Uint8Array> {
  if (annotations.length === 0) return bytes.slice();
  const { PDFDocument, StandardFonts, BlendMode, PDFArray, PDFHexString, PDFName, rgb } =
    await import('pdf-lib');
  const doc = await PDFDocument.load(bytes);

  const fontCache = new Map<string, Awaited<ReturnType<typeof doc.embedFont>>>();
  const getStdFont = async (family: PdfFontFamily, bold: boolean) => {
    const key = `${family}-${bold ? 'b' : 'r'}`;
    let font = fontCache.get(key);
    if (!font) {
      const enumName =
        family === 'serif'
          ? bold ? StandardFonts.TimesRomanBold : StandardFonts.TimesRoman
          : family === 'mono'
            ? bold ? StandardFonts.CourierBold : StandardFonts.Courier
            : bold ? StandardFonts.HelveticaBold : StandardFonts.Helvetica;
      font = await doc.embedFont(enumName);
      fontCache.set(key, font);
    }
    return font;
  };

  for (const ann of annotations) {
    const pageIdx = ann.page - 1;
    if (pageIdx < 0 || pageIdx >= doc.getPageCount()) continue;
    const page = doc.getPage(pageIdx);
    const { width: pdfW, height: pdfH } = page.getSize();
    const view = pageViewSizes?.get(ann.page);
    const scaleX = view && view.width > 0 ? pdfW / view.width : 1;
    const scaleY = view && view.height > 0 ? pdfH / view.height : 1;

    const toPdfRect = (x: number, y: number, w: number, h: number) => ({
      px: x * scaleX,
      py: pdfH - (y + h) * scaleY,
      pw: w * scaleX,
      ph: h * scaleY,
    });
    const toPdfPt = (x: number, y: number) => ({
      px: x * scaleX,
      py: pdfH - y * scaleY,
    });

    if (ann.type === 'highlight') {
      const c = parseHexColor(ann.color);
      const { px, py, pw, ph } = toPdfRect(ann.x, ann.y, ann.width, ann.height);
      page.drawRectangle({
        x: px,
        y: py,
        width: pw,
        height: ph,
        color: rgb(c.r, c.g, c.b),
        opacity: 0.35,
        blendMode: BlendMode.Multiply,
      });
    } else if (ann.type === 'underline' || ann.type === 'strikeout') {
      const c = parseHexColor(ann.color);
      const { px, py, pw, ph } = toPdfRect(ann.x, ann.y, ann.width, ann.height);
      const lineY = ann.type === 'underline' ? py + 2 : py + ph / 2;
      page.drawLine({
        start: { x: px, y: lineY },
        end: { x: px + pw, y: lineY },
        thickness: Math.max(1.2, 1.8 * scaleY),
        color: rgb(c.r, c.g, c.b),
      });
    } else if (ann.type === 'ink') {
      if (ann.points.length < 2) continue;
      const c = parseHexColor(ann.color);
      const thickness = Math.max(1, ann.strokeWidth * ((scaleX + scaleY) / 2));
      for (let i = 1; i < ann.points.length; i += 1) {
        const p1 = toPdfPt(ann.points[i - 1].x, ann.points[i - 1].y);
        const p2 = toPdfPt(ann.points[i].x, ann.points[i].y);
        page.drawLine({
          start: { x: p1.px, y: p1.py },
          end: { x: p2.px, y: p2.py },
          thickness,
          color: rgb(c.r, c.g, c.b),
        });
      }
    } else if (ann.type === 'stamp') {
      try {
        const { mime, bytes: imgBytes } = dataUrlToBytes(ann.imageDataUrl);
        const embedded = mime.includes('png')
          ? await doc.embedPng(imgBytes)
          : await doc.embedJpg(imgBytes);
        const { px, py, pw, ph } = toPdfRect(ann.x, ann.y, ann.width, ann.height);
        page.drawImage(embedded, { x: px, y: py, width: pw, height: ph });
      } catch {
        // Skip invalid stamp images without failing whole PDF save
      }
    } else if (ann.type === 'freetext') {
      const { px, py, pw, ph } = toPdfRect(ann.x, ann.y, ann.width, ann.height);
      if (ann.redactBg) {
        const bg = parseHexColor(ann.bgColor ?? '#FFFFFF');
        page.drawRectangle({
          x: px,
          y: py,
          width: pw,
          height: ph,
          color: rgb(bg.r, bg.g, bg.b),
          opacity: 1,
        });
      }
      if (!ann.text.trim()) continue;
      if (isPureAscii(ann.text)) {
        const font = await getStdFont(ann.fontFamily, ann.bold);
        const size = Math.max(6, ann.fontSize * scaleY);
        const c = parseHexColor(ann.color);
        const approxChars = Math.floor((pw - 4) / (size * 0.52));
        const lines = wrapAsciiText(ann.text, approxChars);
        let curY = py + ph - size - 2;
        for (const line of lines) {
          if (curY < py - size) break;
          page.drawText(line, {
            x: px + 2,
            y: curY,
            size,
            font,
            color: rgb(c.r, c.g, c.b),
          });
          curY -= size * 1.28;
        }
      } else {
        const pngBytes = renderUnicodeTextToPngBytes(ann);
        if (pngBytes) {
          const embedded = await doc.embedPng(pngBytes);
          page.drawImage(embedded, { x: px, y: py, width: pw, height: ph });
        }
      }
    } else if (ann.type === 'note') {
      const c = parseHexColor(ann.color || '#FACC15');
      const { px, py, pw, ph } = toPdfRect(ann.x, ann.y, ann.width, ann.height);
      page.drawRectangle({
        x: px,
        y: py,
        width: pw,
        height: ph,
        color: rgb(c.r, c.g, c.b),
        borderColor: rgb(0.45, 0.35, 0.05),
        borderWidth: 1,
      });
      page.drawLine({
        start: { x: px + pw * 0.2, y: py + ph * 0.65 },
        end: { x: px + pw * 0.8, y: py + ph * 0.65 },
        thickness: 1,
        color: rgb(0.35, 0.28, 0.08),
      });
      page.drawLine({
        start: { x: px + pw * 0.2, y: py + ph * 0.42 },
        end: { x: px + pw * 0.72, y: py + ph * 0.42 },
        thickness: 1,
        color: rgb(0.35, 0.28, 0.08),
      });
      const annotDict = doc.context.obj({
        Type: 'Annot',
        Subtype: 'Text',
        Rect: [px, py, px + pw, py + ph],
        Contents: PDFHexString.fromText(ann.text),
        T: PDFHexString.fromText('Maru Note'),
        Name: 'Note',
        C: [c.r, c.g, c.b],
      });
      const annotRef = doc.context.register(annotDict);
      let annotsArr = doc.context.lookupMaybe(page.node.get(PDFName.of('Annots')), PDFArray);
      if (!annotsArr) {
        annotsArr = doc.context.obj([]);
        page.node.set(PDFName.of('Annots'), annotsArr);
      }
      annotsArr.push(annotRef);
    }
  }

  return doc.save();
}
