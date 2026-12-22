import { getExtension } from './fileTypes';

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const SQL_KEYWORDS = new Set([
  'SELECT', 'FROM', 'WHERE', 'JOIN', 'INNER', 'LEFT', 'RIGHT', 'FULL', 'OUTER', 'CROSS', 'ON',
  'AS', 'AND', 'OR', 'NOT', 'IN', 'IS', 'NULL', 'LIKE', 'BETWEEN', 'EXISTS', 'CASE', 'WHEN',
  'THEN', 'ELSE', 'END', 'GROUP', 'BY', 'HAVING', 'ORDER', 'ASC', 'DESC', 'LIMIT', 'OFFSET',
  'TOP', 'DISTINCT', 'UNION', 'ALL', 'INSERT', 'INTO', 'VALUES', 'UPDATE', 'SET', 'DELETE',
  'CREATE', 'ALTER', 'DROP', 'TABLE', 'VIEW', 'INDEX', 'PROCEDURE', 'PROC', 'FUNCTION', 'TRIGGER',
  'BEGIN', 'DECLARE', 'EXEC', 'EXECUTE', 'RETURN', 'RETURNS', 'WITH', 'GO', 'COMMIT', 'ROLLBACK',
  'TRANSACTION', 'TRAN', 'IF', 'WHILE', 'INT', 'BIGINT', 'NVARCHAR', 'VARCHAR', 'CHAR', 'TEXT',
  'DATETIME', 'DATE', 'DECIMAL', 'NUMERIC', 'FLOAT', 'BIT', 'PRIMARY', 'KEY', 'FOREIGN', 'DEFAULT',
  'CONSTRAINT', 'UNIQUE', 'ISOLATION', 'LEVEL',
]);

const SQL_FUNCTIONS = new Set([
  'COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'COALESCE', 'ISNULL', 'NULLIF', 'CAST', 'CONVERT',
  'SUBSTRING', 'LEN', 'LENGTH', 'LOWER', 'UPPER', 'TRIM', 'LTRIM', 'RTRIM', 'REPLACE', 'CONCAT',
  'GETDATE', 'DATEADD', 'DATEDIFF', 'FORMAT', 'ROW_NUMBER', 'RANK', 'DENSE_RANK', 'OVER',
  'PARTITION', 'STRING_AGG', 'JSON_VALUE', 'IIF',
]);

const PY_KEYWORDS = new Set([
  'and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue', 'def', 'del', 'elif',
  'else', 'except', 'False', 'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is',
  'lambda', 'None', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'True', 'try', 'while',
  'with', 'yield',
]);

function highlightSql(source: string): string {
  const tokenRe =
    /(\/\*[\s\S]*?\*\/|--[^\n]*|N?'(?:''|[^'])*'|@[A-Za-z_]\w*|#[A-Za-z_]\w*|\b\d+(?:\.\d+)?\b|\b[A-Za-z_]\w*\b)/g;
  let out = '';
  let last = 0;
  for (const m of source.matchAll(tokenRe)) {
    const idx = m.index ?? 0;
    out += escapeHtml(source.slice(last, idx));
    const tok = m[0];
    if (tok.startsWith('/*') || tok.startsWith('--')) {
      out += `<span class="tok-comment">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith("'") || tok.startsWith("N'")) {
      out += `<span class="tok-string">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('@') || tok.startsWith('#')) {
      out += `<span class="tok-func">${escapeHtml(tok)}</span>`;
    } else if (/^\d/.test(tok)) {
      out += `<span class="tok-number">${escapeHtml(tok)}</span>`;
    } else {
      const upper = tok.toUpperCase();
      if (SQL_FUNCTIONS.has(upper)) {
        out += `<span class="tok-func tok-bold">${escapeHtml(tok)}</span>`;
      } else if (SQL_KEYWORDS.has(upper)) {
        out += `<span class="tok-keyword">${escapeHtml(tok)}</span>`;
      } else {
        out += escapeHtml(tok);
      }
    }
    last = idx + tok.length;
  }
  out += escapeHtml(source.slice(last));
  return out;
}

function highlightPython(source: string): string {
  const tokenRe =
    /(#[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|@[A-Za-z_][\w.]*|\b\d+(?:\.\d+)?\b|\b[A-Za-z_]\w*\b)/g;
  let out = '';
  let last = 0;
  for (const m of source.matchAll(tokenRe)) {
    const idx = m.index ?? 0;
    out += escapeHtml(source.slice(last, idx));
    const tok = m[0];
    if (tok.startsWith('#')) {
      out += `<span class="tok-comment">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('"') || tok.startsWith("'")) {
      out += `<span class="tok-string">${escapeHtml(tok)}</span>`;
    } else if (tok.startsWith('@')) {
      out += `<span class="tok-func">${escapeHtml(tok)}</span>`;
    } else if (/^\d/.test(tok)) {
      out += `<span class="tok-number">${escapeHtml(tok)}</span>`;
    } else if (PY_KEYWORDS.has(tok)) {
      out += `<span class="tok-keyword">${escapeHtml(tok)}</span>`;
    } else if (source[idx + tok.length] === '(') {
      out += `<span class="tok-func">${escapeHtml(tok)}</span>`;
    } else {
      out += escapeHtml(tok);
    }
    last = idx + tok.length;
  }
  out += escapeHtml(source.slice(last));
  return out;
}

function highlightBatch(source: string): string {
  return source
    .split('\n')
    .map((line) => {
      const trimmed = line.trimStart();
      if (/^(?:rem\b|::)/i.test(trimmed)) {
        return `<span class="tok-comment">${escapeHtml(line)}</span>`;
      }
      if (/^:[A-Za-z_]\w*/.test(trimmed)) {
        return `<span class="tok-func tok-bold">${escapeHtml(line)}</span>`;
      }
      const tokenRe = /(%~?[A-Za-z0-9_]+%|"[^"]*"|@[A-Za-z]+\b|\b(?:echo|set|if|else|for|in|do|goto|call|exit|pause|cd|pushd|popd|copy|xcopy|robocopy|del|rmdir|mkdir|errorlevel)\b)/gi;
      let out = '';
      let last = 0;
      for (const m of line.matchAll(tokenRe)) {
        const idx = m.index ?? 0;
        out += escapeHtml(line.slice(last, idx));
        const tok = m[0];
        if (tok.startsWith('%')) {
          out += `<span class="tok-number">${escapeHtml(tok)}</span>`;
        } else if (tok.startsWith('"')) {
          out += `<span class="tok-string">${escapeHtml(tok)}</span>`;
        } else {
          out += `<span class="tok-keyword">${escapeHtml(tok)}</span>`;
        }
        last = idx + tok.length;
      }
      out += escapeHtml(line.slice(last));
      return out;
    })
    .join('\n');
}

function highlightJson(source: string): string {
  const tokenRe = /("(?:\\.|[^"\\])*"(?=\s*:)|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
  let out = '';
  let last = 0;
  for (const m of source.matchAll(tokenRe)) {
    const idx = m.index ?? 0;
    out += escapeHtml(source.slice(last, idx));
    const tok = m[0];
    if (tok.startsWith('"')) {
      const isKey = /^\s*:/.test(source.slice(idx + tok.length));
      out += `<span class="${isKey ? 'tok-func' : 'tok-string'}">${escapeHtml(tok)}</span>`;
    } else if (/^(?:true|false|null)$/.test(tok)) {
      out += `<span class="tok-keyword">${escapeHtml(tok)}</span>`;
    } else {
      out += `<span class="tok-number">${escapeHtml(tok)}</span>`;
    }
    last = idx + tok.length;
  }
  out += escapeHtml(source.slice(last));
  return out;
}

export function highlightCodeHtml(source: string, filename: string): string {
  const ext = getExtension(filename);
  if (ext === '.sql') return highlightSql(source);
  if (ext === '.py') return highlightPython(source);
  if (ext === '.bat' || ext === '.cmd') return highlightBatch(source);
  if (ext === '.json') return highlightJson(source);
  return escapeHtml(source);
}

export function getCodeLanguageLabel(filename: string): string {
  const ext = getExtension(filename);
  switch (ext) {
    case '.sql':
      return 'SQL';
    case '.py':
      return 'Python';
    case '.bat':
    case '.cmd':
      return 'Windows Batch';
    case '.json':
      return 'JSON';
    case '.yaml':
    case '.yml':
      return 'YAML';
    case '.xml':
      return 'XML';
    case '.csv':
      return 'CSV';
    default:
      return 'Text';
  }
}
