import type { DocKind } from './types';

const MARKDOWN_EXTS = new Set(['.md', '.markdown', '.mdown', '.mdx']);
const PDF_EXTS = new Set(['.pdf']);
const DOCX_EXTS = new Set(['.docx']);
const PPTX_EXTS = new Set(['.pptx']);
const HTML_EXTS = new Set(['.html', '.htm']);
const TABLE_EXTS = new Set(['.csv', '.tsv']);

export const DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
export const PPTX_MIME = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';
export const HTML_MIME = 'text/html';
export const CSV_MIME = 'text/csv';
export const TSV_MIME = 'text/tab-separated-values';

const CODE_EXTS = new Set([
  '.sql',
  '.py',
  '.bat',
  '.cmd',
  '.json',
  '.yaml',
  '.yml',
  '.xml',
  '.txt',
  '.log',
  '.ini',
]);

export const SUPPORTED_EXTENSIONS = new Set([
  ...MARKDOWN_EXTS,
  ...PDF_EXTS,
  ...DOCX_EXTS,
  ...PPTX_EXTS,
  ...HTML_EXTS,
  ...TABLE_EXTS,
  ...CODE_EXTS,
]);

export const FILE_ACCEPT_ATTR = Array.from(SUPPORTED_EXTENSIONS).join(',');

export function getExtension(filename: string): string {
  const dot = filename.lastIndexOf('.');
  if (dot < 0) return '';
  return filename.slice(dot).toLowerCase();
}

const LEGACY_OFFICE_EXTS = new Set(['.doc', '.ppt']);

export function isLegacyOfficeFilename(filename: string): boolean {
  return LEGACY_OFFICE_EXTS.has(getExtension(filename));
}

export function isDocxFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  return DOCX_EXTS.has(ext) || mimeType === DOCX_MIME;
}

export function isPptxFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  return PPTX_EXTS.has(ext) || mimeType === PPTX_MIME;
}

export function isHtmlFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  const cleanMime = mimeType.split(';')[0].trim().toLowerCase();
  return HTML_EXTS.has(ext) || cleanMime === HTML_MIME;
}

export function isCsvOrTsvFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  const cleanMime = mimeType.split(';')[0].trim().toLowerCase();
  return TABLE_EXTS.has(ext) || cleanMime === CSV_MIME || cleanMime === TSV_MIME;
}

export function isBinaryDocumentFilename(filename: string, mimeType = ''): boolean {
  return (
    classifyFileKind(filename, mimeType) === 'pdf'
    || isDocxFilename(filename, mimeType)
    || isPptxFilename(filename, mimeType)
    || isLegacyOfficeFilename(filename)
  );
}

export function isConvertibleDocumentFilename(filename: string, mimeType = ''): boolean {
  return (
    isDocxFilename(filename, mimeType)
    || isPptxFilename(filename, mimeType)
    || isHtmlFilename(filename, mimeType)
    || isCsvOrTsvFilename(filename, mimeType)
  );
}

export function classifyFileKind(filename: string, mimeType = ''): DocKind {
  const ext = getExtension(filename);
  if (PDF_EXTS.has(ext) || mimeType === 'application/pdf') return 'pdf';
  if (MARKDOWN_EXTS.has(ext) || mimeType === 'text/markdown') return 'markdown';
  return 'code';
}

export function isSupportedFilename(filename: string, mimeType = ''): boolean {
  const ext = getExtension(filename);
  if (SUPPORTED_EXTENSIONS.has(ext) || LEGACY_OFFICE_EXTS.has(ext)) return true;
  const cleanMime = mimeType.split(';')[0].trim().toLowerCase();
  if (
    cleanMime === 'application/pdf'
    || cleanMime === DOCX_MIME
    || cleanMime === PPTX_MIME
    || cleanMime === HTML_MIME
    || cleanMime === CSV_MIME
    || cleanMime === TSV_MIME
    || cleanMime === 'application/json'
    || cleanMime === 'text/markdown'
    || cleanMime === 'text/plain'
    || cleanMime === 'application/msword'
    || cleanMime === 'application/vnd.ms-powerpoint'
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
    case '.doc':
      return { label: 'DOC', color: '#1D4ED8' };
    case '.docx':
      return { label: 'DOCX', color: '#2563EB' };
    case '.ppt':
      return { label: 'PPT', color: '#C2410C' };
    case '.pptx':
      return { label: 'PPTX', color: '#D24726' };
    case '.html':
    case '.htm':
      return { label: 'HTML', color: '#EA580C' };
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
    case '.tsv':
      return { label: 'TSV', color: '#16A34A' };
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
  if (ext === '.doc') return 'application/msword';
  if (ext === '.docx') return DOCX_MIME;
  if (ext === '.ppt') return 'application/vnd.ms-powerpoint';
  if (ext === '.pptx') return PPTX_MIME;
  if (ext === '.html' || ext === '.htm') return 'text/html; charset=utf-8';
  if (ext === '.json') return 'application/json; charset=utf-8';
  if (ext === '.csv') return 'text/csv; charset=utf-8';
  if (ext === '.tsv') return 'text/tab-separated-values; charset=utf-8';
  return 'text/plain; charset=utf-8';
}
