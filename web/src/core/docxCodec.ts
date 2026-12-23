import { marked, type Token, type Tokens } from 'marked';
import { parseFrontmatter } from './markdown';

type DocxModule = typeof import('docx');
type InlineNode = InstanceType<DocxModule['TextRun']> | InstanceType<DocxModule['ExternalHyperlink']>;

interface InlineStyleState {
  bold?: boolean;
  italics?: boolean;
  strike?: boolean;
  underline?: boolean;
  highlight?: boolean;
  code?: boolean;
}

function splitHighlightedPlainText(text: string): Array<{ text: string; highlight: boolean }> {
  const parts: Array<{ text: string; highlight: boolean }> = [];
  const re = /==(?=\S)([\s\S]+?)(?<=\S)==/g;
  let last = 0;
  for (const m of text.matchAll(re)) {
    const idx = m.index ?? 0;
    if (idx > last) {
      parts.push({ text: text.slice(last, idx), highlight: false });
    }
    parts.push({ text: m[1], highlight: true });
    last = idx + m[0].length;
  }
  if (last < text.length) {
    parts.push({ text: text.slice(last), highlight: false });
  }
  return parts;
}

function makeTextRun(docx: DocxModule, text: string, style: InlineStyleState) {
  if (!text) return null;
  return new docx.TextRun({
    text,
    bold: style.bold || undefined,
    italics: style.italics || undefined,
    strike: style.strike || undefined,
    underline: style.underline ? { type: docx.UnderlineType.SINGLE } : undefined,
    highlight: style.highlight ? 'yellow' : undefined,
    font: style.code ? 'Consolas' : undefined,
    shading: style.code
      ? { type: docx.ShadingType.CLEAR, color: 'auto', fill: 'F1F5F9' }
      : undefined,
  });
}

function decodeBasicEntities(value: string): string {
  return value
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}

function inlineTokensToRuns(
  docx: DocxModule,
  tokens: Token[] | undefined,
  style: InlineStyleState,
): InlineNode[] {
  if (!tokens || tokens.length === 0) return [];
  const out: InlineNode[] = [];

  for (const tok of tokens) {
    if (tok.type === 'text') {
      const t = tok as Tokens.Text;
      if (t.tokens && t.tokens.length > 0) {
        out.push(...inlineTokensToRuns(docx, t.tokens, style));
      } else {
        for (const seg of splitHighlightedPlainText(decodeBasicEntities(t.text))) {
          const run = makeTextRun(docx, seg.text, {
            ...style,
            highlight: style.highlight || seg.highlight,
          });
          if (run) out.push(run);
        }
      }
      continue;
    }

    if (tok.type === 'strong') {
      const t = tok as Tokens.Strong;
      out.push(...inlineTokensToRuns(docx, t.tokens, { ...style, bold: true }));
      continue;
    }

    if (tok.type === 'em') {
      const t = tok as Tokens.Em;
      out.push(...inlineTokensToRuns(docx, t.tokens, { ...style, italics: true }));
      continue;
    }

    if (tok.type === 'del') {
      const t = tok as Tokens.Del;
      out.push(...inlineTokensToRuns(docx, t.tokens, { ...style, strike: true }));
      continue;
    }

    if (tok.type === 'codespan') {
      const t = tok as Tokens.Codespan;
      const run = makeTextRun(docx, decodeBasicEntities(t.text), { ...style, code: true });
      if (run) out.push(run);
      continue;
    }

    if (tok.type === 'br') {
      out.push(new docx.TextRun({ break: 1 }));
      continue;
    }

    if (tok.type === 'escape') {
      const t = tok as Tokens.Escape;
      const run = makeTextRun(docx, t.text, style);
      if (run) out.push(run);
      continue;
    }

    if (tok.type === 'html') {
      const raw = (tok as Tokens.HTML).raw.toLowerCase();
      if (raw === '<u>') {
        style = { ...style, underline: true };
      } else if (raw === '</u>') {
        style = { ...style, underline: false };
      } else if (raw === '<mark>' || raw.startsWith('<mark ')) {
        style = { ...style, highlight: true };
      } else if (raw === '</mark>') {
        style = { ...style, highlight: false };
      } else if (/^<br\s*\/?>$/.test(raw)) {
        out.push(new docx.TextRun({ break: 1 }));
      }
      continue;
    }

    if (tok.type === 'link') {
      const t = tok as Tokens.Link;
      const linkRuns = inlineTokensToRuns(docx, t.tokens, style)
        .filter((n): n is InstanceType<DocxModule['TextRun']> => !(n instanceof docx.ExternalHyperlink));
      const finalRuns =
        linkRuns.length > 0
          ? linkRuns.map(
              () =>
                new docx.TextRun({
                  text: decodeBasicEntities(t.text),
                  color: '2563EB',
                  underline: { type: docx.UnderlineType.SINGLE },
                  bold: style.bold || undefined,
                  italics: style.italics || undefined,
                  strike: style.strike || undefined,
                  highlight: style.highlight ? 'yellow' : undefined,
                }),
            )
          : [
              new docx.TextRun({
                text: decodeBasicEntities(t.text || t.href),
                color: '2563EB',
                underline: { type: docx.UnderlineType.SINGLE },
              }),
            ];
      if (/^https?:\/\//i.test(t.href) || /^mailto:/i.test(t.href)) {
        out.push(
          new docx.ExternalHyperlink({
            link: t.href,
            children: finalRuns.slice(0, 1),
          }),
        );
      } else {
        out.push(...finalRuns);
      }
      continue;
    }

    if (tok.type === 'image') {
      const t = tok as Tokens.Image;
      const run = makeTextRun(docx, `[이미지: ${t.text || t.href}]`, { ...style, italics: true });
      if (run) out.push(run);
      continue;
    }

    if ('raw' in tok && typeof tok.raw === 'string') {
      const run = makeTextRun(docx, decodeBasicEntities(tok.raw), style);
      if (run) out.push(run);
    }
  }

  return out;
}

function headingLevelForDepth(docx: DocxModule, depth: number) {
  switch (depth) {
    case 1:
      return docx.HeadingLevel.HEADING_1;
    case 2:
      return docx.HeadingLevel.HEADING_2;
    case 3:
      return docx.HeadingLevel.HEADING_3;
    case 4:
      return docx.HeadingLevel.HEADING_4;
    case 5:
      return docx.HeadingLevel.HEADING_5;
    default:
      return docx.HeadingLevel.HEADING_6;
  }
}

function parseRawInline(docx: DocxModule, text: string, style: InlineStyleState = {}): InlineNode[] {
  const inlineTokens = marked.Lexer.lexInline(text, { gfm: true });
  return inlineTokensToRuns(docx, inlineTokens, style);
}

function blockTokensToDocx(
  docx: DocxModule,
  tokens: Token[],
  opts?: { quote?: boolean; listDepth?: number },
): Array<InstanceType<DocxModule['Paragraph']> | InstanceType<DocxModule['Table']>> {
  const children: Array<InstanceType<DocxModule['Paragraph']> | InstanceType<DocxModule['Table']>> = [];
  const inQuote = Boolean(opts?.quote);
  const listDepth = opts?.listDepth ?? 0;

  for (const tok of tokens) {
    if (tok.type === 'space') continue;

    if (tok.type === 'heading') {
      const t = tok as Tokens.Heading;
      children.push(
        new docx.Paragraph({
          heading: headingLevelForDepth(docx, t.depth),
          spacing: { before: t.depth === 1 ? 260 : 200, after: 100 },
          children: inlineTokensToRuns(docx, t.tokens, {}),
        }),
      );
      continue;
    }

    if (tok.type === 'paragraph') {
      const t = tok as Tokens.Paragraph;
      children.push(
        new docx.Paragraph({
          spacing: { after: 120, line: 300 },
          indent: inQuote ? { left: 360 } : undefined,
          border: inQuote
            ? { left: { style: docx.BorderStyle.SINGLE, size: 14, color: '2563EB', space: 10 } }
            : undefined,
          children: inlineTokensToRuns(docx, t.tokens, inQuote ? { italics: false } : {}),
        }),
      );
      continue;
    }

    if (tok.type === 'code') {
      const t = tok as Tokens.Code;
      const lines = t.text.split(/\r?\n/);
      for (const line of lines) {
        children.push(
          new docx.Paragraph({
            spacing: { before: 0, after: 0, line: 260 },
            shading: { type: docx.ShadingType.CLEAR, color: 'auto', fill: 'F3F4F6' },
            indent: { left: 200, right: 200 },
            children: [
              new docx.TextRun({
                text: line || ' ',
                font: 'Consolas',
                size: 19,
                color: '1F2937',
              }),
            ],
          }),
        );
      }
      children.push(new docx.Paragraph({ spacing: { after: 80 }, children: [] }));
      continue;
    }

    if (tok.type === 'blockquote') {
      const t = tok as Tokens.Blockquote;
      children.push(...blockTokensToDocx(docx, t.tokens, { quote: true, listDepth }));
      continue;
    }

    if (tok.type === 'list') {
      const t = tok as Tokens.List;
      const startNum = typeof t.start === 'number' ? t.start : 1;
      t.items.forEach((item, idx) => {
        const prefix = item.task
          ? item.checked
            ? '☑ '
            : '☐ '
          : t.ordered
            ? `${startNum + idx}. `
            : '• ';

        const textParts: Token[] = [];
        const nestedBlocks: Token[] = [];
        for (const child of item.tokens) {
          if (child.type === 'list') {
            nestedBlocks.push(child);
          } else if (child.type === 'text' || child.type === 'paragraph') {
            const inner = 'tokens' in child && child.tokens ? child.tokens : [child];
            textParts.push(...inner);
          } else if (child.type !== 'space') {
            nestedBlocks.push(child);
          }
        }

        const itemRuns = [
          new docx.TextRun({ text: prefix, bold: t.ordered || undefined }),
          ...inlineTokensToRuns(docx, textParts, {}),
        ];
        children.push(
          new docx.Paragraph({
            spacing: { after: 60, line: 290 },
            indent: { left: 360 + listDepth * 280, hanging: 180 },
            children: itemRuns,
          }),
        );

        if (nestedBlocks.length > 0) {
          children.push(...blockTokensToDocx(docx, nestedBlocks, { quote: inQuote, listDepth: listDepth + 1 }));
        }
      });
      continue;
    }

    if (tok.type === 'table') {
      const t = tok as Tokens.Table;
      const cellBorder = { style: docx.BorderStyle.SINGLE, size: 4, color: 'CBD5E1' };
      const borders = {
        top: cellBorder,
        bottom: cellBorder,
        left: cellBorder,
        right: cellBorder,
      };
      const headerRow = new docx.TableRow({
        tableHeader: true,
        children: t.header.map(
          (cell) =>
            new docx.TableCell({
              borders,
              shading: { type: docx.ShadingType.CLEAR, color: 'auto', fill: 'EEF2FF' },
              margins: { top: 80, bottom: 80, left: 110, right: 110 },
              children: [
                new docx.Paragraph({
                  children: inlineTokensToRuns(docx, cell.tokens, { bold: true }),
                }),
              ],
            }),
        ),
      });
      const bodyRows = t.rows.map(
        (row) =>
          new docx.TableRow({
            children: row.map(
              (cell) =>
                new docx.TableCell({
                  borders,
                  margins: { top: 70, bottom: 70, left: 110, right: 110 },
                  children: [
                    new docx.Paragraph({
                      children: inlineTokensToRuns(docx, cell.tokens, {}),
                    }),
                  ],
                }),
            ),
          }),
      );
      children.push(
        new docx.Table({
          width: { size: 100, type: docx.WidthType.PERCENTAGE },
          rows: [headerRow, ...bodyRows],
        }),
      );
      children.push(new docx.Paragraph({ spacing: { after: 100 }, children: [] }));
      continue;
    }

    if (tok.type === 'hr') {
      children.push(
        new docx.Paragraph({
          spacing: { before: 120, after: 120 },
          border: { bottom: { style: docx.BorderStyle.SINGLE, size: 6, color: 'CBD5E1', space: 4 } },
          children: [],
        }),
      );
      continue;
    }

    if (tok.type === 'text' && 'text' in tok) {
      children.push(
        new docx.Paragraph({
          spacing: { after: 120 },
          children: parseRawInline(docx, (tok as Tokens.Text).text),
        }),
      );
    }
  }

  return children;
}

/**
 * Converts Markdown (stripping YAML frontmatter) into a valid Word (.docx) binary.
 * Lazily imports `docx` so initial app startup stays lightweight.
 */
export async function exportMarkdownToDocxBytes(markdown: string, title?: string): Promise<Uint8Array> {
  const docx = await import('docx');
  const { body } = parseFrontmatter(markdown);
  const tokens = marked.lexer(body, { gfm: true, breaks: true });
  const children = blockTokensToDocx(docx, tokens);
  const doc = new docx.Document({
    title: title ?? 'Maru Note Document',
    creator: 'Maru Note (ARA Soft)',
    sections: [
      {
        children: children.length > 0 ? children : [new docx.Paragraph({ children: [] })],
      },
    ],
  });
  const arrayBuffer = await docx.Packer.toArrayBuffer(doc);
  return new Uint8Array(arrayBuffer);
}

/* ==================== DOCX -> Markdown Import ==================== */

function getXmlAttr(el: Element, localName: string): string | null {
  for (let i = 0; i < el.attributes.length; i += 1) {
    const attr = el.attributes[i];
    if (attr.localName === localName || attr.name === localName) {
      return attr.value;
    }
  }
  return null;
}

function getDirectChildren(parent: Element, localName: string): Element[] {
  const out: Element[] = [];
  for (let i = 0; i < parent.childNodes.length; i += 1) {
    const node = parent.childNodes[i];
    if (node.nodeType === 1 && (node as Element).localName === localName) {
      out.push(node as Element);
    }
  }
  return out;
}

function getDirectChild(parent: Element, localName: string): Element | null {
  for (let i = 0; i < parent.childNodes.length; i += 1) {
    const node = parent.childNodes[i];
    if (node.nodeType === 1 && (node as Element).localName === localName) {
      return node as Element;
    }
  }
  return null;
}

function isTogglePropOn(rPr: Element, tagName: string): boolean {
  const el = getDirectChild(rPr, tagName);
  if (!el) return false;
  const val = getXmlAttr(el, 'val');
  if (val === null) return true;
  const lower = val.toLowerCase();
  return lower !== '0' && lower !== 'false' && lower !== 'none' && lower !== 'off';
}

function isMonospaceFont(rPr: Element): boolean {
  const fonts = getDirectChild(rPr, 'rFonts');
  if (!fonts) return false;
  const family = [
    getXmlAttr(fonts, 'ascii'),
    getXmlAttr(fonts, 'hAnsi'),
    getXmlAttr(fonts, 'cs'),
  ]
    .filter(Boolean)
    .join(' ');
  return /consolas|courier|mono|menlo|fira\s*code|jetbrains/i.test(family);
}

function formatRunMarkdown(text: string, rPr: Element | null, ignoreUnderline = false): string {
  if (!text) return '';
  if (!rPr) return text;

  const isCode = isMonospaceFont(rPr) && !text.includes('\n');
  const isBold = isTogglePropOn(rPr, 'b');
  const isItalic = isTogglePropOn(rPr, 'i');
  const isStrike = isTogglePropOn(rPr, 'strike') || isTogglePropOn(rPr, 'dstrike');
  const isUnderline = !ignoreUnderline && isTogglePropOn(rPr, 'u');
  const isHighlight = isTogglePropOn(rPr, 'highlight');

  if (!isCode && !isBold && !isItalic && !isStrike && !isUnderline && !isHighlight) {
    return text;
  }

  const m = text.match(/^(\s*)([\s\S]*?)(\s*)$/);
  if (!m || !m[2]) return text;
  let core = m[2];

  if (isCode) {
    core = `\`${core}\``;
  } else {
    if (isHighlight) core = `==${core}==`;
    if (isUnderline) core = `<u>${core}</u>`;
    if (isStrike) core = `~~${core}~~`;
    if (isItalic) core = `*${core}*`;
    if (isBold) core = `**${core}**`;
  }
  return `${m[1]}${core}${m[3]}`;
}

function extractRunMarkdown(runEl: Element, ignoreUnderline = false): string {
  const rPr = getDirectChild(runEl, 'rPr');
  let raw = '';
  for (let i = 0; i < runEl.childNodes.length; i += 1) {
    const child = runEl.childNodes[i];
    if (child.nodeType !== 1) continue;
    const el = child as Element;
    if (el.localName === 't') {
      raw += el.textContent ?? '';
    } else if (el.localName === 'tab') {
      raw += '\t';
    } else if (el.localName === 'br' || el.localName === 'cr') {
      raw += '  \n';
    }
  }
  return formatRunMarkdown(raw, rPr, ignoreUnderline);
}

function extractParagraphContent(pEl: Element, relsMap: Map<string, string>): string {
  let out = '';
  for (let i = 0; i < pEl.childNodes.length; i += 1) {
    const node = pEl.childNodes[i];
    if (node.nodeType !== 1) continue;
    const el = node as Element;
    if (el.localName === 'r') {
      out += extractRunMarkdown(el);
    } else if (el.localName === 'hyperlink') {
      const rId = getXmlAttr(el, 'id');
      const target = rId ? relsMap.get(rId) : undefined;
      const label = getDirectChildren(el, 'r')
        .map((r) => extractRunMarkdown(r, Boolean(target)))
        .join('');
      if (target && label.trim()) {
        out += `[${label}](${target})`;
      } else {
        out += label;
      }
    } else if (el.localName === 'ins') {
      out += getDirectChildren(el, 'r').map((r) => extractRunMarkdown(r)).join('');
    }
  }
  return out;
}

function parseRelsMap(xmlText: string | null): Map<string, string> {
  const map = new Map<string, string>();
  if (!xmlText) return map;
  const doc = new DOMParser().parseFromString(xmlText, 'application/xml');
  const rels = Array.from(doc.getElementsByTagName('*')).filter((el) => el.localName === 'Relationship');
  for (const rel of rels) {
    const id = getXmlAttr(rel, 'Id');
    const target = getXmlAttr(rel, 'Target');
    if (id && target) map.set(id, target);
  }
  return map;
}

function parseNumberingFormats(xmlText: string | null): Map<string, string> {
  const formats = new Map<string, string>();
  if (!xmlText) return formats;
  const doc = new DOMParser().parseFromString(xmlText, 'application/xml');
  const root = doc.documentElement;
  if (!root) return formats;

  const abstractMap = new Map<string, Map<string, string>>();
  for (const abs of getDirectChildren(root, 'abstractNum')) {
    const absId = getXmlAttr(abs, 'abstractNumId');
    if (!absId) continue;
    const lvlMap = new Map<string, string>();
    for (const lvl of getDirectChildren(abs, 'lvl')) {
      const ilvl = getXmlAttr(lvl, 'ilvl') ?? '0';
      const fmtEl = getDirectChild(lvl, 'numFmt');
      const fmt = fmtEl ? getXmlAttr(fmtEl, 'val') : null;
      if (fmt) lvlMap.set(ilvl, fmt);
    }
    abstractMap.set(absId, lvlMap);
  }

  for (const num of getDirectChildren(root, 'num')) {
    const numId = getXmlAttr(num, 'numId');
    const absRef = getDirectChild(num, 'abstractNumId');
    const absId = absRef ? getXmlAttr(absRef, 'val') : null;
    if (!numId || !absId) continue;
    const lvlMap = abstractMap.get(absId);
    if (!lvlMap) continue;
    for (const [ilvl, fmt] of lvlMap.entries()) {
      formats.set(`${numId}:${ilvl}`, fmt);
    }
  }
  return formats;
}

function isOrderedNumFmt(fmt: string | undefined): boolean {
  if (!fmt) return false;
  return /^(decimal|upperLetter|lowerLetter|upperRoman|lowerRoman)/i.test(fmt);
}

function paragraphToMarkdown(
  pEl: Element,
  relsMap: Map<string, string>,
  numFormats: Map<string, string>,
): string {
  const content = extractParagraphContent(pEl, relsMap);
  const pPr = getDirectChild(pEl, 'pPr');
  if (!pPr) return content;

  const pStyle = getDirectChild(pPr, 'pStyle');
  const styleVal = (pStyle ? getXmlAttr(pStyle, 'val') : null) ?? '';
  const styleLower = styleVal.toLowerCase().replace(/\s+/g, '');

  if (styleLower === 'title') {
    return content.trim() ? `# ${content.trim()}` : '';
  }
  const headingMatch = styleLower.match(/^heading([1-6])$/);
  if (headingMatch) {
    const hashes = '#'.repeat(Number(headingMatch[1]));
    return content.trim() ? `${hashes} ${content.trim()}` : '';
  }
  if (styleLower === 'quote' || styleLower === 'intensequote') {
    return content.trim() ? `> ${content.trim().replace(/\n/g, '\n> ')}` : '';
  }

  const numPr = getDirectChild(pPr, 'numPr');
  if (numPr) {
    const numIdEl = getDirectChild(numPr, 'numId');
    const ilvlEl = getDirectChild(numPr, 'ilvl');
    const numId = numIdEl ? getXmlAttr(numIdEl, 'val') : null;
    const ilvl = Math.max(0, Number((ilvlEl ? getXmlAttr(ilvlEl, 'val') : '0') ?? '0'));
    if (numId && numId !== '0') {
      const fmt = numFormats.get(`${numId}:${ilvl}`);
      const indent = '  '.repeat(ilvl);
      const marker = isOrderedNumFmt(fmt) ? '1. ' : '- ';
      return `${indent}${marker}${content.trim()}`;
    }
  }

  if (/^•\s+/.test(content)) {
    return content.replace(/^•\s+/, '- ');
  }

  return content;
}

function stripOuterBold(cell: string): string {
  const m = cell.match(/^\*\*([\s\S]+?)\*\*$/);
  return m && !m[1].includes('**') ? m[1] : cell;
}

function tableToMarkdown(
  tblEl: Element,
  relsMap: Map<string, string>,
  numFormats: Map<string, string>,
): string {
  const rows = getDirectChildren(tblEl, 'tr');
  if (rows.length === 0) return '';
  const matrix: string[][] = rows.map((tr) =>
    getDirectChildren(tr, 'tc').map((tc) =>
      getDirectChildren(tc, 'p')
        .map((p) => paragraphToMarkdown(p, relsMap, numFormats).replace(/\s*\\?\n\s*/g, ' ').trim())
        .filter(Boolean)
        .join(' ')
        .replace(/\|/g, '\\|'),
    ),
  );
  const colCount = Math.max(...matrix.map((r) => r.length), 0);
  if (colCount === 0) return '';
  const padRow = (row: string[]) => {
    const padded = [...row];
    while (padded.length < colCount) padded.push('');
    return `| ${padded.join(' | ')} |`;
  };
  const header = matrix[0].map(stripOuterBold);
  const sep = `| ${Array.from({ length: colCount }, () => '---').join(' | ')} |`;
  const lines = [padRow(header), sep, ...matrix.slice(1).map(padRow)];
  return lines.join('\n');
}

/**
 * Parses a Word (.docx) binary in the browser and converts its body content to Markdown.
 * Lazily imports `fflate` for offline ZIP decompression.
 */
export async function importDocxBytesToMarkdown(bytes: Uint8Array, filename?: string): Promise<string> {
  const { unzipSync } = await import('fflate');
  let files: Record<string, Uint8Array>;
  try {
    files = unzipSync(bytes);
  } catch {
    throw new Error('Word(.docx) 파일의 압축을 풀 수 없습니다.');
  }

  const decoder = new TextDecoder('utf-8');
  const getXml = (path: string): string | null => {
    const direct = files[path];
    if (direct) return decoder.decode(direct);
    const targetLower = path.toLowerCase();
    for (const key of Object.keys(files)) {
      if (key.toLowerCase() === targetLower) return decoder.decode(files[key]);
    }
    return null;
  };

  const docXml = getXml('word/document.xml');
  if (!docXml) {
    throw new Error('유효한 Word(.docx) 문서가 아닙니다. (word/document.xml 없음)');
  }

  const relsMap = parseRelsMap(getXml('word/_rels/document.xml.rels'));
  const numFormats = parseNumberingFormats(getXml('word/numbering.xml'));

  const dom = new DOMParser().parseFromString(docXml, 'application/xml');
  const bodyEl = Array.from(dom.getElementsByTagName('*')).find((el) => el.localName === 'body');
  if (!bodyEl) {
    const stem = (filename ?? 'document').replace(/\.docx$/i, '');
    return `# ${stem}\n`;
  }

  const blocks: string[] = [];
  for (let i = 0; i < bodyEl.childNodes.length; i += 1) {
    const node = bodyEl.childNodes[i];
    if (node.nodeType !== 1) continue;
    const el = node as Element;
    if (el.localName === 'p') {
      const md = paragraphToMarkdown(el, relsMap, numFormats);
      blocks.push(md);
    } else if (el.localName === 'tbl') {
      const md = tableToMarkdown(el, relsMap, numFormats);
      if (md) blocks.push(md);
    }
  }

  const stem = (filename ?? 'document').replace(/\.docx$/i, '');
  const joined = blocks
    .join('\n\n')
    .replace(/(^|\n)((?:(?:\s*[-*] |\s*\d+\. ).*(?:\n|$))+)\n+(?=(?:\s*[-*] |\s*\d+\. ))/g, '$1$2')
    .replace(/\n{3,}/g, '\n\n')
    .trim();

  return joined ? `${joined}\n` : `# ${stem}\n`;
}
