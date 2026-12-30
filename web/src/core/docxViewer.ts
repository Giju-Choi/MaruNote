import DOMPurify from 'dompurify';
import type { HeadingItem } from './types';

export interface DocxViewResult {
  html: string;
  headings: HeadingItem[];
  pageCountHint: number;
  imageCount: number;
}

interface RunStyle {
  fontFamily?: string;
  fontSizePt?: number;
  color?: string;
  bgColor?: string;
  highlight?: string;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  strike?: boolean;
  vertAlign?: 'superscript' | 'subscript';
}

interface BorderSpec {
  widthPx: number;
  style: string;
  color: string;
}

interface ParagraphStyle {
  headingLevel?: number;
  align?: string;
  spaceBeforePt?: number;
  spaceAfterPt?: number;
  lineHeight?: number;
  leftIndentPt?: number;
  rightIndentPt?: number;
  firstLineIndentPt?: number;
  bgColor?: string;
  borderTop?: BorderSpec;
  borderBottom?: BorderSpec;
  borderLeft?: BorderSpec;
  borderRight?: BorderSpec;
  pageBreakBefore?: boolean;
  numId?: string;
  ilvl?: number;
}

interface NamedStyle {
  id: string;
  name: string;
  basedOn?: string;
  pStyle: ParagraphStyle;
  rStyle: RunStyle;
}

interface NumberingLevel {
  numFmt: string;
  lvlText: string;
  start: number;
}

interface RelEntry {
  target: string;
  type: string;
  isExternal: boolean;
}

interface RenderContext {
  styles: Map<string, NamedStyle>;
  defaultRunStyle: RunStyle;
  defaultParaStyle: ParagraphStyle;
  rels: Map<string, RelEntry>;
  files: Record<string, Uint8Array>;
  mediaDataUris: Map<string, string>;
  numLevels: Map<string, NumberingLevel>;
  numCounters: Map<string, number>;
  headings: HeadingItem[];
  headingSeq: number;
  imageCount: number;
  pageBreakCount: number;
}

const HIGHLIGHT_MAP: Record<string, string> = {
  yellow: '#FEF08A',
  green: '#BBF7D0',
  cyan: '#A5F3FC',
  magenta: '#F5D0FE',
  blue: '#BFDBFE',
  red: '#FECACA',
  darkblue: '#1E3A8A',
  darkcyan: '#155E75',
  darkgreen: '#166534',
  darkmagenta: '#6B21A8',
  darkred: '#991B1B',
  darkyellow: '#854D0E',
  lightgray: '#E5E7EB',
  darkgray: '#D1D5DB',
  black: '#111827',
};

const MEDIA_MIME_MAP: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  bmp: 'image/bmp',
};

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function getXmlAttr(el: Element, localName: string): string | null {
  for (let i = 0; i < el.attributes.length; i += 1) {
    const attr = el.attributes[i];
    if (attr.localName === localName) return attr.value;
  }
  return null;
}

function getDirectChildren(el: Element, localName: string): Element[] {
  const out: Element[] = [];
  for (let i = 0; i < el.childNodes.length; i += 1) {
    const node = el.childNodes[i];
    if (node.nodeType === 1 && (node as Element).localName === localName) {
      out.push(node as Element);
    }
  }
  return out;
}

function getDirectChild(el: Element, localName: string): Element | null {
  for (let i = 0; i < el.childNodes.length; i += 1) {
    const node = el.childNodes[i];
    if (node.nodeType === 1 && (node as Element).localName === localName) {
      return node as Element;
    }
  }
  return null;
}

function findFirstDescendant(el: Element, localName: string): Element | null {
  const list = el.getElementsByTagName('*');
  for (let i = 0; i < list.length; i += 1) {
    if (list[i].localName === localName) return list[i];
  }
  return null;
}

function findAllDescendants(el: Element, localName: string): Element[] {
  const out: Element[] = [];
  const list = el.getElementsByTagName('*');
  for (let i = 0; i < list.length; i += 1) {
    if (list[i].localName === localName) out.push(list[i]);
  }
  return out;
}

function safeHexColor(val: string | null): string | undefined {
  if (!val) return undefined;
  const clean = val.trim().replace(/^#/, '');
  if (!clean || clean.toLowerCase() === 'auto' || clean.toLowerCase() === 'transparent') return undefined;
  if (/^[0-9a-fA-F]{6}$/.test(clean)) return `#${clean.toUpperCase()}`;
  if (/^[0-9a-fA-F]{3}$/.test(clean)) return `#${clean.toUpperCase()}`;
  return undefined;
}

function safeFontFamily(name: string | null): string | undefined {
  if (!name) return undefined;
  const clean = name.replace(/["'<>;&]/g, '').trim();
  return clean || undefined;
}

function parseBoolToggle(el: Element | null): boolean | undefined {
  if (!el) return undefined;
  const val = getXmlAttr(el, 'val');
  if (val === null || val === '') return true;
  const low = val.toLowerCase();
  if (low === '0' || low === 'false' || low === 'off' || low === 'none') return false;
  return true;
}

function parseBorder(el: Element | null): BorderSpec | undefined {
  if (!el) return undefined;
  const val = (getXmlAttr(el, 'val') ?? '').toLowerCase();
  if (!val || val === 'none' || val === 'nil') return undefined;
  const szRaw = Number(getXmlAttr(el, 'sz') ?? '4');
  // OOXML border sz is in 1/8 pt
  const widthPx = Math.max(1, Math.min(6, Math.round((Number.isFinite(szRaw) ? szRaw : 4) / 8 * 1.333 * 10) / 10));
  const color = safeHexColor(getXmlAttr(el, 'color')) ?? '#94A3B8';
  let style = 'solid';
  if (val.includes('dashed') || val === 'dashsmallgap') style = 'dashed';
  else if (val.includes('dotted')) style = 'dotted';
  else if (val === 'double') style = 'double';
  return { widthPx, style, color };
}

function parseRunProps(rPr: Element | null): RunStyle {
  const rs: RunStyle = {};
  if (!rPr) return rs;

  const rFonts = getDirectChild(rPr, 'rFonts');
  if (rFonts) {
    const picked =
      getXmlAttr(rFonts, 'eastAsia')
      ?? getXmlAttr(rFonts, 'ascii')
      ?? getXmlAttr(rFonts, 'hAnsi')
      ?? getXmlAttr(rFonts, 'cs');
    const fam = safeFontFamily(picked);
    if (fam) rs.fontFamily = fam;
  }

  const sz = getDirectChild(rPr, 'sz') ?? getDirectChild(rPr, 'szCs');
  if (sz) {
    const halfPts = Number(getXmlAttr(sz, 'val') ?? '');
    if (Number.isFinite(halfPts) && halfPts > 0) {
      rs.fontSizePt = Math.max(6, Math.min(96, halfPts / 2));
    }
  }

  const col = getDirectChild(rPr, 'color');
  if (col) {
    const hex = safeHexColor(getXmlAttr(col, 'val'));
    if (hex) rs.color = hex;
  }

  const shd = getDirectChild(rPr, 'shd');
  if (shd) {
    const fill = safeHexColor(getXmlAttr(shd, 'fill'));
    if (fill) rs.bgColor = fill;
  }

  const hl = getDirectChild(rPr, 'highlight');
  if (hl) {
    const key = (getXmlAttr(hl, 'val') ?? '').toLowerCase();
    if (HIGHLIGHT_MAP[key]) rs.highlight = HIGHLIGHT_MAP[key];
  }

  const b = parseBoolToggle(getDirectChild(rPr, 'b'));
  if (b !== undefined) rs.bold = b;
  const i = parseBoolToggle(getDirectChild(rPr, 'i'));
  if (i !== undefined) rs.italic = i;
  const uEl = getDirectChild(rPr, 'u');
  if (uEl) {
    const uVal = (getXmlAttr(uEl, 'val') ?? 'single').toLowerCase();
    rs.underline = uVal !== 'none' && uVal !== 'false' && uVal !== '0';
  }
  const strike = parseBoolToggle(getDirectChild(rPr, 'strike') ?? getDirectChild(rPr, 'dstrike'));
  if (strike !== undefined) rs.strike = strike;

  const vert = getDirectChild(rPr, 'vertAlign');
  if (vert) {
    const v = (getXmlAttr(vert, 'val') ?? '').toLowerCase();
    if (v === 'superscript' || v === 'subscript') rs.vertAlign = v;
  }

  return rs;
}

function parseParaProps(pPr: Element | null): ParagraphStyle {
  const ps: ParagraphStyle = {};
  if (!pPr) return ps;

  const jc = getDirectChild(pPr, 'jc');
  if (jc) {
    const v = (getXmlAttr(jc, 'val') ?? '').toLowerCase();
    if (v === 'center') ps.align = 'center';
    else if (v === 'right' || v === 'end') ps.align = 'right';
    else if (v === 'both' || v === 'distribute') ps.align = 'justify';
    else if (v === 'left' || v === 'start') ps.align = 'left';
  }

  const spacing = getDirectChild(pPr, 'spacing');
  if (spacing) {
    const before = Number(getXmlAttr(spacing, 'before') ?? '');
    if (Number.isFinite(before) && before >= 0) ps.spaceBeforePt = Math.min(96, before / 20);
    const after = Number(getXmlAttr(spacing, 'after') ?? '');
    if (Number.isFinite(after) && after >= 0) ps.spaceAfterPt = Math.min(96, after / 20);
    const line = Number(getXmlAttr(spacing, 'line') ?? '');
    const lineRule = (getXmlAttr(spacing, 'lineRule') ?? 'auto').toLowerCase();
    if (Number.isFinite(line) && line > 0 && lineRule === 'auto') {
      ps.lineHeight = Math.max(1.0, Math.min(3.0, Math.round((line / 240) * 100) / 100));
    }
  }

  const ind = getDirectChild(pPr, 'ind');
  if (ind) {
    const left = Number(getXmlAttr(ind, 'left') ?? getXmlAttr(ind, 'start') ?? '');
    if (Number.isFinite(left) && left >= 0) ps.leftIndentPt = Math.min(240, left / 20);
    const right = Number(getXmlAttr(ind, 'right') ?? getXmlAttr(ind, 'end') ?? '');
    if (Number.isFinite(right) && right >= 0) ps.rightIndentPt = Math.min(240, right / 20);
    const first = Number(getXmlAttr(ind, 'firstLine') ?? '');
    if (Number.isFinite(first) && first >= 0) ps.firstLineIndentPt = Math.min(120, first / 20);
    const hanging = Number(getXmlAttr(ind, 'hanging') ?? '');
    if (Number.isFinite(hanging) && hanging > 0) ps.firstLineIndentPt = -Math.min(120, hanging / 20);
  }

  const shd = getDirectChild(pPr, 'shd');
  if (shd) {
    const fill = safeHexColor(getXmlAttr(shd, 'fill'));
    if (fill) ps.bgColor = fill;
  }

  const pBdr = getDirectChild(pPr, 'pBdr');
  if (pBdr) {
    ps.borderTop = parseBorder(getDirectChild(pBdr, 'top'));
    ps.borderBottom = parseBorder(getDirectChild(pBdr, 'bottom'));
    ps.borderLeft = parseBorder(getDirectChild(pBdr, 'left'));
    ps.borderRight = parseBorder(getDirectChild(pBdr, 'right'));
  }

  const pb = getDirectChild(pPr, 'pageBreakBefore');
  if (pb && parseBoolToggle(pb) !== false) ps.pageBreakBefore = true;

  const numPr = getDirectChild(pPr, 'numPr');
  if (numPr) {
    const numIdEl = getDirectChild(numPr, 'numId');
    const ilvlEl = getDirectChild(numPr, 'ilvl');
    const numId = numIdEl ? getXmlAttr(numIdEl, 'val') : null;
    if (numId && numId !== '0') {
      ps.numId = numId;
      const lvlNum = Number(ilvlEl ? getXmlAttr(ilvlEl, 'val') ?? '0' : '0');
      ps.ilvl = Number.isFinite(lvlNum) && lvlNum >= 0 ? lvlNum : 0;
    }
  }

  const outlineLvl = getDirectChild(pPr, 'outlineLvl');
  if (outlineLvl) {
    const lvl = Number(getXmlAttr(outlineLvl, 'val') ?? '');
    if (Number.isFinite(lvl) && lvl >= 0 && lvl <= 5) {
      ps.headingLevel = lvl + 1;
    }
  }

  return ps;
}

function inferHeadingLevel(styleId: string, styleName: string): number | undefined {
  for (const raw of [styleId, styleName]) {
    const low = raw.toLowerCase().replace(/[\s_-]+/g, '');
    if (low === 'title') return 1;
    if (low === 'subtitle') return 2;
    const m = low.match(/^heading([1-6])$/) ?? low.match(/^제목([1-6])$/);
    if (m) return Number(m[1]);
  }
  return undefined;
}

function parseStylesXml(xml: string | null): {
  styles: Map<string, NamedStyle>;
  defaultRunStyle: RunStyle;
  defaultParaStyle: ParagraphStyle;
} {
  const styles = new Map<string, NamedStyle>();
  let defaultRunStyle: RunStyle = {};
  let defaultParaStyle: ParagraphStyle = {};
  if (!xml) return { styles, defaultRunStyle, defaultParaStyle };

  const dom = new DOMParser().parseFromString(xml, 'application/xml');
  const root = dom.documentElement;
  if (!root || root.localName === 'parsererror') {
    return { styles, defaultRunStyle, defaultParaStyle };
  }

  const docDefaults = getDirectChild(root, 'docDefaults');
  if (docDefaults) {
    const rDef = getDirectChild(docDefaults, 'rPrDefault');
    const rPr = rDef ? getDirectChild(rDef, 'rPr') : null;
    defaultRunStyle = parseRunProps(rPr);
    const pDef = getDirectChild(docDefaults, 'pPrDefault');
    const pPr = pDef ? getDirectChild(pDef, 'pPr') : null;
    defaultParaStyle = parseParaProps(pPr);
  }

  for (const stEl of getDirectChildren(root, 'style')) {
    const id = getXmlAttr(stEl, 'styleId');
    if (!id) continue;
    const nameEl = getDirectChild(stEl, 'name');
    const name = (nameEl ? getXmlAttr(nameEl, 'val') : null) ?? id;
    const basedEl = getDirectChild(stEl, 'basedOn');
    const basedOn = basedEl ? getXmlAttr(basedEl, 'val') ?? undefined : undefined;
    const pStyle = parseParaProps(getDirectChild(stEl, 'pPr'));
    if (!pStyle.headingLevel) {
      pStyle.headingLevel = inferHeadingLevel(id, name);
    }
    const rStyle = parseRunProps(getDirectChild(stEl, 'rPr'));
    styles.set(id, { id, name, basedOn, pStyle, rStyle });
  }

  return { styles, defaultRunStyle, defaultParaStyle };
}

function resolveStyleChain(
  styleId: string | null,
  styles: Map<string, NamedStyle>,
  basePara: ParagraphStyle,
  baseRun: RunStyle,
): { pStyle: ParagraphStyle; rStyle: RunStyle } {
  const chain: NamedStyle[] = [];
  const seen = new Set<string>();
  let cur = styleId;
  while (cur && !seen.has(cur)) {
    seen.add(cur);
    const found = styles.get(cur);
    if (!found) break;
    chain.unshift(found);
    cur = found.basedOn ?? null;
  }
  let pStyle: ParagraphStyle = { ...basePara };
  let rStyle: RunStyle = { ...baseRun };
  for (const st of chain) {
    pStyle = { ...pStyle, ...stripUndefined(st.pStyle) };
    rStyle = { ...rStyle, ...stripUndefined(st.rStyle) };
  }
  return { pStyle, rStyle };
}

function stripUndefined<T extends object>(obj: T): Partial<T> {
  const out: Partial<T> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== undefined) (out as Record<string, unknown>)[k] = v;
  }
  return out;
}

function parseRelsMap(xml: string | null): Map<string, RelEntry> {
  const map = new Map<string, RelEntry>();
  if (!xml) return map;
  const dom = new DOMParser().parseFromString(xml, 'application/xml');
  for (const rel of findAllDescendants(dom.documentElement, 'Relationship')) {
    const id = getXmlAttr(rel, 'Id');
    const target = getXmlAttr(rel, 'Target');
    if (!id || !target) continue;
    const type = getXmlAttr(rel, 'Type') ?? '';
    const mode = (getXmlAttr(rel, 'TargetMode') ?? '').toLowerCase();
    map.set(id, { target, type, isExternal: mode === 'external' });
  }
  return map;
}

function parseNumberingMap(xml: string | null): Map<string, NumberingLevel> {
  const map = new Map<string, NumberingLevel>();
  if (!xml) return map;
  const dom = new DOMParser().parseFromString(xml, 'application/xml');
  const root = dom.documentElement;
  if (!root) return map;

  const abstracts = new Map<string, Map<string, NumberingLevel>>();
  for (const abs of getDirectChildren(root, 'abstractNum')) {
    const absId = getXmlAttr(abs, 'abstractNumId');
    if (!absId) continue;
    const lvls = new Map<string, NumberingLevel>();
    for (const lvl of getDirectChildren(abs, 'lvl')) {
      const ilvl = getXmlAttr(lvl, 'ilvl') ?? '0';
      const fmtEl = getDirectChild(lvl, 'numFmt');
      const txtEl = getDirectChild(lvl, 'lvlText');
      const startEl = getDirectChild(lvl, 'start');
      const startRaw = Number(startEl ? getXmlAttr(startEl, 'val') ?? '1' : '1');
      lvls.set(ilvl, {
        numFmt: (fmtEl ? getXmlAttr(fmtEl, 'val') : null) ?? 'bullet',
        lvlText: (txtEl ? getXmlAttr(txtEl, 'val') : null) ?? '•',
        start: Number.isFinite(startRaw) ? startRaw : 1,
      });
    }
    abstracts.set(absId, lvls);
  }

  for (const num of getDirectChildren(root, 'num')) {
    const numId = getXmlAttr(num, 'numId');
    const absRef = getDirectChild(num, 'abstractNumId');
    const absId = absRef ? getXmlAttr(absRef, 'val') : null;
    if (!numId || !absId) continue;
    const lvls = abstracts.get(absId);
    if (!lvls) continue;
    for (const [ilvl, info] of lvls.entries()) {
      map.set(`${numId}:${ilvl}`, info);
    }
  }
  return map;
}

function toRoman(num: number): string {
  const table: Array<[number, string]> = [
    [1000, 'M'], [900, 'CM'], [500, 'D'], [400, 'CD'], [100, 'C'],
    [90, 'XC'], [50, 'L'], [40, 'XL'], [10, 'X'], [9, 'IX'],
    [5, 'V'], [4, 'IV'], [1, 'I'],
  ];
  let n = Math.max(1, num);
  let out = '';
  for (const [val, sym] of table) {
    while (n >= val) {
      out += sym;
      n -= val;
    }
  }
  return out;
}

function toAlpha(num: number): string {
  let n = Math.max(1, num);
  let out = '';
  while (n > 0) {
    n -= 1;
    out = String.fromCharCode(97 + (n % 26)) + out;
    n = Math.floor(n / 26);
  }
  return out;
}

function formatCounter(value: number, fmt: string): string {
  switch (fmt.toLowerCase()) {
    case 'lowerroman':
      return toRoman(value).toLowerCase();
    case 'upperroman':
      return toRoman(value);
    case 'lowerletter':
      return toAlpha(value);
    case 'upperletter':
      return toAlpha(value).toUpperCase();
    default:
      return String(value);
  }
}

function nextListMarker(numId: string, ilvl: number, ctx: RenderContext): string {
  const spec = ctx.numLevels.get(`${numId}:${ilvl}`);
  const fmt = spec?.numFmt ?? 'bullet';
  if (fmt.toLowerCase() === 'bullet') {
    const glyph = ilvl === 0 ? '•' : ilvl === 1 ? '◦' : '▪';
    return glyph;
  }
  // Reset deeper counters for this numId
  const prefix = `${numId}:`;
  for (const k of Array.from(ctx.numCounters.keys())) {
    if (k.startsWith(prefix)) {
      const kLvl = Number(k.slice(prefix.length));
      if (Number.isFinite(kLvl) && kLvl > ilvl) {
        ctx.numCounters.delete(k);
      }
    }
  }
  const key = `${numId}:${ilvl}`;
  const start = spec?.start ?? 1;
  const cur = ctx.numCounters.has(key) ? (ctx.numCounters.get(key) ?? 0) + 1 : start;
  ctx.numCounters.set(key, cur);
  const formatted = formatCounter(cur, fmt);
  const tpl = spec?.lvlText;
  if (tpl && /%\d+/.test(tpl)) {
    return tpl.replace(/%(\d+)/g, (_m, nStr) => {
      const idx = Math.max(0, Number(nStr) - 1);
      if (idx === ilvl) return formatted;
      const otherSpec = ctx.numLevels.get(`${numId}:${idx}`);
      const otherVal = ctx.numCounters.get(`${numId}:${idx}`) ?? otherSpec?.start ?? 1;
      return formatCounter(otherVal, otherSpec?.numFmt ?? 'decimal');
    });
  }
  return `${formatted}.`;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const slice = bytes.subarray(i, i + chunkSize);
    binary += String.fromCharCode(...slice);
  }
  return btoa(binary);
}

function resolveWordPath(target: string): string {
  const clean = target.replace(/\\/g, '/').replace(/^\/+/, '');
  if (clean.toLowerCase().startsWith('word/')) return clean;
  const joined = `word/${clean}`.split('/');
  const resolved: string[] = [];
  for (const seg of joined) {
    if (!seg || seg === '.') continue;
    if (seg === '..') resolved.pop();
    else resolved.push(seg);
  }
  return resolved.join('/');
}

function findZipBytes(files: Record<string, Uint8Array>, path: string): Uint8Array | null {
  if (files[path]) return files[path];
  const low = path.toLowerCase();
  for (const k of Object.keys(files)) {
    if (k.toLowerCase() === low) return files[k];
  }
  return null;
}

function getMediaDataUri(rId: string, rels: Map<string, RelEntry>, ctx: RenderContext): string | null {
  const rel = rels.get(rId);
  if (!rel || rel.isExternal) return null;
  const zipPath = resolveWordPath(rel.target);
  const cached = ctx.mediaDataUris.get(zipPath);
  if (cached) return cached;
  const dot = zipPath.lastIndexOf('.');
  const ext = dot >= 0 ? zipPath.slice(dot + 1).toLowerCase() : '';
  const mime = MEDIA_MIME_MAP[ext];
  if (!mime) return null;
  const data = findZipBytes(ctx.files, zipPath);
  if (!data) return null;
  const uri = `data:${mime};base64,${bytesToBase64(data)}`;
  ctx.mediaDataUris.set(zipPath, uri);
  return uri;
}

function runStyleToCss(rs: RunStyle): string {
  const css: string[] = [];
  if (rs.fontFamily) css.push(`font-family:'${rs.fontFamily}',system-ui,sans-serif`);
  if (rs.fontSizePt) css.push(`font-size:${rs.fontSizePt}pt`);
  if (rs.color) css.push(`color:${rs.color}`);
  if (rs.highlight) css.push(`background-color:${rs.highlight}`);
  else if (rs.bgColor) css.push(`background-color:${rs.bgColor}`);
  if (rs.bold) css.push('font-weight:700');
  if (rs.italic) css.push('font-style:italic');
  const deco: string[] = [];
  if (rs.underline) deco.push('underline');
  if (rs.strike) deco.push('line-through');
  if (deco.length > 0) css.push(`text-decoration:${deco.join(' ')}`);
  return css.join(';');
}

function borderCss(prop: string, spec?: BorderSpec): string | null {
  if (!spec) return null;
  return `${prop}:${spec.widthPx}px ${spec.style} ${spec.color}`;
}

function paraStyleToCss(ps: ParagraphStyle): string {
  const css: string[] = [];
  if (ps.align) css.push(`text-align:${ps.align}`);
  if (ps.spaceBeforePt !== undefined) css.push(`margin-top:${ps.spaceBeforePt}pt`);
  if (ps.spaceAfterPt !== undefined) css.push(`margin-bottom:${ps.spaceAfterPt}pt`);
  if (ps.lineHeight !== undefined) css.push(`line-height:${ps.lineHeight}`);
  if (ps.leftIndentPt !== undefined) css.push(`padding-left:${ps.leftIndentPt}pt`);
  if (ps.rightIndentPt !== undefined) css.push(`padding-right:${ps.rightIndentPt}pt`);
  if (ps.firstLineIndentPt !== undefined) css.push(`text-indent:${ps.firstLineIndentPt}pt`);
  if (ps.bgColor) css.push(`background-color:${ps.bgColor}`);
  for (const [prop, spec] of [
    ['border-top', ps.borderTop],
    ['border-bottom', ps.borderBottom],
    ['border-left', ps.borderLeft],
    ['border-right', ps.borderRight],
  ] as const) {
    const b = borderCss(prop, spec);
    if (b) css.push(b);
  }
  return css.join(';');
}

function renderDrawingHtml(el: Element, rels: Map<string, RelEntry>, ctx: RenderContext): string {
  const blip = findFirstDescendant(el, 'blip');
  if (!blip) return '';
  const rId = getXmlAttr(blip, 'embed') ?? getXmlAttr(blip, 'link');
  if (!rId) return '';
  const uri = getMediaDataUri(rId, rels, ctx);
  if (!uri) return '';

  ctx.imageCount += 1;
  const extent = findFirstDescendant(el, 'extent');
  let styleAttr = 'max-width:100%;height:auto;';
  if (extent) {
    const cx = Number(getXmlAttr(extent, 'cx') ?? '');
    const cy = Number(getXmlAttr(extent, 'cy') ?? '');
    if (Number.isFinite(cx) && cx > 0) {
      // 1 pt = 12700 EMU, 96dpi => 1 pt = 1.3333 px => 1 px = 9525 EMU
      const wPx = Math.max(8, Math.round(cx / 9525));
      styleAttr = `width:${wPx}px;max-width:100%;height:auto;`;
      if (Number.isFinite(cy) && cy > 0) {
        const hPx = Math.max(8, Math.round(cy / 9525));
        styleAttr = `width:${wPx}px;max-width:100%;aspect-ratio:${wPx}/${hPx};height:auto;`;
      }
    }
  }
  const docPr = findFirstDescendant(el, 'docPr');
  const alt = escapeHtml((docPr ? getXmlAttr(docPr, 'descr') ?? getXmlAttr(docPr, 'name') : null) ?? '이미지');
  return `<img src="${uri}" alt="${alt}" style="${styleAttr}" />`;
}

function renderRunHtml(
  rEl: Element,
  baseRunStyle: RunStyle,
  rels: Map<string, RelEntry>,
  ctx: RenderContext,
): string {
  const rPr = getDirectChild(rEl, 'rPr');
  const rStyleRef = rPr ? getDirectChild(rPr, 'rStyle') : null;
  const refId = rStyleRef ? getXmlAttr(rStyleRef, 'val') : null;
  const resolved = refId
    ? resolveStyleChain(refId, ctx.styles, {}, baseRunStyle).rStyle
    : { ...baseRunStyle };
  const merged: RunStyle = { ...resolved, ...stripUndefined(parseRunProps(rPr)) };

  const parts: string[] = [];
  for (let i = 0; i < rEl.childNodes.length; i += 1) {
    const node = rEl.childNodes[i];
    if (node.nodeType !== 1) continue;
    const child = node as Element;
    if (child.localName === 't') {
      const txt = child.textContent ?? '';
      if (txt) parts.push(escapeHtml(txt));
    } else if (child.localName === 'tab') {
      parts.push('&nbsp;&nbsp;&nbsp;&nbsp;');
    } else if (child.localName === 'br' || child.localName === 'cr') {
      const brType = (getXmlAttr(child, 'type') ?? '').toLowerCase();
      if (brType === 'page') {
        ctx.pageBreakCount += 1;
        parts.push('<div class="docx-page-break" aria-label="페이지 나누기"></div>');
      } else {
        parts.push('<br/>');
      }
    } else if (child.localName === 'drawing' || child.localName === 'pict') {
      const img = renderDrawingHtml(child, rels, ctx);
      if (img) parts.push(img);
    }
  }

  const inner = parts.join('');
  if (!inner) return '';
  if (inner.includes('class="docx-page-break"') && inner.replace(/<[^>]+>/g, '').trim() === '') {
    return inner;
  }

  let wrapped = inner;
  if (merged.vertAlign === 'superscript') wrapped = `<sup>${wrapped}</sup>`;
  else if (merged.vertAlign === 'subscript') wrapped = `<sub>${wrapped}</sub>`;
  const css = runStyleToCss(merged);
  return css ? `<span style="${css}">${wrapped}</span>` : wrapped;
}

function renderParagraphHtml(
  pEl: Element,
  rels: Map<string, RelEntry>,
  ctx: RenderContext,
  options?: { inTable?: boolean; inHeaderFooter?: boolean },
): string {
  const pPr = getDirectChild(pEl, 'pPr');
  const pStyleRef = pPr ? getDirectChild(pPr, 'pStyle') : null;
  const styleId = pStyleRef ? getXmlAttr(pStyleRef, 'val') : null;
  const { pStyle: chainPara, rStyle: chainRun } = resolveStyleChain(
    styleId,
    ctx.styles,
    ctx.defaultParaStyle,
    ctx.defaultRunStyle,
  );
  const directPara = parseParaProps(pPr);
  const pStyle: ParagraphStyle = { ...chainPara, ...stripUndefined(directPara) };
  const pRPr = pPr ? getDirectChild(pPr, 'rPr') : null;
  const baseRun: RunStyle = { ...chainRun, ...stripUndefined(parseRunProps(pRPr)) };

  const prefixBreaks: string[] = [];
  if (pStyle.pageBreakBefore && !options?.inTable && !options?.inHeaderFooter) {
    ctx.pageBreakCount += 1;
    prefixBreaks.push('<div class="docx-page-break" aria-label="페이지 나누기"></div>');
  }

  const chunks: string[] = [];
  const plainParts: string[] = [];
  for (let i = 0; i < pEl.childNodes.length; i += 1) {
    const node = pEl.childNodes[i];
    if (node.nodeType !== 1) continue;
    const child = node as Element;
    if (child.localName === 'r') {
      const rendered = renderRunHtml(child, baseRun, rels, ctx);
      if (rendered) chunks.push(rendered);
      for (const t of getDirectChildren(child, 't')) {
        if (t.textContent) plainParts.push(t.textContent);
      }
    } else if (child.localName === 'hyperlink') {
      const rId = getXmlAttr(child, 'id');
      const rel = rId ? rels.get(rId) : undefined;
      const href = rel?.target ?? '';
      const linkRuns = getDirectChildren(child, 'r')
        .map((r) => renderRunHtml(r, { color: '#2563EB', underline: true, ...baseRun }, rels, ctx))
        .join('');
      if (linkRuns) {
        if (/^(https?:\/\/|mailto:)/i.test(href)) {
          chunks.push(
            `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${linkRuns}</a>`,
          );
        } else {
          chunks.push(linkRuns);
        }
      }
    }
  }

  const rawJoined = chunks.join('');
  if (
    rawJoined
    && rawJoined.includes('class="docx-page-break"')
    && rawJoined.replace(/<[^>]+>/g, '').trim() === ''
  ) {
    return `${prefixBreaks.join('')}${rawJoined}`;
  }

  const body = rawJoined || '&nbsp;';
  const css = paraStyleToCss(pStyle);
  const styleAttr = css ? ` style="${css}"` : '';

  if (pStyle.headingLevel && !options?.inTable && !options?.inHeaderFooter) {
    const lvl = Math.max(1, Math.min(6, pStyle.headingLevel));
    const plain = plainParts.join('').trim();
    let idAttr = '';
    if (plain) {
      ctx.headingSeq += 1;
      const hid = `docx-h-${ctx.headingSeq}`;
      idAttr = ` id="${hid}"`;
      ctx.headings.push({ id: hid, level: lvl, text: plain, line: ctx.headingSeq });
    }
    return `${prefixBreaks.join('')}<h${lvl}${idAttr} class="docx-heading"${styleAttr}>${body}</h${lvl}>`;
  }

  if (pStyle.numId && !options?.inHeaderFooter) {
    const ilvl = pStyle.ilvl ?? 0;
    const marker = escapeHtml(nextListMarker(pStyle.numId, ilvl, ctx));
    const indentPx = 14 + ilvl * 20;
    const extraCss = css ? `;${css}` : '';
    return `${prefixBreaks.join('')}<div class="docx-list-item" style="padding-left:${indentPx}px${extraCss}"><span class="docx-list-marker">${marker}</span><span class="docx-list-body">${body}</span></div>`;
  }

  return `${prefixBreaks.join('')}<p class="docx-p"${styleAttr}>${body}</p>`;
}

interface TableBorderSet {
  top?: BorderSpec;
  bottom?: BorderSpec;
  left?: BorderSpec;
  right?: BorderSpec;
  insideH?: BorderSpec;
  insideV?: BorderSpec;
}

function parseBorderSet(container: Element | null): TableBorderSet {
  if (!container) return {};
  return {
    top: parseBorder(getDirectChild(container, 'top')),
    bottom: parseBorder(getDirectChild(container, 'bottom')),
    left: parseBorder(getDirectChild(container, 'left')),
    right: parseBorder(getDirectChild(container, 'right')),
    insideH: parseBorder(getDirectChild(container, 'insideH')),
    insideV: parseBorder(getDirectChild(container, 'insideV')),
  };
}

interface CellBuild {
  el: Element;
  colSpan: number;
  rowSpan: number;
  skip: boolean;
  isHeader: boolean;
}

function renderTableHtml(tblEl: Element, rels: Map<string, RelEntry>, ctx: RenderContext): string {
  const tblPr = getDirectChild(tblEl, 'tblPr');
  const tblBorders = parseBorderSet(tblPr ? getDirectChild(tblPr, 'tblBorders') : null);
  const trEls = getDirectChildren(tblEl, 'tr');
  if (trEls.length === 0) return '';

  // Build logical grid supporting gridSpan (colspan) and vMerge (rowspan)
  const grid: CellBuild[][] = [];
  const activeVMerge: Map<number, CellBuild> = new Map();

  for (let rIdx = 0; rIdx < trEls.length; rIdx += 1) {
    const tr = trEls[rIdx];
    const trPr = getDirectChild(tr, 'trPr');
    const isHeaderRow = Boolean(trPr && getDirectChild(trPr, 'tblHeader') && parseBoolToggle(getDirectChild(trPr, 'tblHeader')) !== false);
    const rowBuilds: CellBuild[] = [];
    let colCursor = 0;

    for (const tc of getDirectChildren(tr, 'tc')) {
      const tcPr = getDirectChild(tc, 'tcPr');
      const gridSpanEl = tcPr ? getDirectChild(tcPr, 'gridSpan') : null;
      const spanRaw = Number(gridSpanEl ? getXmlAttr(gridSpanEl, 'val') ?? '1' : '1');
      const colSpan = Number.isFinite(spanRaw) && spanRaw >= 1 ? spanRaw : 1;

      const vMergeEl = tcPr ? getDirectChild(tcPr, 'vMerge') : null;
      const isVMergeContinue = Boolean(vMergeEl && (getXmlAttr(vMergeEl, 'val') ?? '').toLowerCase() !== 'restart');
      const isVMergeRestart = Boolean(vMergeEl && (getXmlAttr(vMergeEl, 'val') ?? '').toLowerCase() === 'restart');

      if (isVMergeContinue && activeVMerge.has(colCursor)) {
        const origin = activeVMerge.get(colCursor)!;
        origin.rowSpan += 1;
        rowBuilds.push({ el: tc, colSpan, rowSpan: 1, skip: true, isHeader: isHeaderRow });
      } else {
        const cell: CellBuild = { el: tc, colSpan, rowSpan: 1, skip: false, isHeader: isHeaderRow };
        rowBuilds.push(cell);
        if (isVMergeRestart) {
          for (let c = colCursor; c < colCursor + colSpan; c += 1) activeVMerge.set(c, cell);
        } else {
          for (let c = colCursor; c < colCursor + colSpan; c += 1) activeVMerge.delete(c);
        }
      }
      colCursor += colSpan;
    }
    grid.push(rowBuilds);
  }

  const rowHtmls = grid.map((row, rIdx) => {
    const isFirstRow = rIdx === 0;
    const isLastRow = rIdx === grid.length - 1;
    const cellsHtml = row
      .filter((c) => !c.skip)
      .map((cell, cIdx) => {
        const tcPr = getDirectChild(cell.el, 'tcPr');
        const css: string[] = [];

        const shd = tcPr ? getDirectChild(tcPr, 'shd') : null;
        const fill = safeHexColor(shd ? getXmlAttr(shd, 'fill') : null);
        if (fill) css.push(`background-color:${fill}`);

        const vAlign = tcPr ? getDirectChild(tcPr, 'vAlign') : null;
        if (vAlign) {
          const v = (getXmlAttr(vAlign, 'val') ?? '').toLowerCase();
          if (v === 'center') css.push('vertical-align:middle');
          else if (v === 'bottom') css.push('vertical-align:bottom');
          else css.push('vertical-align:top');
        }

        const tcBorders = parseBorderSet(tcPr ? getDirectChild(tcPr, 'tcBorders') : null);
        const topB = tcBorders.top ?? (isFirstRow ? tblBorders.top : tblBorders.insideH);
        const botB = tcBorders.bottom ?? (isLastRow ? tblBorders.bottom : tblBorders.insideH);
        const leftB = tcBorders.left ?? (cIdx === 0 ? tblBorders.left : tblBorders.insideV);
        const rightB = tcBorders.right ?? tblBorders.right ?? tblBorders.insideV;
        for (const [prop, spec] of [
          ['border-top', topB],
          ['border-bottom', botB],
          ['border-left', leftB],
          ['border-right', rightB],
        ] as const) {
          const b = borderCss(prop, spec);
          if (b) css.push(b);
        }

        const innerBlocks: string[] = [];
        for (let i = 0; i < cell.el.childNodes.length; i += 1) {
          const node = cell.el.childNodes[i];
          if (node.nodeType !== 1) continue;
          const child = node as Element;
          if (child.localName === 'p') {
            innerBlocks.push(renderParagraphHtml(child, rels, ctx, { inTable: true }));
          } else if (child.localName === 'tbl') {
            innerBlocks.push(renderTableHtml(child, rels, ctx));
          }
        }

        const tag = cell.isHeader ? 'th' : 'td';
        const attrs: string[] = [];
        if (cell.colSpan > 1) attrs.push(`colspan="${cell.colSpan}"`);
        if (cell.rowSpan > 1) attrs.push(`rowspan="${cell.rowSpan}"`);
        if (css.length > 0) attrs.push(`style="${css.join(';')}"`);
        const attrStr = attrs.length ? ` ${attrs.join(' ')}` : '';
        return `<${tag}${attrStr}>${innerBlocks.join('') || '&nbsp;'}</${tag}>`;
      })
      .join('');
    return `<tr>${cellsHtml}</tr>`;
  });

  return `<div class="docx-table-wrap"><table class="docx-table"><tbody>${rowHtmls.join('')}</tbody></table></div>`;
}

function renderPartBlocks(
  xml: string,
  rels: Map<string, RelEntry>,
  ctx: RenderContext,
  inHeaderFooter: boolean,
): string {
  const dom = new DOMParser().parseFromString(xml, 'application/xml');
  const root = dom.documentElement;
  if (!root || root.localName === 'parsererror') return '';
  const blocks: string[] = [];
  for (let i = 0; i < root.childNodes.length; i += 1) {
    const node = root.childNodes[i];
    if (node.nodeType !== 1) continue;
    const el = node as Element;
    if (el.localName === 'p') {
      blocks.push(renderParagraphHtml(el, rels, ctx, { inHeaderFooter }));
    } else if (el.localName === 'tbl') {
      blocks.push(renderTableHtml(el, rels, ctx));
    }
  }
  return blocks.join('');
}

function extractSheetStyle(bodyEl: Element): string {
  const sectPr = getDirectChild(bodyEl, 'sectPr');
  if (!sectPr) return '';
  const css: string[] = [];
  const pgSz = getDirectChild(sectPr, 'pgSz');
  if (pgSz) {
    const w = Number(getXmlAttr(pgSz, 'w') ?? '');
    if (Number.isFinite(w) && w > 0) {
      const wPt = Math.max(320, Math.min(1200, Math.round(w / 20)));
      css.push(`width:${wPt}pt`);
    }
  }
  const pgMar = getDirectChild(sectPr, 'pgMar');
  if (pgMar) {
    const top = Math.max(18, Math.min(120, Math.round(Number(getXmlAttr(pgMar, 'top') ?? '1080') / 20)));
    const right = Math.max(18, Math.min(120, Math.round(Number(getXmlAttr(pgMar, 'right') ?? '1080') / 20)));
    const bottom = Math.max(18, Math.min(120, Math.round(Number(getXmlAttr(pgMar, 'bottom') ?? '1080') / 20)));
    const left = Math.max(18, Math.min(120, Math.round(Number(getXmlAttr(pgMar, 'left') ?? '1080') / 20)));
    if ([top, right, bottom, left].every((v) => Number.isFinite(v))) {
      css.push(`padding:${top}pt ${right}pt ${bottom}pt ${left}pt`);
    }
  }
  return css.join(';');
}

function decodeXmlFile(files: Record<string, Uint8Array>, path: string): string | null {
  const data = findZipBytes(files, path);
  return data ? new TextDecoder('utf-8').decode(data) : null;
}

function sanitizeDocxHtml(rawHtml: string): string {
  return DOMPurify.sanitize(rawHtml, {
    ALLOWED_TAGS: [
      'article', 'header', 'footer', 'section', 'div', 'span', 'p', 'br',
      'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
      'table', 'thead', 'tbody', 'tr', 'th', 'td',
      'a', 'img', 'sup', 'sub', 'strong', 'em', 'u', 's',
    ],
    ALLOWED_ATTR: [
      'class', 'id', 'style', 'href', 'target', 'rel',
      'src', 'alt', 'colspan', 'rowspan', 'aria-label',
    ],
    ADD_URI_SAFE_ATTR: ['colspan', 'rowspan'],
    ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|#|data:image\/(?:png|jpe?g|gif|webp|bmp);base64,)/i,
    FORBID_TAGS: ['script', 'iframe', 'object', 'embed', 'svg', 'math', 'form', 'input'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'onfocus'],
  });
}

/**
 * Renders a Word (.docx) binary directly into sanitized, rich read-only HTML in the browser.
 * Lazily imports `fflate` and preserves styles, headings, lists, merged tables, images, and header/footer.
 */
export async function renderDocxBytesToHtml(
  bytes: Uint8Array,
  filename?: string,
): Promise<DocxViewResult> {
  const { unzipSync } = await import('fflate');
  let files: Record<string, Uint8Array>;
  try {
    files = unzipSync(bytes);
  } catch {
    throw new Error('Word(.docx) 파일의 압축을 풀 수 없습니다.');
  }

  const docXml = decodeXmlFile(files, 'word/document.xml');
  if (!docXml) {
    throw new Error('유효한 Word(.docx) 문서가 아닙니다. (word/document.xml 없음)');
  }

  const { styles, defaultRunStyle, defaultParaStyle } = parseStylesXml(
    decodeXmlFile(files, 'word/styles.xml'),
  );
  const rels = parseRelsMap(decodeXmlFile(files, 'word/_rels/document.xml.rels'));
  const numLevels = parseNumberingMap(decodeXmlFile(files, 'word/numbering.xml'));

  const ctx: RenderContext = {
    styles,
    defaultRunStyle,
    defaultParaStyle,
    rels,
    files,
    mediaDataUris: new Map(),
    numLevels,
    numCounters: new Map(),
    headings: [],
    headingSeq: 0,
    imageCount: 0,
    pageBreakCount: 0,
  };

  const dom = new DOMParser().parseFromString(docXml, 'application/xml');
  const bodyEl = findFirstDescendant(dom.documentElement, 'body');
  if (!bodyEl) {
    const stem = escapeHtml((filename ?? 'document').replace(/\.docx$/i, ''));
    return {
      html: sanitizeDocxHtml(`<article class="docx-sheet"><h1 class="docx-heading">${stem}</h1></article>`),
      headings: [],
      pageCountHint: 1,
      imageCount: 0,
    };
  }

  // Optional header/footer referenced by sectPr
  const sectPr = getDirectChild(bodyEl, 'sectPr');
  let headerHtml = '';
  let footerHtml = '';
  if (sectPr) {
    const hdrRef = getDirectChildren(sectPr, 'headerReference').find(
      (el) => (getXmlAttr(el, 'type') ?? 'default').toLowerCase() === 'default',
    ) ?? getDirectChild(sectPr, 'headerReference');
    if (hdrRef) {
      const rId = getXmlAttr(hdrRef, 'id');
      const rel = rId ? rels.get(rId) : undefined;
      if (rel && !rel.isExternal) {
        const hdrPath = resolveWordPath(rel.target);
        const hdrXml = decodeXmlFile(files, hdrPath);
        if (hdrXml) {
          const relsPath = hdrPath.replace(/([^/]+)$/, '_rels/$1.rels');
          const hdrRels = parseRelsMap(decodeXmlFile(files, relsPath));
          headerHtml = renderPartBlocks(hdrXml, hdrRels.size ? hdrRels : rels, ctx, true);
        }
      }
    }

    const ftrRef = getDirectChildren(sectPr, 'footerReference').find(
      (el) => (getXmlAttr(el, 'type') ?? 'default').toLowerCase() === 'default',
    ) ?? getDirectChild(sectPr, 'footerReference');
    if (ftrRef) {
      const rId = getXmlAttr(ftrRef, 'id');
      const rel = rId ? rels.get(rId) : undefined;
      if (rel && !rel.isExternal) {
        const ftrPath = resolveWordPath(rel.target);
        const ftrXml = decodeXmlFile(files, ftrPath);
        if (ftrXml) {
          const relsPath = ftrPath.replace(/([^/]+)$/, '_rels/$1.rels');
          const ftrRels = parseRelsMap(decodeXmlFile(files, relsPath));
          footerHtml = renderPartBlocks(ftrXml, ftrRels.size ? ftrRels : rels, ctx, true);
        }
      }
    }
  }

  const bodyBlocks: string[] = [];
  for (let i = 0; i < bodyEl.childNodes.length; i += 1) {
    const node = bodyEl.childNodes[i];
    if (node.nodeType !== 1) continue;
    const el = node as Element;
    if (el.localName === 'p') {
      bodyBlocks.push(renderParagraphHtml(el, rels, ctx));
    } else if (el.localName === 'tbl') {
      bodyBlocks.push(renderTableHtml(el, rels, ctx));
    }
  }

  const sheetStyle = extractSheetStyle(bodyEl);
  const rawHtml =
    `<article class="docx-sheet"${sheetStyle ? ` style="${sheetStyle}"` : ''}>`
    + (headerHtml ? `<header class="docx-header">${headerHtml}</header>` : '')
    + `<div class="docx-body">${bodyBlocks.join('') || '<p class="docx-p">&nbsp;</p>'}</div>`
    + (footerHtml ? `<footer class="docx-footer">${footerHtml}</footer>` : '')
    + `</article>`;

  return {
    html: sanitizeDocxHtml(rawHtml),
    headings: ctx.headings,
    pageCountHint: Math.max(1, ctx.pageBreakCount + 1),
    imageCount: ctx.imageCount,
  };
}
