import { exportMarkdownToDocxBytes } from './docxCodec';
import { DOCX_MIME } from './fileTypes';
import { markdownToPlainText, renderMarkdownHtml } from './markdown';
import type { ThemeName } from './types';

function escapeHtml(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function getExportColors(theme: ThemeName) {
  if (theme === 'dark') {
    return { bg: '#1E2026', fg: '#E6EDF3', muted: '#8B949E', border: '#2D313B', codeBg: '#15171C', accent: '#60A5FA', markBg: '#854D0E', markFg: '#FEF9C3' };
  }
  if (theme === 'sepia') {
    return { bg: '#FBF5E9', fg: '#3B2F23', muted: '#7A6A58', border: '#DDD0BA', codeBg: '#F2E9D8', accent: '#B45309', markBg: '#FDE047', markFg: '#3B2F23' };
  }
  return { bg: '#FFFFFF', fg: '#1F2328', muted: '#656D76', border: '#E5E3DC', codeBg: '#F3F4F6', accent: '#2563EB', markBg: '#FEF08A', markFg: '#1F2328' };
}

export function buildStandaloneHtml(title: string, markdown: string, theme: ThemeName): string {
  const c = getExportColors(theme);
  const body = renderMarkdownHtml(markdown);
  return `<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>
  body { margin: 0; padding: 36px 24px; background: ${c.bg}; color: ${c.fg}; font-family: 'Noto Sans KR', -apple-system, BlinkMacSystemFont, sans-serif; line-height: 1.72; }
  main { max-width: 820px; margin: 0 auto; }
  h1, h2, h3 { line-height: 1.3; margin-top: 1.5em; }
  h1, h2 { border-bottom: 1px solid ${c.border}; padding-bottom: 0.25em; }
  a { color: ${c.accent}; }
  pre, code { background: ${c.codeBg}; border-radius: 6px; font-family: 'JetBrains Mono', ui-monospace, monospace; }
  pre { padding: 14px 16px; overflow-x: auto; }
  code { padding: 0.15em 0.38em; font-size: 0.92em; }
  pre code { padding: 0; background: transparent; }
  blockquote { margin: 1em 0; padding: 8px 16px; border-left: 3px solid ${c.accent}; color: ${c.muted}; }
  table { border-collapse: collapse; width: 100%; margin: 1em 0; }
  th, td { border: 1px solid ${c.border}; padding: 8px 10px; text-align: left; }
  mark { background: ${c.markBg}; color: ${c.markFg}; padding: 0 3px; border-radius: 3px; }
  .code-copy-btn { display: none; }
</style>
</head>
<body><main>${body}</main></body>
</html>`;
}

export function downloadBlob(filename: string, content: string | Uint8Array, mimeType: string): void {
  const part: BlobPart = typeof content === 'string' ? content : content.slice().buffer;
  const blob = new Blob([part], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export function exportDocument(
  format: 'md' | 'txt' | 'html' | 'pdf',
  filename: string,
  content: string,
  theme: ThemeName,
): void {
  const stem = filename.replace(/\.[^.]+$/, '') || 'document';
  if (format === 'pdf') {
    window.print();
    return;
  }
  if (format === 'md') {
    downloadBlob(`${stem}.md`, content, 'text/markdown; charset=utf-8');
    return;
  }
  if (format === 'txt') {
    downloadBlob(`${stem}.txt`, markdownToPlainText(content), 'text/plain; charset=utf-8');
    return;
  }
  downloadBlob(`${stem}.html`, buildStandaloneHtml(stem, content, theme), 'text/html; charset=utf-8');
}

export async function exportDocxFile(filename: string, markdown: string): Promise<void> {
  const stem = filename.replace(/\.[^.]+$/, '') || 'document';
  const bytes = await exportMarkdownToDocxBytes(markdown, stem);
  downloadBlob(`${stem}.docx`, bytes, DOCX_MIME);
}
