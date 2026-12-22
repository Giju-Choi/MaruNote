import { stripInlineMarkdownFormatting } from '../core/markdown';

function replaceTextareaSelection(
  ta: HTMLTextAreaElement,
  replacement: string,
  selectStartOffset?: number,
  selectEndOffset?: number,
): void {
  ta.focus();
  const start = ta.selectionStart ?? 0;
  const end = ta.selectionEnd ?? start;
  ta.setRangeText(replacement, start, end, 'end');
  if (selectStartOffset !== undefined && selectEndOffset !== undefined) {
    ta.setSelectionRange(start + selectStartOffset, start + selectEndOffset);
  }
  ta.dispatchEvent(new Event('input', { bubbles: true }));
}

export function wrapSelection(
  ta: HTMLTextAreaElement,
  prefix: string,
  suffix = prefix,
  placeholder = '텍스트',
): void {
  const start = ta.selectionStart ?? 0;
  const end = ta.selectionEnd ?? start;
  const selected = ta.value.slice(start, end);
  const inner = selected || placeholder;
  if (selected.startsWith(prefix) && selected.endsWith(suffix) && selected.length >= prefix.length + suffix.length) {
    const unwrapped = selected.slice(prefix.length, selected.length - suffix.length);
    replaceTextareaSelection(ta, unwrapped, 0, unwrapped.length);
    return;
  }
  replaceTextareaSelection(ta, `${prefix}${inner}${suffix}`, prefix.length, prefix.length + inner.length);
}

export function prefixSelectedLines(ta: HTMLTextAreaElement, linePrefix: string): void {
  const start = ta.selectionStart ?? 0;
  const end = ta.selectionEnd ?? start;
  const lineStart = ta.value.lastIndexOf('\n', Math.max(0, start - 1)) + 1;
  const nextNl = ta.value.indexOf('\n', end);
  const lineEnd = nextNl === -1 ? ta.value.length : nextNl;
  const block = ta.value.slice(lineStart, lineEnd);
  const transformed = block
    .split('\n')
    .map((line, i) => {
      if (linePrefix === '1. ') {
        return `${i + 1}. ${line.replace(/^\d+\.\s+/, '')}`;
      }
      if (line.startsWith(linePrefix)) return line.slice(linePrefix.length);
      return `${linePrefix}${line.replace(/^(?:#{1,6}\s+|[-*+]\s+\[[ xX]\]\s+|[-*+]\s+|>\s+)/, '')}`;
    })
    .join('\n');
  ta.focus();
  ta.setRangeText(transformed, lineStart, lineEnd, 'end');
  ta.setSelectionRange(lineStart, lineStart + transformed.length);
  ta.dispatchEvent(new Event('input', { bubbles: true }));
}

export function insertBlockSnippet(ta: HTMLTextAreaElement, snippet: string): void {
  const start = ta.selectionStart ?? 0;
  const needsLeadingNl = start > 0 && ta.value[start - 1] !== '\n';
  replaceTextareaSelection(ta, `${needsLeadingNl ? '\n' : ''}${snippet}\n`);
}

export function clearSelectionFormatting(ta: HTMLTextAreaElement): void {
  const start = ta.selectionStart ?? 0;
  const end = ta.selectionEnd ?? start;
  if (start === end) return;
  const cleaned = stripInlineMarkdownFormatting(ta.value.slice(start, end));
  replaceTextareaSelection(ta, cleaned, 0, cleaned.length);
}
