/**
 * Pure DOM walker converting WYSIWYG contenteditable HTML back to clean GFM Markdown.
 * Works identically in browser DOM and jsdom unit tests.
 */

const BLOCK_TAGS = new Set([
  'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
  'P', 'DIV', 'PRE', 'BLOCKQUOTE', 'UL', 'OL', 'TABLE', 'HR',
]);

function isSkippedElement(el: Element): boolean {
  const tag = el.tagName;
  if (tag === 'BUTTON' || tag === 'SCRIPT' || tag === 'STYLE') return true;
  if (el.classList.contains('code-copy-btn')) return true;
  return false;
}

function escapeTableCell(text: string): string {
  return text.replace(/\|/g, '\\|').replace(/\r?\n/g, '<br>').trim();
}

function wrapInlineMarker(content: string, open: string, close: string): string {
  if (!content) return '';
  const lead = content.match(/^\s*/)?.[0] ?? '';
  const trail = content.match(/\s*$/)?.[0] ?? '';
  const core = content.slice(lead.length, content.length - trail.length);
  if (!core) return content;
  return `${lead}${open}${core}${close}${trail}`;
}

function serializeInline(node: Node): string {
  if (node.nodeType === 3) {
    // Text node: normalize NBSP to regular space
    return (node.nodeValue ?? '').replace(/\u00a0/g, ' ');
  }
  if (node.nodeType !== 1) return '';
  const el = node as HTMLElement;
  if (isSkippedElement(el)) return '';

  const tag = el.tagName;
  if (tag === 'INPUT') return '';
  if (tag === 'BR') return '\n';

  if (tag === 'IMG') {
    const alt = el.getAttribute('alt') ?? '';
    const src = el.getAttribute('src') ?? '';
    return src ? `![${alt}](${src})` : '';
  }

  if (tag === 'CODE') {
    const text = (el.textContent ?? '').replace(/\u00a0/g, ' ');
    if (!text) return '';
    const delim = text.includes('`') ? '``' : '`';
    const pad = delim.length === 2 && (text.startsWith('`') || text.endsWith('`')) ? ' ' : '';
    return `${delim}${pad}${text}${pad}${delim}`;
  }

  const inner = Array.from(el.childNodes).map(serializeInline).join('');

  if (tag === 'A') {
    const href = el.getAttribute('href') ?? '';
    const label = inner.trim() || href;
    return href ? `[${label}](${href})` : label;
  }

  if (tag === 'STRONG' || tag === 'B') return wrapInlineMarker(inner, '**', '**');
  if (tag === 'EM' || tag === 'I') return wrapInlineMarker(inner, '*', '*');
  if (tag === 'DEL' || tag === 'S' || tag === 'STRIKE') return wrapInlineMarker(inner, '~~', '~~');
  if (tag === 'U') return wrapInlineMarker(inner, '<u>', '</u>');
  if (tag === 'MARK' || el.classList.contains('maru-mark')) return wrapInlineMarker(inner, '==', '==');

  if (tag === 'SPAN') {
    let out = inner;
    const style = el.style;
    if (style) {
      const fw = style.fontWeight;
      if (fw === 'bold' || fw === 'bolder' || Number(fw) >= 600) {
        out = wrapInlineMarker(out, '**', '**');
      }
      if (style.fontStyle === 'italic') {
        out = wrapInlineMarker(out, '*', '*');
      }
      const td = style.textDecorationLine || style.textDecoration || '';
      if (td.includes('line-through')) {
        out = wrapInlineMarker(out, '~~', '~~');
      }
      if (td.includes('underline')) {
        out = wrapInlineMarker(out, '<u>', '</u>');
      }
    }
    return out;
  }

  return inner;
}

function stripTrailingSingleNewline(text: string): string {
  return text.replace(/\n$/, '');
}

function serializeInlineChildren(el: HTMLElement): string {
  const raw = Array.from(el.childNodes).map(serializeInline).join('');
  return stripTrailingSingleNewline(raw).replace(/[ \t]+\n/g, '\n').replace(/[ \t]+$/, '');
}

function serializeList(listEl: HTMLElement, ordered: boolean, depth: number): string {
  const indent = '  '.repeat(depth);
  const lines: string[] = [];
  let index = 1;

  for (const child of Array.from(listEl.children)) {
    if (child.tagName !== 'LI') continue;
    const li = child as HTMLElement;
    const checkbox = Array.from(li.children).find(
      (c) => c.tagName === 'INPUT' && (c as HTMLInputElement).type === 'checkbox',
    ) as HTMLInputElement | undefined
      ?? li.querySelector(':scope > p > input[type="checkbox"]') as HTMLInputElement | null
      ?? (li.classList.contains('task-list-item')
        ? li.querySelector('input[type="checkbox"]') as HTMLInputElement | null
        : null);

    let marker: string;
    if (checkbox) {
      const checked = checkbox.checked || checkbox.hasAttribute('checked');
      marker = checked ? '- [x] ' : '- [ ] ';
    } else if (ordered) {
      marker = `${index}. `;
      index += 1;
    } else {
      marker = '- ';
    }

    const inlineParts: string[] = [];
    const nestedBlocks: string[] = [];

    for (const node of Array.from(li.childNodes)) {
      if (node.nodeType === 1) {
        const el = node as HTMLElement;
        if (el === checkbox || isSkippedElement(el)) continue;
        if (el.tagName === 'UL') {
          nestedBlocks.push(serializeList(el, false, depth + 1));
          continue;
        }
        if (el.tagName === 'OL') {
          nestedBlocks.push(serializeList(el, true, depth + 1));
          continue;
        }
        if (el.tagName === 'P' || el.tagName === 'DIV') {
          const text = serializeInlineChildren(el).trim();
          if (text) inlineParts.push(text);
          continue;
        }
      }
      inlineParts.push(serializeInline(node));
    }

    const itemText = stripTrailingSingleNewline(inlineParts.join(''))
      .replace(/^\s+/, '')
      .replace(/[ \t]+$/, '');
    lines.push(`${indent}${marker}${itemText}`);
    for (const nested of nestedBlocks) {
      if (nested) lines.push(nested);
    }
  }

  return lines.join('\n');
}

function serializeTable(tableEl: HTMLElement): string {
  const rows: HTMLElement[] = [];
  const thead = tableEl.querySelector('thead');
  if (thead) {
    thead.querySelectorAll(':scope > tr').forEach((tr) => rows.push(tr as HTMLElement));
  }
  const tbodies = tableEl.querySelectorAll(':scope > tbody');
  if (tbodies.length > 0) {
    tbodies.forEach((tb) => {
      tb.querySelectorAll(':scope > tr').forEach((tr) => rows.push(tr as HTMLElement));
    });
  } else {
    tableEl.querySelectorAll(':scope > tr').forEach((tr) => rows.push(tr as HTMLElement));
  }

  if (rows.length === 0) return '';

  const matrix = rows.map((tr) =>
    Array.from(tr.children)
      .filter((c) => c.tagName === 'TH' || c.tagName === 'TD')
      .map((c) => escapeTableCell(serializeInlineChildren(c as HTMLElement))),
  );
  const colCount = Math.max(...matrix.map((r) => r.length), 0);
  if (colCount === 0) return '';

  const padRow = (row: string[]) => {
    const padded = row.slice();
    while (padded.length < colCount) padded.push('');
    return `| ${padded.join(' | ')} |`;
  };

  const headerLine = padRow(matrix[0]);
  const sepLine = `| ${Array.from({ length: colCount }, () => '---').join(' | ')} |`;
  const bodyLines = matrix.slice(1).map(padRow);
  return [headerLine, sepLine, ...bodyLines].join('\n');
}

function serializePre(preEl: HTMLElement): string {
  const codeEl = preEl.querySelector('code');
  let lang = '';
  if (codeEl) {
    const cls = codeEl.className || '';
    const m = cls.match(/language-([A-Za-z0-9_+-]+)/);
    if (m) lang = m[1];
  }
  const raw = (codeEl ?? preEl).textContent ?? '';
  const body = raw.replace(/\r\n/g, '\n').replace(/\n$/, '');
  const fence = body.includes('```') ? '````' : '```';
  return `${fence}${lang}\n${body}\n${fence}`;
}

function serializeBlocks(container: HTMLElement): string[] {
  const blocks: string[] = [];
  let inlineBuffer: string[] = [];

  const flushInline = () => {
    if (inlineBuffer.length === 0) return;
    const text = stripTrailingSingleNewline(inlineBuffer.join('')).trim();
    inlineBuffer = [];
    if (text) blocks.push(text);
  };

  for (const node of Array.from(container.childNodes)) {
    if (node.nodeType === 3) {
      const val = (node.nodeValue ?? '').replace(/\u00a0/g, ' ');
      if (val.trim() || inlineBuffer.length > 0) inlineBuffer.push(val);
      continue;
    }
    if (node.nodeType !== 1) continue;
    const el = node as HTMLElement;
    if (isSkippedElement(el)) continue;

    const tag = el.tagName;
    if (el.classList.contains('code-block-wrap')) {
      flushInline();
      const pre = el.querySelector('pre');
      if (pre) blocks.push(serializePre(pre as HTMLElement));
      continue;
    }

    if (!BLOCK_TAGS.has(tag)) {
      inlineBuffer.push(serializeInline(el));
      continue;
    }

    flushInline();

    if (/^H[1-6]$/.test(tag)) {
      const level = Number(tag[1]);
      const text = serializeInlineChildren(el).replace(/\n+/g, ' ').trim();
      blocks.push(`${'#'.repeat(level)} ${text}`.trimEnd());
      continue;
    }

    if (tag === 'HR') {
      blocks.push('---');
      continue;
    }

    if (tag === 'PRE') {
      blocks.push(serializePre(el));
      continue;
    }

    if (tag === 'BLOCKQUOTE') {
      const innerBlocks = serializeBlocks(el);
      const innerText = innerBlocks.join('\n\n');
      const quoted = innerText
        ? innerText
            .split('\n')
            .map((line) => (line ? `> ${line}` : '>'))
            .join('\n')
        : '>';
      blocks.push(quoted);
      continue;
    }

    if (tag === 'UL') {
      const md = serializeList(el, false, 0);
      if (md) blocks.push(md);
      continue;
    }

    if (tag === 'OL') {
      const md = serializeList(el, true, 0);
      if (md) blocks.push(md);
      continue;
    }

    if (tag === 'TABLE') {
      const md = serializeTable(el);
      if (md) blocks.push(md);
      continue;
    }

    if (tag === 'DIV') {
      const hasBlockChild = Array.from(el.children).some(
        (c) => BLOCK_TAGS.has(c.tagName) || c.classList.contains('code-block-wrap'),
      );
      if (hasBlockChild) {
        blocks.push(...serializeBlocks(el));
      } else {
        const text = serializeInlineChildren(el);
        blocks.push(text.trim() ? text : '');
      }
      continue;
    }

    // P
    const text = serializeInlineChildren(el);
    if (text.trim()) blocks.push(text);
  }

  flushInline();
  return blocks;
}

export function htmlToMarkdown(container: HTMLElement): string {
  const blocks = serializeBlocks(container);
  const joined = blocks
    .join('\n\n')
    .replace(/\r\n/g, '\n')
    .replace(/[ \t]+$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  return joined ? `${joined}\n` : '';
}
