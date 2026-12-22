import DOMPurify from 'dompurify';
import { marked } from 'marked';
import type { DocumentStats, HeadingItem } from './types';

export interface ParsedFrontmatter {
  hasFrontmatter: boolean;
  rawHeader: string;
  body: string;
  tags: string[];
}

const FRONTMATTER_RE = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/;

export function normalizeTag(raw: string): string {
  return raw.trim().replace(/^#+/, '').replace(/\s+/g, '-');
}

function parseTagsValue(rawValue: string): string[] {
  const trimmed = rawValue.trim();
  if (!trimmed) return [];
  if (trimmed.startsWith('[') && trimmed.endsWith(']')) {
    return trimmed
      .slice(1, -1)
      .split(',')
      .map((s) => s.trim().replace(/^['"]|['"]$/g, ''))
      .map(normalizeTag)
      .filter(Boolean);
  }
  return trimmed
    .split(',')
    .map((s) => s.trim().replace(/^['"]|['"]$/g, ''))
    .map(normalizeTag)
    .filter(Boolean);
}

export function parseFrontmatter(markdown: string): ParsedFrontmatter {
  const match = markdown.match(FRONTMATTER_RE);
  if (!match) {
    return { hasFrontmatter: false, rawHeader: '', body: markdown, tags: [] };
  }
  const rawHeader = match[1];
  const body = markdown.slice(match[0].length);
  const lines = rawHeader.split(/\r?\n/);
  const tags: string[] = [];

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const m = line.match(/^tags\s*:\s*(.*)$/i);
    if (!m) continue;
    const inlineVal = m[1].trim();
    if (inlineVal) {
      tags.push(...parseTagsValue(inlineVal));
    } else {
      for (let j = i + 1; j < lines.length; j += 1) {
        const sub = lines[j];
        const listMatch = sub.match(/^\s*-\s+(.+)$/);
        if (!listMatch) break;
        const val = normalizeTag(listMatch[1].replace(/^['"]|['"]$/g, ''));
        if (val) tags.push(val);
        i = j;
      }
    }
    break;
  }

  return {
    hasFrontmatter: true,
    rawHeader,
    body,
    tags: Array.from(new Set(tags)),
  };
}

export function setFrontmatterTags(markdown: string, nextTags: string[]): string {
  const uniqueTags = Array.from(new Set(nextTags.map(normalizeTag).filter(Boolean)));
  const parsed = parseFrontmatter(markdown);
  const eol = markdown.includes('\r\n') ? '\r\n' : '\n';
  const tagsLine = `tags: [${uniqueTags.join(', ')}]`;

  if (!parsed.hasFrontmatter) {
    if (uniqueTags.length === 0) return markdown;
    return `---${eol}${tagsLine}${eol}---${eol}${markdown}`;
  }

  const lines = parsed.rawHeader.split(/\r?\n/);
  const kept: string[] = [];
  let replaced = false;

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (/^tags\s*:/i.test(line)) {
      replaced = true;
      if (uniqueTags.length > 0) kept.push(tagsLine);
      if (!line.split(':').slice(1).join(':').trim()) {
        while (i + 1 < lines.length && /^\s*-\s+/.test(lines[i + 1])) {
          i += 1;
        }
      }
      continue;
    }
    kept.push(line);
  }

  if (!replaced && uniqueTags.length > 0) {
    kept.push(tagsLine);
  }

  if (kept.filter((l) => l.trim()).length === 0) {
    return parsed.body;
  }
  return `---${eol}${kept.join(eol)}${eol}---${eol}${parsed.body}`;
}

export function extractInlineTags(markdown: string): string[] {
  const { body } = parseFrontmatter(markdown);
  const found = new Set<string>();
  const lines = body.split(/\r?\n/);
  let inFence = false;
  let fenceChar = '';

  for (const line of lines) {
    const fenceMatch = line.match(/^\s*(`{3,}|~{3,})/);
    if (fenceMatch) {
      const ch = fenceMatch[1][0];
      if (!inFence) {
        inFence = true;
        fenceChar = ch;
      } else if (ch === fenceChar) {
        inFence = false;
        fenceChar = '';
      }
      continue;
    }
    if (inFence) continue;
    // Strip inline code spans and heading prefixes
    const stripped = line.replace(/`[^`]*`/g, ' ').replace(/^\s*#{1,6}\s+/, '');
    const re = /(?:^|[\s,(])#([A-Za-z가-힣0-9][A-Za-z가-힣0-9_-]*)/g;
    for (const m of stripped.matchAll(re)) {
      const tag = normalizeTag(m[1]);
      // Skip pure hex colors like #ff00aa or #123
      if (/^[0-9a-fA-F]{3}$|^[0-9a-fA-F]{6}$/.test(tag) || /^\d+$/.test(tag)) continue;
      found.add(tag);
    }
  }
  return Array.from(found);
}

export function extractAllTags(markdown: string): string[] {
  const fm = parseFrontmatter(markdown).tags;
  const inline = extractInlineTags(markdown);
  return Array.from(new Set([...fm, ...inline]));
}

export function slugifyHeading(text: string): string {
  const cleaned = text
    .toLowerCase()
    .replace(/[`*_~]/g, '')
    .trim()
    .replace(/[^\p{L}\p{N}\s-]/gu, '')
    .replace(/\s+/g, '-');
  return cleaned || 'section';
}

export function extractHeadings(markdown: string): HeadingItem[] {
  const { body, hasFrontmatter, rawHeader } = parseFrontmatter(markdown);
  const offset = hasFrontmatter ? rawHeader.split(/\r?\n/).length + 2 : 0;
  const lines = body.split(/\r?\n/);
  const headings: HeadingItem[] = [];
  const counts = new Map<string, number>();
  let inFence = false;
  let fenceChar = '';

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const fenceMatch = line.match(/^\s*(`{3,}|~{3,})/);
    if (fenceMatch) {
      const ch = fenceMatch[1][0];
      if (!inFence) {
        inFence = true;
        fenceChar = ch;
      } else if (ch === fenceChar) {
        inFence = false;
        fenceChar = '';
      }
      continue;
    }
    if (inFence) continue;
    const hMatch = line.match(/^(#{1,6})\s+(.+?)\s*#*$/);
    if (!hMatch) continue;
    const level = hMatch[1].length;
    const text = hMatch[2].replace(/==([^=]+)==/g, '$1').trim();
    const base = slugifyHeading(text);
    const seen = counts.get(base) ?? 0;
    counts.set(base, seen + 1);
    const id = seen === 0 ? `h-${base}` : `h-${base}-${seen}`;
    headings.push({ id, level, text, line: i + offset });
  }
  return headings;
}

function preprocessHighlights(markdownBody: string): string {
  const lines = markdownBody.split(/\r?\n/);
  let inFence = false;
  let fenceChar = '';

  return lines
    .map((line) => {
      const fenceMatch = line.match(/^\s*(`{3,}|~{3,})/);
      if (fenceMatch) {
        const ch = fenceMatch[1][0];
        if (!inFence) {
          inFence = true;
          fenceChar = ch;
        } else if (ch === fenceChar) {
          inFence = false;
          fenceChar = '';
        }
        return line;
      }
      if (inFence) return line;
      // Preserve inline code spans while converting ==highlight== to <mark>
      return line
        .split(/(`[^`]*`)/g)
        .map((part, idx) =>
          idx % 2 === 1
            ? part
            : part.replace(/==(?=\S)(.+?)(?<=\S)==/g, '<mark class="maru-mark">$1</mark>'),
        )
        .join('');
    })
    .join('\n');
}

export function combineFrontmatterAndBody(originalMarkdown: string, bodyMarkdown: string): string {
  const parsed = parseFrontmatter(originalMarkdown);
  if (!parsed.hasFrontmatter) return bodyMarkdown;
  const eol = originalMarkdown.includes('\r\n') ? '\r\n' : '\n';
  const normalizedBody = bodyMarkdown.replace(/^\r?\n+/, '');
  const header = `---${eol}${parsed.rawHeader}${eol}---`;
  return normalizedBody ? `${header}${eol}${eol}${normalizedBody}` : `${header}${eol}`;
}

export function renderMarkdownHtml(
  markdown: string,
  options?: { forWysiwyg?: boolean },
): string {
  const forWysiwyg = Boolean(options?.forWysiwyg);
  const { body } = parseFrontmatter(markdown);
  const prepared = preprocessHighlights(body);
  const rawHtml = marked.parse(prepared, { gfm: true, breaks: true }) as string;

  const cleanHtml = DOMPurify.sanitize(rawHtml, {
    ADD_ATTR: ['class', 'data-task-index', 'data-copy-code', 'checked', 'disabled', 'type', 'id', 'target', 'rel'],
    ADD_TAGS: ['mark', 'input', 'button', 'u'],
  });

  const parser = new DOMParser();
  const doc = parser.parseFromString(cleanHtml, 'text/html');

  // Assign deterministic heading IDs matching extractHeadings()
  const counts = new Map<string, number>();
  doc.querySelectorAll('h1, h2, h3, h4, h5, h6').forEach((el) => {
    const base = slugifyHeading(el.textContent ?? '');
    const seen = counts.get(base) ?? 0;
    counts.set(base, seen + 1);
    el.id = seen === 0 ? `h-${base}` : `h-${base}-${seen}`;
  });

  // Enable interactive task checkboxes
  let taskIdx = 0;
  doc.querySelectorAll('input[type="checkbox"]').forEach((input) => {
    input.removeAttribute('disabled');
    input.setAttribute('data-task-index', String(taskIdx));
    input.classList.add('maru-task-check');
    const parentLi = input.closest('li');
    if (parentLi) parentLi.classList.add('task-list-item');
    const parentList = input.closest('ul, ol');
    if (parentList) parentList.classList.add('contains-task-list');
    taskIdx += 1;
  });

  // Add copy button wrapper to fenced code blocks only outside WYSIWYG
  if (!forWysiwyg) {
    doc.querySelectorAll('pre').forEach((pre) => {
      const wrapper = doc.createElement('div');
      wrapper.className = 'code-block-wrap';
      const copyBtn = doc.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'code-copy-btn';
      copyBtn.setAttribute('data-copy-code', '1');
      copyBtn.textContent = '복사';
      pre.parentNode?.insertBefore(wrapper, pre);
      wrapper.appendChild(copyBtn);
      wrapper.appendChild(pre);
    });
  }

  // Open external links safely in new tab
  doc.querySelectorAll('a[href]').forEach((a) => {
    const href = a.getAttribute('href') ?? '';
    if (/^https?:\/\//i.test(href)) {
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    }
  });

  if (forWysiwyg && !doc.body.innerHTML.trim()) {
    return '<p><br></p>';
  }

  return doc.body.innerHTML;
}

export function toggleTaskAtIndex(markdown: string, targetIndex: number): string {
  const lines = markdown.split(/\r?\n/);
  const eol = markdown.includes('\r\n') ? '\r\n' : '\n';
  let inFence = false;
  let fenceChar = '';
  let seen = 0;

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const fenceMatch = line.match(/^\s*(`{3,}|~{3,})/);
    if (fenceMatch) {
      const ch = fenceMatch[1][0];
      if (!inFence) {
        inFence = true;
        fenceChar = ch;
      } else if (ch === fenceChar) {
        inFence = false;
        fenceChar = '';
      }
      continue;
    }
    if (inFence) continue;
    const taskMatch = line.match(/^(\s*[-*+]\s+\[)([ xX])(\]\s.*)$/);
    if (!taskMatch) continue;
    if (seen === targetIndex) {
      const nextMark = taskMatch[2] === ' ' ? 'x' : ' ';
      lines[i] = `${taskMatch[1]}${nextMark}${taskMatch[3]}`;
      return lines.join(eol);
    }
    seen += 1;
  }
  return markdown;
}

export function stripInlineMarkdownFormatting(text: string): string {
  return text
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/__([^_]+)__/g, '$1')
    .replace(/~~([^~]+)~~/g, '$1')
    .replace(/==([^=]+)==/g, '$1')
    .replace(/<\/?u>/gi, '')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1');
}

export function markdownToPlainText(markdown: string): string {
  const { body } = parseFrontmatter(markdown);
  return body
    .replace(/^\s*```[^\n]*\n([\s\S]*?)^\s*```\s*$/gm, '$1')
    .replace(/^\s*#{1,6}\s+/gm, '')
    .replace(/^\s*>\s?/gm, '')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/==([^=]+)==/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/~~([^~]+)~~/g, '$1')
    .replace(/<\/?u>/gi, '')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .trim();
}

export function computeStats(text: string): DocumentStats {
  const normalized = text.replace(/\r\n/g, '\n');
  const chars = normalized.length;
  const charsNoSpaces = normalized.replace(/\s+/g, '').length;
  const words = normalized.trim() ? normalized.trim().split(/\s+/).length : 0;
  const lines = normalized.length === 0 ? 1 : normalized.split('\n').length;
  return { chars, charsNoSpaces, words, lines };
}
