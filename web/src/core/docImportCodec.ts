/**
 * Offline converters for PowerPoint (.pptx), HTML (.html/.htm), and CSV/TSV files to Markdown,
 * plus encoding-aware byte decoding (UTF-8 / UTF-16 BOM / EUC-KR fallback for Korean files).
 */

function stripExt(filename: string | undefined, fallback: string): string {
  if (!filename) return fallback;
  const idx = filename.lastIndexOf('.');
  return idx > 0 ? filename.slice(0, idx) : filename;
}

function escapeTableCell(value: string): string {
  return (value ?? '')
    .trim()
    .replace(/\s*\r?\n\s*/g, '<br>')
    .replace(/\|/g, '\\|');
}

function wrapInline(text: string, left: string, right: string): string {
  if (!text) return '';
  const leadLen = text.length - text.trimStart().length;
  const trailLen = text.length - text.trimEnd().length;
  const end = text.length - trailLen;
  const core = text.slice(leadLen, end);
  if (!core) return text;
  return `${text.slice(0, leadLen)}${left}${core}${right}${text.slice(end)}`;
}

/**
 * Decodes raw file bytes with BOM detection (UTF-8, UTF-16 LE/BE) and Korean EUC-KR fallback.
 */
export function decodeUploadedTextBytes(bytes: Uint8Array): string {
  if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
    return new TextDecoder('utf-8').decode(bytes.subarray(3));
  }
  if (bytes.length >= 2 && bytes[0] === 0xff && bytes[1] === 0xfe) {
    return new TextDecoder('utf-16le').decode(bytes.subarray(2));
  }
  if (bytes.length >= 2 && bytes[0] === 0xfe && bytes[1] === 0xff) {
    return new TextDecoder('utf-16be').decode(bytes.subarray(2));
  }
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    try {
      return new TextDecoder('euc-kr').decode(bytes);
    } catch {
      return new TextDecoder('utf-8').decode(bytes);
    }
  }
}

// ---------------------------------------------------------------------------
// PowerPoint (.pptx) -> Markdown (lazy fflate + DOMParser)
// ---------------------------------------------------------------------------

const PPTX_SKIP_PH = new Set(['sldnum', 'ftr', 'dt', 'hdr']);

function xmlChildren(el: Element, localName: string): Element[] {
  const out: Element[] = [];
  for (let i = 0; i < el.childNodes.length; i += 1) {
    const n = el.childNodes[i];
    if (n.nodeType === 1 && (n as Element).localName === localName) {
      out.push(n as Element);
    }
  }
  return out;
}

function xmlChild(el: Element, localName: string): Element | null {
  for (let i = 0; i < el.childNodes.length; i += 1) {
    const n = el.childNodes[i];
    if (n.nodeType === 1 && (n as Element).localName === localName) {
      return n as Element;
    }
  }
  return null;
}

function xmlAttr(el: Element, localName: string): string | null {
  const direct = el.getAttribute(localName);
  if (direct !== null) return direct;
  for (let i = 0; i < el.attributes.length; i += 1) {
    const attr = el.attributes[i];
    if (attr.localName === localName) return attr.value;
  }
  return null;
}

function xmlNamespacedAttr(el: Element, localName: string): string | null {
  for (let i = 0; i < el.attributes.length; i += 1) {
    const attr = el.attributes[i];
    if (attr.prefix && attr.localName === localName) return attr.value;
  }
  return xmlAttr(el, localName);
}

function normalizePosixPath(baseDir: string, target: string): string {
  const cleaned = target.replace(/\\/g, '/').trim();
  const raw = cleaned.startsWith('/') ? cleaned.slice(1) : `${baseDir}/${cleaned}`;
  const parts: string[] = [];
  for (const seg of raw.split('/')) {
    if (!seg || seg === '.') continue;
    if (seg === '..') {
      parts.pop();
    } else {
      parts.push(seg);
    }
  }
  return parts.join('/');
}

function parseRelsXml(
  relsXml: string | null,
  baseDir: string,
): { targets: Map<string, string>; notesPath: string | null } {
  const targets = new Map<string, string>();
  let notesPath: string | null = null;
  if (!relsXml) return { targets, notesPath };

  const dom = new DOMParser().parseFromString(relsXml, 'application/xml');
  const rels = Array.from(dom.getElementsByTagName('*')).filter((el) => el.localName === 'Relationship');
  for (const rel of rels) {
    const id = xmlAttr(rel, 'Id') ?? '';
    const target = (xmlAttr(rel, 'Target') ?? '').trim();
    const relType = (xmlAttr(rel, 'Type') ?? '').trim();
    const targetMode = (xmlAttr(rel, 'TargetMode') ?? '').trim().toLowerCase();
    if (!id || !target) continue;
    if (targetMode === 'external' || /^[a-zA-Z][a-zA-Z0-9+.\-]*:/.test(target)) {
      targets.set(id, target);
    } else {
      const norm = normalizePosixPath(baseDir, target);
      targets.set(id, norm);
      if (relType.endsWith('/notesSlide') && !notesPath) {
        notesPath = norm;
      }
    }
  }
  return { targets, notesPath };
}

function pptxPlaceholderType(spEl: Element): string {
  const nvSpPr = xmlChild(spEl, 'nvSpPr');
  if (!nvSpPr) return '';
  const nvPr = xmlChild(nvSpPr, 'nvPr');
  if (!nvPr) return '';
  const ph = xmlChild(nvPr, 'ph');
  if (!ph) return '';
  return (xmlAttr(ph, 'type') ?? 'body').trim().toLowerCase();
}

function pptxRunToMd(runEl: Element, hlinkMap: Map<string, string>, isHeading: boolean): string {
  const tEl = xmlChild(runEl, 't');
  const txt = tEl?.textContent ?? '';
  if (!txt) return '';
  const rPr = xmlChild(runEl, 'rPr');
  let href = '';
  let rendered = txt;

  if (rPr) {
    const hlink = xmlChild(rPr, 'hlinkClick');
    if (hlink) {
      const rid = xmlNamespacedAttr(hlink, 'id');
      if (rid && hlinkMap.has(rid)) {
        const cand = hlinkMap.get(rid) ?? '';
        if (/^(https?:|mailto:)/i.test(cand)) {
          href = cand;
        }
      }
    }
    const italic = xmlAttr(rPr, 'i') === '1' || xmlAttr(rPr, 'i') === 'true';
    const bold = xmlAttr(rPr, 'b') === '1' || xmlAttr(rPr, 'b') === 'true';
    const strikeVal = (xmlAttr(rPr, 'strike') ?? '').toLowerCase();
    const strike = strikeVal !== '' && strikeVal !== 'nostrike';
    const uVal = (xmlAttr(rPr, 'u') ?? '').toLowerCase();
    const underline = uVal !== '' && uVal !== 'none';

    if (italic) rendered = wrapInline(rendered, '*', '*');
    if (bold && !isHeading) rendered = wrapInline(rendered, '**', '**');
    if (strike) rendered = wrapInline(rendered, '~~', '~~');
    if (underline && !href) rendered = wrapInline(rendered, '<u>', '</u>');
  }
  if (href) {
    return `[${rendered.trim() || href}](${href})`;
  }
  return rendered;
}

function pptxParagraphToMd(
  pEl: Element,
  hlinkMap: Map<string, string>,
  isHeading: boolean,
  allowBodyBulletDefault: boolean,
): { md: string; plain: string } {
  const parts: string[] = [];
  const plainParts: string[] = [];
  for (let i = 0; i < pEl.childNodes.length; i += 1) {
    const n = pEl.childNodes[i];
    if (n.nodeType !== 1) continue;
    const el = n as Element;
    if (el.localName === 'r' || el.localName === 'fld') {
      const tEl = xmlChild(el, 't');
      if (tEl?.textContent) plainParts.push(tEl.textContent);
      parts.push(pptxRunToMd(el, hlinkMap, isHeading));
    } else if (el.localName === 'br') {
      plainParts.push('\n');
      parts.push('  \n');
    }
  }
  const plain = plainParts.join('').trim();
  const inline = parts.join('').trim();
  if (!inline) return { md: '', plain: '' };
  if (isHeading) return { md: inline, plain };

  const pPr = xmlChild(pEl, 'pPr');
  let lvl = 0;
  let prefix = '';
  if (pPr) {
    const lvlRaw = Number(xmlAttr(pPr, 'lvl') ?? '0');
    if (Number.isFinite(lvlRaw) && lvlRaw > 0) lvl = Math.min(6, Math.floor(lvlRaw));
    const indent = '  '.repeat(lvl);
    if (xmlChild(pPr, 'buNone')) {
      prefix = indent;
    } else if (xmlChild(pPr, 'buAutoNum')) {
      prefix = `${indent}1. `;
    } else if (xmlChild(pPr, 'buChar') || xmlChild(pPr, 'buBlip') || lvl > 0) {
      prefix = `${indent}- `;
    } else if (allowBodyBulletDefault) {
      prefix = `${indent}- `;
    }
  } else if (allowBodyBulletDefault) {
    prefix = '- ';
  }
  return { md: `${prefix}${inline}`, plain };
}

function pptxTableToMd(tblEl: Element, hlinkMap: Map<string, string>): string {
  const matrix: string[][] = [];
  let maxCols = 0;
  for (const tr of xmlChildren(tblEl, 'tr')) {
    const rowVals: string[] = [];
    for (const tc of xmlChildren(tr, 'tc')) {
      const txBody = xmlChild(tc, 'txBody');
      const cellLines: string[] = [];
      if (txBody) {
        for (const pEl of xmlChildren(txBody, 'p')) {
          const { md } = pptxParagraphToMd(pEl, hlinkMap, false, false);
          if (md) cellLines.push(md);
        }
      }
      rowVals.push(escapeTableCell(cellLines.join('\n')));
    }
    if (rowVals.length > 0) {
      maxCols = Math.max(maxCols, rowVals.length);
      matrix.push(rowVals);
    }
  }
  if (matrix.length === 0 || maxCols === 0) return '';
  const pad = (row: string[]) => {
    const next = [...row];
    while (next.length < maxCols) next.push('');
    return `| ${next.join(' | ')} |`;
  };
  return [pad(matrix[0]), `| ${Array.from({ length: maxCols }, () => '---').join(' | ')} |`, ...matrix.slice(1).map(pad)].join('\n');
}

function walkPptxShapes(
  container: Element,
  hlinkMap: Map<string, string>,
  titles: string[],
  subtitles: string[],
  blocks: string[],
  counts: { tables: number },
): void {
  for (let i = 0; i < container.childNodes.length; i += 1) {
    const n = container.childNodes[i];
    if (n.nodeType !== 1) continue;
    const child = n as Element;
    if (child.localName === 'grpSp') {
      walkPptxShapes(child, hlinkMap, titles, subtitles, blocks, counts);
    } else if (child.localName === 'sp') {
      const phType = pptxPlaceholderType(child);
      if (PPTX_SKIP_PH.has(phType)) continue;
      const txBody = xmlChild(child, 'txBody');
      if (!txBody) continue;
      if (phType === 'title' || phType === 'ctrtitle') {
        const tParts: string[] = [];
        for (const pEl of xmlChildren(txBody, 'p')) {
          const { plain } = pptxParagraphToMd(pEl, hlinkMap, true, false);
          if (plain) tParts.push(plain.replace(/\s*\n\s*/g, ' '));
        }
        if (tParts.length > 0) titles.push(tParts.join(' ').trim());
      } else if (phType === 'subtitle') {
        for (const pEl of xmlChildren(txBody, 'p')) {
          const { md } = pptxParagraphToMd(pEl, hlinkMap, true, false);
          if (md) subtitles.push(md);
        }
      } else {
        const isBody = phType === 'body';
        const lines: string[] = [];
        for (const pEl of xmlChildren(txBody, 'p')) {
          const { md } = pptxParagraphToMd(pEl, hlinkMap, false, isBody);
          if (md) lines.push(md);
        }
        if (lines.length > 0) blocks.push(lines.join('\n'));
      }
    } else if (child.localName === 'graphicFrame') {
      const tbls = Array.from(child.getElementsByTagName('*')).filter((el) => el.localName === 'tbl');
      for (const tbl of tbls) {
        const md = pptxTableToMd(tbl, hlinkMap);
        if (md) {
          blocks.push(md);
          counts.tables += 1;
        }
      }
    }
  }
}

/**
 * Parses a PowerPoint (.pptx) binary offline using lazily loaded `fflate` and converts slides to Markdown.
 */
export async function importPptxBytesToMarkdown(
  bytes: Uint8Array,
  filename?: string,
): Promise<{ markdown: string; summary: string }> {
  const { unzipSync } = await import('fflate');
  let files: Record<string, Uint8Array>;
  try {
    files = unzipSync(bytes);
  } catch {
    throw new Error('PowerPoint(.pptx) 파일의 압축을 풀 수 없습니다.');
  }

  const decoder = new TextDecoder('utf-8');
  const keysCi = new Map<string, string>();
  for (const key of Object.keys(files)) {
    keysCi.set(key.toLowerCase(), key);
  }
  const getXml = (path: string): string | null => {
    const actual = keysCi.get(path.toLowerCase());
    return actual ? decoder.decode(files[actual]) : null;
  };

  // Resolve slide ordering via presentation.xml
  let slidePaths: string[] = [];
  const presXml = getXml('ppt/presentation.xml');
  if (presXml) {
    const { targets: presRels } = parseRelsXml(getXml('ppt/_rels/presentation.xml.rels'), 'ppt');
    const presDom = new DOMParser().parseFromString(presXml, 'application/xml');
    const sldIds = Array.from(presDom.getElementsByTagName('*')).filter((el) => el.localName === 'sldId');
    for (const sld of sldIds) {
      const rId = xmlNamespacedAttr(sld, 'id');
      const target = rId ? presRels.get(rId) : undefined;
      if (target && keysCi.has(target.toLowerCase())) {
        slidePaths.push(keysCi.get(target.toLowerCase())!);
      }
    }
  }
  if (slidePaths.length === 0) {
    slidePaths = Object.keys(files)
      .map((name) => {
        const m = name.match(/^ppt\/slides\/slide(\d+)\.xml$/i);
        return m ? { idx: Number(m[1]), name } : null;
      })
      .filter((it): it is { idx: number; name: string } => it !== null)
      .sort((a, b) => a.idx - b.idx)
      .map((it) => it.name);
  }
  if (slidePaths.length === 0) {
    throw new Error('슬라이드를 찾을 수 없는 PowerPoint(.pptx) 파일입니다.');
  }

  const slideSections: string[] = [];
  const counts = { tables: 0, notes: 0 };

  for (let i = 0; i < slidePaths.length; i += 1) {
    const sPath = slidePaths[i];
    const sXml = getXml(sPath);
    if (!sXml) continue;
    const slash = sPath.lastIndexOf('/');
    const sDir = slash >= 0 ? sPath.slice(0, slash) : 'ppt/slides';
    const base = slash >= 0 ? sPath.slice(slash + 1) : sPath;
    const { targets: hlinkMap, notesPath } = parseRelsXml(getXml(`${sDir}/_rels/${base}.rels`), sDir);

    const dom = new DOMParser().parseFromString(sXml, 'application/xml');
    const spTree = Array.from(dom.getElementsByTagName('*')).find((el) => el.localName === 'spTree');
    const titles: string[] = [];
    const subtitles: string[] = [];
    const blocks: string[] = [];
    if (spTree) {
      walkPptxShapes(spTree, hlinkMap, titles, subtitles, blocks, counts);
    }

    const header = titles[0] ? `## 슬라이드 ${i + 1} — ${titles[0]}` : `## 슬라이드 ${i + 1}`;
    const parts = [header, ...titles.slice(1).map((t) => `### ${t}`), ...subtitles.map((s) => `### ${s}`), ...blocks];

    if (notesPath) {
      const notesXml = getXml(notesPath);
      if (notesXml) {
        const nDom = new DOMParser().parseFromString(notesXml, 'application/xml');
        const noteLines: string[] = [];
        const sps = Array.from(nDom.getElementsByTagName('*')).filter((el) => el.localName === 'sp');
        for (const sp of sps) {
          const ph = pptxPlaceholderType(sp);
          if (ph === 'sldnum' || ph === 'sldimg' || ph === 'hdr' || ph === 'ftr' || ph === 'dt') continue;
          const tx = xmlChild(sp, 'txBody');
          if (!tx) continue;
          for (const pEl of xmlChildren(tx, 'p')) {
            const { plain } = pptxParagraphToMd(pEl, new Map(), true, false);
            if (plain) noteLines.push(...plain.split('\n'));
          }
        }
        if (noteLines.length > 0) {
          const quoted = noteLines.map((ln) => (ln ? `> ${ln}` : '>')).join('\n');
          parts.push(`> **발표자 노트**\n${quoted}`);
          counts.notes += 1;
        }
      }
    }

    slideSections.push(parts.join('\n\n'));
  }

  const stem = stripExt(filename, 'presentation');
  const markdown = `# ${stem}\n\n${slideSections.join('\n\n---\n\n')}\n`;
  let summary = `슬라이드 ${slidePaths.length}장`;
  if (counts.tables > 0) summary += `, 표 ${counts.tables}개`;
  if (counts.notes > 0) summary += `, 발표자 노트 ${counts.notes}개`;
  return { markdown, summary };
}

// ---------------------------------------------------------------------------
// HTML (.html / .htm) -> Markdown
// ---------------------------------------------------------------------------

function htmlInlineToMd(node: Node): string {
  if (node.nodeType === 3) {
    return (node.textContent ?? '').replace(/[ \t]*\r?\n[ \t]*/g, ' ');
  }
  if (node.nodeType !== 1) return '';
  const el = node as Element;
  const tag = el.tagName.toLowerCase();
  if (tag === 'br') return '  \n';
  if (tag === 'img') {
    const src = (el.getAttribute('src') ?? '').trim();
    const alt = el.getAttribute('alt') ?? '';
    return src ? `![${alt}](${src})` : '';
  }
  const inner = Array.from(el.childNodes).map(htmlInlineToMd).join('');
  if (tag === 'strong' || tag === 'b') return wrapInline(inner, '**', '**');
  if (tag === 'em' || tag === 'i') return wrapInline(inner, '*', '*');
  if (tag === 'del' || tag === 's' || tag === 'strike') return wrapInline(inner, '~~', '~~');
  if (tag === 'u') return wrapInline(inner, '<u>', '</u>');
  if (tag === 'mark') return wrapInline(inner, '==', '==');
  if (tag === 'code') {
    const txt = el.textContent ?? '';
    return txt.includes('`') ? `\`\` ${txt} \`\`` : `\`${txt}\``;
  }
  if (tag === 'a') {
    const href = (el.getAttribute('href') ?? '').trim();
    const label = inner.trim() || href;
    return href ? `[${label}](${href})` : label;
  }
  return inner;
}

function htmlListToMd(listEl: Element, depth = 0): string {
  const isOrdered = listEl.tagName.toLowerCase() === 'ol';
  const indent = '  '.repeat(depth);
  const lines: string[] = [];
  let idx = 0;

  for (const child of Array.from(listEl.children)) {
    if (child.tagName.toLowerCase() !== 'li') continue;
    idx += 1;
    const inlineParts: string[] = [];
    const sublists: Element[] = [];
    let chkPrefix = '';

    for (const liCh of Array.from(child.childNodes)) {
      if (liCh.nodeType === 1) {
        const el = liCh as Element;
        const t = el.tagName.toLowerCase();
        if (t === 'ul' || t === 'ol') {
          sublists.push(el);
        } else if (t === 'input' && (el.getAttribute('type') ?? '').toLowerCase() === 'checkbox') {
          chkPrefix = el.hasAttribute('checked') ? '[x] ' : '[ ] ';
        } else if (t === 'p') {
          for (const pCh of Array.from(el.childNodes)) {
            if (pCh.nodeType === 1) {
              const pel = pCh as Element;
              const pt = pel.tagName.toLowerCase();
              if (pt === 'ul' || pt === 'ol') {
                sublists.push(pel);
              } else if (pt === 'input' && (pel.getAttribute('type') ?? '').toLowerCase() === 'checkbox' && !chkPrefix) {
                chkPrefix = pel.hasAttribute('checked') ? '[x] ' : '[ ] ';
              } else {
                inlineParts.push(htmlInlineToMd(pCh));
              }
            } else {
              inlineParts.push(htmlInlineToMd(pCh));
            }
          }
        } else {
          inlineParts.push(htmlInlineToMd(liCh));
        }
      } else {
        inlineParts.push(htmlInlineToMd(liCh));
      }
    }

    const bullet = chkPrefix ? `- ${chkPrefix}` : isOrdered ? `${idx}. ` : '- ';
    lines.push(`${indent}${bullet}${inlineParts.join('').trim()}`.trimEnd());
    for (const sub of sublists) {
      const subMd = htmlListToMd(sub, depth + 1);
      if (subMd) lines.push(subMd);
    }
  }
  return lines.join('\n');
}

function htmlBlocksToSections(container: Node): string[] {
  const sections: string[] = [];
  for (const child of Array.from(container.childNodes)) {
    if (child.nodeType === 3) {
      const txt = (child.textContent ?? '').replace(/\s+/g, ' ').trim();
      if (txt) sections.push(txt);
      continue;
    }
    if (child.nodeType !== 1) continue;
    const el = child as Element;
    const tag = el.tagName.toLowerCase();
    if (tag === 'script' || tag === 'style' || tag === 'noscript' || tag === 'head' || tag === 'svg') continue;
    if (/^h[1-6]$/.test(tag)) {
      const lvl = Number(tag[1]);
      const txt = Array.from(el.childNodes).map(htmlInlineToMd).join('').trim();
      if (txt) sections.push(`${'#'.repeat(lvl)} ${txt}`);
    } else if (tag === 'p') {
      const txt = Array.from(el.childNodes).map(htmlInlineToMd).join('').trim();
      if (txt) sections.push(txt);
    } else if (tag === 'hr') {
      sections.push('---');
    } else if (tag === 'pre') {
      const codeEl = el.querySelector('code');
      let lang = '';
      if (codeEl) {
        for (const cls of Array.from(codeEl.classList)) {
          if (cls.startsWith('language-')) {
            lang = cls.slice('language-'.length);
            break;
          }
        }
      }
      const codeText = (codeEl ? codeEl.textContent : el.textContent) ?? '';
      sections.push(`\`\`\`${lang}\n${codeText.replace(/\n$/, '')}\n\`\`\``);
    } else if (tag === 'blockquote') {
      const sub = htmlBlocksToSections(el);
      if (sub.length > 0) {
        const lines: string[] = [];
        for (const blk of sub) {
          for (const ln of blk.split('\n')) {
            lines.push(ln ? `> ${ln}` : '>');
          }
        }
        sections.push(lines.join('\n'));
      }
    } else if (tag === 'ul' || tag === 'ol') {
      const lMd = htmlListToMd(el);
      if (lMd) sections.push(lMd);
    } else if (tag === 'table') {
      const matrix: string[][] = [];
      let maxCols = 0;
      for (const tr of Array.from(el.querySelectorAll('tr'))) {
        const cells = Array.from(tr.children).filter((c) => {
          const ct = c.tagName.toLowerCase();
          return ct === 'th' || ct === 'td';
        });
        if (cells.length === 0) continue;
        const vals = cells.map((cell) => escapeTableCell(Array.from(cell.childNodes).map(htmlInlineToMd).join('')));
        maxCols = Math.max(maxCols, vals.length);
        matrix.push(vals);
      }
      if (matrix.length > 0 && maxCols > 0) {
        const pad = (row: string[]) => {
          const next = [...row];
          while (next.length < maxCols) next.push('');
          return `| ${next.join(' | ')} |`;
        };
        sections.push(
          [pad(matrix[0]), `| ${Array.from({ length: maxCols }, () => '---').join(' | ')} |`, ...matrix.slice(1).map(pad)].join('\n'),
        );
      }
    } else {
      sections.push(...htmlBlocksToSections(el));
    }
  }
  return sections;
}

export function importHtmlToMarkdown(
  htmlText: string,
  filename?: string,
): { markdown: string; summary: string } {
  const dom = new DOMParser().parseFromString(htmlText, 'text/html');
  const root = dom.body ?? dom.documentElement;
  const sections = htmlBlocksToSections(root).filter((s) => s.trim().length > 0);
  const stem = stripExt(filename, 'document');
  const markdown = sections.length > 0 ? `${sections.join('\n\n')}\n` : `# ${stem}\n`;
  return { markdown, summary: `HTML 블록 ${sections.length}개` };
}

// ---------------------------------------------------------------------------
// CSV / TSV -> Markdown Table (RFC-4180 compliant)
// ---------------------------------------------------------------------------

function detectCsvDelimiter(text: string): string {
  const sampleLines = text.split(/\r?\n/).slice(0, 10).filter((l) => l.trim().length > 0);
  if (sampleLines.length === 0) return ',';
  const candidates = [',', ';', '\t', '|'];
  let best = ',';
  let bestScore = -1;
  for (const delim of candidates) {
    let total = 0;
    let firstCount = -1;
    let consistent = true;
    for (const line of sampleLines) {
      let inQuote = false;
      let count = 0;
      for (let i = 0; i < line.length; i += 1) {
        const ch = line[i];
        if (ch === '"') {
          if (inQuote && line[i + 1] === '"') {
            i += 1;
          } else {
            inQuote = !inQuote;
          }
        } else if (ch === delim && !inQuote) {
          count += 1;
        }
      }
      total += count;
      if (firstCount < 0) firstCount = count;
      else if (count !== firstCount) consistent = false;
    }
    if (total === 0) continue;
    const score = total * (consistent ? 2 : 1);
    if (score > bestScore) {
      bestScore = score;
      best = delim;
    }
  }
  return best;
}

function parseDelimitedRows(text: string, delimiter: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = '';
  let inQuotes = false;

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        field += ch;
      }
      continue;
    }
    if (ch === '"' && field.length === 0) {
      inQuotes = true;
    } else if (ch === delimiter) {
      row.push(field);
      field = '';
    } else if (ch === '\r') {
      row.push(field);
      field = '';
      if (row.some((c) => c.trim().length > 0)) rows.push(row);
      row = [];
      if (text[i + 1] === '\n') i += 1;
    } else if (ch === '\n') {
      row.push(field);
      field = '';
      if (row.some((c) => c.trim().length > 0)) rows.push(row);
      row = [];
    } else {
      field += ch;
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field);
    if (row.some((c) => c.trim().length > 0)) rows.push(row);
  }
  return rows;
}

export function importDelimitedTextToMarkdown(
  rawText: string,
  filename: string,
): { markdown: string; summary: string } {
  const norm = rawText.replace(/^\uFEFF/, '');
  const isTsv = filename.toLowerCase().endsWith('.tsv');
  const delimiter = isTsv ? '\t' : detectCsvDelimiter(norm);
  const rows = parseDelimitedRows(norm, delimiter);
  const stem = stripExt(filename, 'table');
  if (rows.length === 0) {
    return { markdown: `# ${stem}\n\n_(빈 표 파일)_\n`, summary: '0행' };
  }
  const maxCols = Math.max(...rows.map((r) => r.length), 0);
  const normRows = rows.map((r) => {
    const padded = r.map(escapeTableCell);
    while (padded.length < maxCols) padded.push('');
    return padded;
  });
  const lines = [
    `# ${stem}`,
    '',
    `| ${normRows[0].join(' | ')} |`,
    `| ${Array.from({ length: maxCols }, () => '---').join(' | ')} |`,
    ...normRows.slice(1).map((r) => `| ${r.join(' | ')} |`),
  ];
  return { markdown: `${lines.join('\n')}\n`, summary: `${normRows.length}행 × ${maxCols}열` };
}
