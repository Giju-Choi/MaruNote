import type { DocKind } from './types';

const MARKDOWN_EXTS = new Set(['.md', '.markdown', '.mdown', '.mdx']);
const PDF_EXTS = new Set(['.pdf']);
const DOCX_EXTS = new Set(['.docx']);
export const DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const CODE_EXTS = new Set([
  '.sql',
  '.py',
  '.bat',
  '.cmd',
  '.json',
  '.yaml',
  '.yml',
  '.xml',
  '.csv',
  '.txt',
  '.log',
  '.ini',
]);

export const SUPPORTED_EXTENSIONS = new Set([...MARKDOWN_EXTS, ...PDF_EXTS, ...DOCX_EXTS, ...CODE_EXTS]);

export const FILE_ACCEPT_ATTR = Array.from(SUPPORTED_EXTENSIONS).join(',');

export function getExtension(filename: string): string {
  const dot = filename.lastIndexOf('.');
  if (dot < 0) return '';
  return filename.slice(dot).toLowerCase();
}

export function isDocxFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  return DOCX_EXTS.has(ext) || mimeType === DOCX_MIME;
}

export function classifyFileKind(filename: string, mimeType = ''): DocKind {
  const ext = getExtension(filename);
  if (PDF_EXTS.has(ext) || mimeType === 'application/pdf') return 'pdf';
  if (MARKDOWN_EXTS.has(ext) || mimeType === 'text/markdown') return 'markdown';
  return 'code';
}

export function isSupportedFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  if (SUPPORTED_EXTENSIONS.has(ext)) return true;
  if (
    mimeType === 'application/pdf' ||
    mimeType === DOCX_MIME ||
    mimeType === 'application/json' ||
    mimeType === 'text/markdown' ||
    mimeType === 'text/plain'
  ) {
    return true;
  }
  return false;
}

export function getFileBadge(filename: string): { label: string; color: string } {
  const ext = getExtension(filename);
  switch (ext) {
    case '.md':
    case '.markdown':
    case '.mdown':
      return { label: 'MD', color: '#2563EB' };
    case '.mdx':
      return { label: 'MDX', color: '#4F46E5' };
    case '.pdf':
      return { label: 'PDF', color: '#DC2626' };
    case '.docx':
      return { label: 'DOCX', color: '#2563EB' };
    case '.sql':
      return { label: 'SQL', color: '#7C3AED' };
    case '.py':
      return { label: 'PY', color: '#0284C7' };
    case '.bat':
    case '.cmd':
      return { label: 'BAT', color: '#475569' };
    case '.json':
      return { label: 'JSON', color: '#D97706' };
    case '.yaml':
    case '.yml':
      return { label: 'YML', color: '#0D9488' };
    case '.csv':
      return { label: 'CSV', color: '#16A34A' };
    case '.xml':
      return { label: 'XML', color: '#EA580C' };
    default:
      return { label: 'TXT', color: '#64748B' };
  }
}

export function getMimeTypeForFilename(filename: string): string {
  const ext = getExtension(filename);
  if (MARKDOWN_EXTS.has(ext)) return 'text/markdown; charset=utf-8';
  if (ext === '.pdf') return 'application/pdf';
  if (ext === '.docx') return DOCX_MIME;
  if (ext === '.json') return 'application/json; charset=utf-8';
  if (ext === '.csv') return 'text/csv; charset=utf-8';
  return 'text/plain; charset=utf-8';
}
