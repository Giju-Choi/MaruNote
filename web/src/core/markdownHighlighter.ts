import { highlightCodeHtml } from './codeHighlighter';

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Splits syntax-highlighted HTML across newline boundaries while keeping every
 * line's `<span ...>` tags balanced (safe for multiline SQL comments & Python strings).
 */
export function splitHighlightedHtmlByLines(html: string): string[] {
  const rawLines = html.split('\n');
  const out: string[] = [];
  let openTags: string[] = [];

  for (const rawLine of rawLines) {
    const prefix = openTags.join('');
    const nextOpen = [...openTags];
    const tagRe = /<\/?span(?:\s+[^>]*)?>/g;
    for (const m of rawLine.matchAll(tagRe)) {
      const tag = m[0];
      if (tag.startsWith('</')) {
        nextOpen.pop();
      } else {
        nextOpen.push(tag);
      }
    }
    const suffix = '</span>'.repeat(nextOpen.length);
    out.push(`${prefix}${rawLine}${suffix}`);
    openTags = nextOpen;
  }
  return out;
}

function wrapLines(htmlLines: string[]): string {
  return htmlLines
    .map((lineHtml, i) => `<div class="hl-line" data-ln="${i + 1}">${lineHtml || '&#8203;'}</div>`)
    .join('');
}

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?(?:[0-9A-Fa-f]{2})?$/;

const INLINE_MD_RE =
  /(`[^`]*`|==(?=\S)(?:(?!==).)+(?<=\S)==|!?\[[^\]\n]*\]\([^)\n]+\)|\*\*[^*\n]+?\*\*|__[^_\n]+?__|~~[^~\n]+?~~|(?<!\*)\*(?!\s)[^*\n]+?(?<!\s)\*(?!\*)|(?<=^|[\s(\[{])#[A-Za-z0-9_\uAC00-\uD7A3][A-Za-z0-9_\-\uAC00-\uD7A3]*)/g;

function highlightMarkdownInline(rawLine: string): string {
  let out = '';
  let last = 0;

  for (const m of rawLine.matchAll(INLINE_MD_RE)) {
    const idx = m.index ?? 0;
    const tok = m[0];
    if (tok.startsWith('#') && HEX_COLOR_RE.test(tok)) {
      continue;
    }
    out += escapeHtml(rawLine.slice(last, idx));
    if (tok.startsWith('`')) {
      out += `<span class="tok-md-code">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('==') && tok.endsWith('==')) {
      out += `<span class="tok-md-mark">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('[') || tok.startsWith('![')) {
      out += `<span class="tok-md-link">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('**') || tok.startsWith('__')) {
      out += `<span class="tok-md-bold">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('~~')) {
      out += `<span class="tok-md-strike">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('*')) {
      out += `<span class="tok-md-italic">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('#')) {
      out += `<span class="tok-md-tag">${escapeHtml(tok)}</span>`;
    } else {
      out += escapeHtml(tok);
    }
    last = idx + tok.length;
  }
  out += escapeHtml(rawLine.slice(last));
  return out;
}

function langToDummyFilename(lang: string): string | null {
  const clean = lang.trim().toLowerCase();
  if (clean === 'sql') return 'snippet.sql';
  if (clean === 'py' || clean === 'python') return 'snippet.py';
  if (clean === 'json') return 'snippet.json';
  if (clean === 'bat' || clean === 'cmd' || clean === 'batch') return 'snippet.bat';
  return null;
}

function highlightMarkdownLines(normalized: string): string[] {
  const lines = normalized.split('\n');
  const out = new Array<string>(lines.length);

  let i = 0;

  // Frontmatter block only when starting on line 0
  if (lines[0] === '---') {
    let closeIdx = -1;
    for (let j = 1; j < lines.length; j += 1) {
      if (lines[j] === '---') {
        closeIdx = j;
        break;
      }
    }
    if (closeIdx > 0) {
      out[0] = `<span class="tok-md-fence">${escapeHtml(lines[0])}</span>`;
      for (let j = 1; j < closeIdx; j += 1) {
        const kv = lines[j].match(/^([A-Za-z0-9_-]+\s*:)(.*)$/);
        if (kv) {
          out[j] = `<span class="tok-md-frontmatter">${escapeHtml(kv[1])}</span><span class="tok-string">${escapeHtml(kv[2])}</span>`;
        } else {
          out[j] = `<span class="tok-md-frontmatter">${escapeHtml(lines[j])}</span>`;
        }
      }
      out[closeIdx] = `<span class="tok-md-fence">${escapeHtml(lines[closeIdx])}</span>`;
      i = closeIdx + 1;
    }
  }

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code blocks
    const fenceMatch = line.match(/^(\s*)(`{3,}|~{3,})(.*)$/);
    if (fenceMatch) {
      const fenceChar = fenceMatch[2][0];
      const fenceLen = fenceMatch[2].length;
      const langFile = langToDummyFilename(fenceMatch[3]);
      out[i] = `<span class="tok-md-fence">${escapeHtml(line)}</span>`;
      const startBody = i + 1;
      let endIdx = lines.length;
      for (let j = startBody; j < lines.length; j += 1) {
        const closeMatch = lines[j].match(/^\s*(`{3,}|~{3,})\s*$/);
        if (closeMatch && closeMatch[1][0] === fenceChar && closeMatch[1].length >= fenceLen) {
          endIdx = j;
          break;
        }
      }
      const bodyLines = lines.slice(startBody, endIdx);
      if (bodyLines.length > 0) {
        if (langFile) {
          const highlighted = splitHighlightedHtmlByLines(highlightCodeHtml(bodyLines.join('\n'), langFile));
          for (let k = 0; k < highlighted.length; k += 1) {
            out[startBody + k] = `<span class="tok-md-codeblock">${highlighted[k]}</span>`;
          }
        } else {
          for (let k = 0; k < bodyLines.length; k += 1) {
            out[startBody + k] = `<span class="tok-md-codeblock">${escapeHtml(bodyLines[k])}</span>`;
          }
        }
      }
      if (endIdx < lines.length) {
        out[endIdx] = `<span class="tok-md-fence">${escapeHtml(lines[endIdx])}</span>`;
        i = endIdx + 1;
      } else {
        i = lines.length;
      }
      continue;
    }

    // Horizontal rule
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      out[i] = `<span class="tok-md-punct">${escapeHtml(line)}</span>`;
      i += 1;
      continue;
    }

    // ATX Heading
    const headingMatch = line.match(/^(#{1,6}\s+)(.*)$/);
    if (headingMatch) {
      out[i] = `<span class="tok-md-punct">${escapeHtml(headingMatch[1])}</span><span class="tok-md-heading">${highlightMarkdownInline(headingMatch[2])}</span>`;
      i += 1;
      continue;
    }

    // Blockquote
    const quoteMatch = line.match(/^(\s*>+\s?)(.*)$/);
    if (quoteMatch) {
      out[i] = `<span class="tok-md-punct">${escapeHtml(quoteMatch[1])}</span><span class="tok-md-quote">${highlightMarkdownInline(quoteMatch[2])}</span>`;
      i += 1;
      continue;
    }

    // List item (with optional task checkbox)
    const listMatch = line.match(/^(\s*(?:[-*+]|\d+\.)\s+(?:\[[ xX]\]\s+)?)(.*)$/);
    if (listMatch) {
      out[i] = `<span class="tok-md-list">${escapeHtml(listMatch[1])}</span>${highlightMarkdownInline(listMatch[2])}`;
      i += 1;
      continue;
    }

    // GFM table row
    if (/^\s*\|.*\|\s*$/.test(line)) {
      const cells = line.split('|');
      out[i] = cells
        .map((cell, idx) => {
          const isSeparatorCell = /^\s*:?-+:?\s*$/.test(cell);
          const rendered = isSeparatorCell
            ? `<span class="tok-md-punct">${escapeHtml(cell)}</span>`
            : highlightMarkdownInline(cell);
          return idx < cells.length - 1 ? `${rendered}<span class="tok-md-punct">|</span>` : rendered;
        })
        .join('');
      i += 1;
      continue;
    }

    out[i] = highlightMarkdownInline(line);
    i += 1;
  }

  return out;
}

/**
 * Generates line-numbered, XSS-safe HTML lines for the raw editor syntax backdrop.
 */
export function highlightRawDocumentLines(
  text: string,
  filename: string,
  kind: 'markdown' | 'code',
): string {
  const normalized = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  if (kind === 'code') {
    const html = highlightCodeHtml(normalized, filename);
    return wrapLines(splitHighlightedHtmlByLines(html));
  }
  return wrapLines(highlightMarkdownLines(normalized));
}
