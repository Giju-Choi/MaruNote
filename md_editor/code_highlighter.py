"""Lightweight syntax highlighter with rich SQL function/type and Python stateful coloring."""

from __future__ import annotations

import re

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

from md_editor.md_codec import BLOCK_KIND_CODE, PROP_BLOCK_KIND, PROP_CODE_LANG
from md_editor.themes import ThemePalette

STATE_CODE_NORMAL = 0
STATE_SQL_BLOCK_COMMENT = 2
STATE_PY_TRIPLE_DQ = 3
STATE_PY_TRIPLE_SQ = 4

_COMMON_KEYWORDS = (
    "if", "else", "elif", "for", "while", "return", "break", "continue",
    "try", "except", "catch", "finally", "throw", "raise", "switch", "case",
    "default", "import", "from", "export", "true", "false", "null", "none",
)

_SQL_KEYWORDS: set[str] = {
    "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES", "UPDATE", "SET",
    "DELETE", "CREATE", "ALTER", "DROP", "TRUNCATE", "JOIN", "INNER", "LEFT",
    "RIGHT", "FULL", "OUTER", "CROSS", "NATURAL", "ON", "USING", "GROUP", "BY",
    "ORDER", "ASC", "DESC", "NULLS", "FIRST", "LAST", "HAVING", "LIMIT",
    "OFFSET", "FETCH", "NEXT", "ROWS", "ONLY", "AS", "AND", "OR", "NOT",
    "NULL", "IS", "IN", "EXISTS", "BETWEEN", "LIKE", "ILIKE", "SIMILAR", "TO",
    "ESCAPE", "DISTINCT", "ALL", "ANY", "SOME", "UNION", "INTERSECT", "EXCEPT",
    "CASE", "WHEN", "THEN", "ELSE", "END", "WITH", "RECURSIVE", "OVER",
    "PARTITION", "WINDOW", "RANGE", "UNBOUNDED", "PRECEDING", "FOLLOWING",
    "CURRENT", "ROW", "TABLE", "VIEW", "MATERIALIZED", "INDEX", "UNIQUE",
    "PRIMARY", "KEY", "FOREIGN", "REFERENCES", "CONSTRAINT", "CHECK", "DEFAULT",
    "AUTO_INCREMENT", "IDENTITY", "IF", "BEGIN", "COMMIT", "ROLLBACK",
    "TRANSACTION", "TRAN", "SAVE", "DECLARE", "RETURN", "RETURNS", "FUNCTION",
    "PROCEDURE", "PROC", "TRIGGER", "REPLACE", "TEMP", "TEMPORARY", "CASCADE",
    "RESTRICT", "GRANT", "REVOKE", "PRAGMA", "EXPLAIN", "ANALYZE", "RETURNING",
    "CONFLICT", "DO", "NOTHING", "MERGE", "MATCHED", "TRUE", "FALSE",
    "EXEC", "EXECUTE", "GO", "USE", "NOCOUNT", "ISOLATION", "LEVEL", "READ",
    "UNCOMMITTED", "COMMITTED", "REPEATABLE", "SERIALIZABLE", "SNAPSHOT",
    "TRY", "CATCH", "THROW", "RAISERROR", "PRINT", "OUTPUT", "OUT", "WHILE",
    "BREAK", "CONTINUE", "GOTO", "CURSOR", "OPEN", "CLOSE", "DEALLOCATE",
    "TOP", "PERCENT", "NOLOCK", "OPTION", "RECOMPILE", "SCHEMA", "DATABASE",
    "OFF", "FOR", "EACH", "APPLY", "PIVOT", "UNPIVOT", "CUBE", "ROLLUP",
    "GROUPING", "SETS",
}

_SQL_NON_FUNC_KEYWORDS: set[str] = {
    "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "IN", "EXISTS", "VALUES",
    "AS", "ON", "HAVING", "WHEN", "THEN", "ELSE", "CASE", "OVER", "USING",
    "INTO", "SET", "TABLE", "CHECK", "WITH", "UNION", "JOIN", "LIMIT",
    "OFFSET", "BY", "ORDER", "GROUP", "PARTITION", "RETURN", "IF", "WHILE",
    "DEFAULT", "PRIMARY", "FOREIGN", "KEY", "REFERENCES", "UNIQUE", "INDEX",
    "CONSTRAINT", "RETURNING", "MATCHED", "EXCEPT", "INTERSECT",
    "EXEC", "EXECUTE", "TOP", "NOLOCK", "OPTION", "RECOMPILE", "OUTPUT", "OUT",
    "FOR", "EACH", "APPLY", "PIVOT", "UNPIVOT", "OPEN", "CLOSE", "BREAK",
    "CONTINUE", "PRINT",
}

_SQL_ZERO_ARG_FUNCS: set[str] = {
    "SYSDATE",
    "SYSTIMESTAMP",
    "CURRENT_DATE",
    "CURRENT_TIME",
    "CURRENT_TIMESTAMP",
    "LOCALTIME",
    "LOCALTIMESTAMP",
    "USER",
    "CURRENT_USER",
    "SESSION_USER",
}

_SQL_TYPES: set[str] = {
    "INT", "INTEGER", "BIGINT", "SMALLINT", "TINYINT", "DECIMAL", "NUMERIC",
    "FLOAT", "DOUBLE", "REAL", "NUMBER", "CHAR", "NCHAR", "VARCHAR", "VARCHAR2",
    "NVARCHAR", "NVARCHAR2", "TEXT", "NTEXT", "CLOB", "BLOB", "DATE", "TIME",
    "DATETIME", "DATETIME2", "SMALLDATETIME", "DATETIMEOFFSET", "TIMESTAMP",
    "BOOLEAN", "BOOL", "BIT", "JSON", "JSONB", "UUID", "UNIQUEIDENTIFIER",
    "MONEY", "SMALLMONEY", "SYSNAME", "IMAGE", "XML", "BINARY", "VARBINARY",
    "RAW", "ROWID",
}

_SQL_SIZED_TYPES: set[str] = {
    "VARCHAR", "NVARCHAR", "VARCHAR2", "NVARCHAR2", "NCHAR", "CHAR",
    "DECIMAL", "NUMERIC", "NUMBER", "FLOAT", "REAL", "BINARY", "VARBINARY",
    "DATETIME2", "DATETIMEOFFSET", "INT", "BIGINT", "SMALLINT", "TINYINT",
}

_PYTHON_BUILTINS: set[str] = {
    "print", "len", "range", "enumerate", "zip", "map", "filter", "sum",
    "min", "max", "abs", "round", "sorted", "reversed", "isinstance",
    "issubclass", "type", "super", "open", "str", "int", "float", "bool",
    "list", "dict", "set", "tuple", "bytes", "object", "any", "all",
    "format", "repr", "id", "getattr", "setattr", "hasattr", "input",
}

_LANG_KEYWORDS: dict[str, set[str]] = {
    "python": {
        "False", "None", "True", "and", "as", "assert", "async", "await",
        "break", "class", "continue", "def", "del", "elif", "else", "except",
        "finally", "for", "from", "global", "if", "import", "in", "is",
        "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try",
        "while", "with", "yield", "self", "cls", "match", "case",
    },
    "js": {
        "async", "await", "break", "case", "catch", "class", "const", "continue",
        "debugger", "default", "delete", "do", "else", "export", "extends",
        "false", "finally", "for", "from", "function", "if", "import", "in",
        "instanceof", "interface", "let", "new", "null", "of", "return",
        "static", "super", "switch", "this", "throw", "true", "try", "type",
        "typeof", "undefined", "var", "void", "while", "with", "yield",
    },
    "sql": _SQL_KEYWORDS,
    "bash": {
        "if", "then", "else", "elif", "fi", "for", "while", "do", "done",
        "case", "esac", "in", "function", "local", "export", "return", "exit",
        "echo", "cd", "set", "unset", "true", "false",
    },
    "c": {
        "auto", "break", "case", "char", "const", "continue", "default", "do",
        "double", "else", "enum", "extern", "float", "for", "goto", "if", "int",
        "long", "register", "return", "short", "signed", "sizeof", "static",
        "struct", "switch", "typedef", "union", "unsigned", "void", "volatile",
        "while", "class", "public", "private", "protected", "virtual", "override",
        "namespace", "using", "template", "typename", "bool", "true", "false",
        "nullptr", "package", "func", "fn", "mut", "pub", "impl", "match",
    },
}

_BATCH_KEYWORDS: set[str] = {
    "ECHO", "SET", "SETLOCAL", "ENDLOCAL", "IF", "ELSE", "FOR", "IN", "DO",
    "CALL", "GOTO", "EXIT", "START", "PAUSE", "CLS", "CD", "CHDIR", "MD",
    "MKDIR", "RD", "RMDIR", "DEL", "ERASE", "COPY", "XCOPY", "ROBOCOPY",
    "MOVE", "REN", "RENAME", "TYPE", "DIR", "FIND", "FINDSTR", "MORE", "SORT",
    "ATTRIB", "CHCP", "TITLE", "COLOR", "PROMPT", "PATH", "PUSHD", "POPD",
    "SHIFT", "CHOICE", "TIMEOUT", "WHERE", "WHOAMI", "TASKLIST", "TASKKILL",
    "NET", "SC", "REG", "POWERSHELL", "CMD", "EXIST", "DEFINED", "NOT",
    "EQU", "NEQ", "LSS", "LEQ", "GTR", "GEQ", "ERRORLEVEL", "OFF", "ON",
    "ENABLEDELAYEDEXPANSION", "ENABLEEXTENSIONS", "DISABLEEXTENSIONS",
}

_BATCH_TOKEN_RE = re.compile(
    r'(?P<string>"[^"\n]*")'
    r"|(?P<var>%%~?[A-Za-z0-9$*]+|%~[A-Za-z$]*\d|%[0-9*]|%[A-Za-z_][A-Za-z0-9_.-]*%|![A-Za-z_][A-Za-z0-9_.-]*!)"
    r"|(?P<switch>(?:^|(?<=[\s(]))/[A-Za-z?][A-Za-z0-9_-]*)"
    r"|(?P<label>(?<=[\s(]):[A-Za-z0-9_.-]+)"
    r"|(?P<number>\b\d+\b)"
    r"|(?P<word>@?[A-Za-z_][A-Za-z0-9_.-]*)"
)


def _tokenize_batch_line(line: str) -> list[tuple[int, int, str]]:
    if not line:
        return []
    stripped = line.lstrip()
    lead = len(line) - len(stripped)
    if stripped.startswith("::"):
        return [(lead, len(line) - lead, "comment")]
    if re.match(r"^@?REM(?:\s|$)", stripped, re.IGNORECASE):
        return [(lead, len(line) - lead, "comment")]
    if stripped.startswith(":"):
        m_lbl = re.match(r"^:[A-Za-z0-9_.-]+", stripped)
        if m_lbl:
            return [(lead, len(m_lbl.group(0)), "func")]

    tokens: list[tuple[int, int, str]] = []
    n = len(line)
    for m in _BATCH_TOKEN_RE.finditer(line):
        start, end = m.span()
        length = end - start
        if length <= 0:
            continue
        kind = m.lastgroup
        if kind == "string":
            tokens.append((start, length, "string"))
        elif kind == "var":
            tokens.append((start, length, "var"))
        elif kind == "switch":
            tokens.append((start, length, "type"))
        elif kind == "label":
            tokens.append((start, length, "func"))
        elif kind == "number":
            tokens.append((start, length, "number"))
        elif kind == "word":
            word = m.group(0)
            core = word.lstrip("@").upper()
            after_ok = (end == n) or (line[end] in " \t&|)")
            if core == "REM" and after_ok and (start == lead or line[:start].rstrip().endswith(("&", "|", "("))):
                tokens.append((start, n - start, "comment"))
                break
            if core in _BATCH_KEYWORDS:
                tokens.append((start, length, "keyword"))
    return tokens


_LANG_ALIASES = {
    "py": "python",
    "python3": "python",
    "sqlite": "sql",
    "mysql": "sql",
    "postgresql": "sql",
    "postgres": "sql",
    "plsql": "sql",
    "tsql": "sql",
    "javascript": "js",
    "typescript": "js",
    "ts": "js",
    "jsx": "js",
    "tsx": "js",
    "sh": "bash",
    "shell": "bash",
    "zsh": "bash",
    "bat": "batch",
    "cmd": "batch",
    "dosbatch": "batch",
    "jsonc": "json",
    "powershell": "bash",
    "ps1": "bash",
    "cpp": "c",
    "c++": "c",
    "java": "c",
    "go": "c",
    "rust": "c",
    "rs": "c",
    "cs": "c",
    "csharp": "c",
}

_JSON_TOKEN_RE = re.compile(
    r'(?P<string>"(?:\\.|[^"\\])*")'
    r"|(?P<number>(?<![A-Za-z0-9_])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)"
    r"|(?P<bool>\b(?:true|false|null)\b)"
)


def _tokenize_json_line(line: str) -> list[tuple[int, int, str]]:
    if not line:
        return []
    tokens: list[tuple[int, int, str]] = []
    n = len(line)
    for m in _JSON_TOKEN_RE.finditer(line):
        start, end = m.span()
        length = end - start
        if length <= 0:
            continue
        kind = m.lastgroup
        if kind == "string":
            idx = end
            while idx < n and line[idx] in " \t":
                idx += 1
            tok_kind = "func" if idx < n and line[idx] == ":" else "string"
            tokens.append((start, length, tok_kind))
        elif kind == "number":
            tokens.append((start, length, "number"))
        elif kind == "bool":
            tokens.append((start, length, "keyword"))
    return tokens


_PY_TOKEN_RE = re.compile(
    r'(?P<string>(?:[rRbBuUfF]{1,2})?(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'))'
    r"|(?P<comment>#[^\n]*)"
    r"|(?P<decorator>@[A-Za-z_][A-Za-z0-9_.]*)"
    r"|(?P<number>\b(?:0[xXbBoO][0-9A-Fa-f_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?)\b)"
    r"|(?P<ident>\b[A-Za-z_][A-Za-z0-9_]*\b)"
)

_SQL_TOKEN_RE = re.compile(
    r'(?P<string>[nN]?\'(?:\'\'|\\\'|[^\'])*\'|"(?:""|\\.|[^"\\])*")'
    r"|(?P<comment>--[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<var>@@?[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<number>\b(?:0x[0-9A-Fa-f]+|\d+(?:\.\d+)?)\b)"
    r"|(?P<ident>\b[A-Za-z_][A-Za-z0-9_]*\b)"
)

_TOKEN_RE = re.compile(
    r'(?P<string>(?:[rRbBuUfF]{1,2})?(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\'\'|\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`))'
    r"|(?P<comment>--[^\n]*|//[^\n]*|#[^\n]*|/\*[\s\S]*?\*/|<!--[\s\S]*?-->)"
    r"|(?P<decorator>@[A-Za-z_][A-Za-z0-9_.]*)"
    r"|(?P<tag></?[A-Za-z][A-Za-z0-9:-]*|\s/>|/>|>)"
    r"|(?P<number>\b(?:0x[0-9A-Fa-f]+|\d+(?:\.\d+)?)\b)"
    r"|(?P<ident>\b[A-Za-z_][A-Za-z0-9_]*\b)"
)


def _normalize_lang(lang: str) -> str:
    norm = (lang or "").strip().lower()
    return _LANG_ALIASES.get(norm, norm)


def tokenize_code_line(line: str, lang: str = "") -> list[tuple[int, int, str]]:
    """Return non-overlapping (start, length, token_kind) spans for one line of code."""
    if not line:
        return []

    norm_lang = _normalize_lang(lang)
    if norm_lang == "batch":
        return _tokenize_batch_line(line)
    if norm_lang == "json":
        return _tokenize_json_line(line)
    if norm_lang in _LANG_KEYWORDS:
        keywords = _LANG_KEYWORDS[norm_lang]
    else:
        keywords = set(_COMMON_KEYWORDS) | _LANG_KEYWORDS["python"] | _LANG_KEYWORDS["js"]

    if norm_lang == "python":
        token_re = _PY_TOKEN_RE
    elif norm_lang == "sql":
        token_re = _SQL_TOKEN_RE
    else:
        token_re = _TOKEN_RE

    tokens: list[tuple[int, int, str]] = []
    n = len(line)
    prev_ident = ""

    for m in token_re.finditer(line):
        start, end = m.span()
        length = end - start
        if length <= 0:
            continue
        kind = m.lastgroup

        if kind == "string":
            tokens.append((start, length, "string"))
            prev_ident = ""
        elif kind == "comment":
            if line[start] == "#" and norm_lang not in ("python", "bash", ""):
                if norm_lang == "sql" and length > 1:
                    inner = tokenize_code_line(line[start + 1 :], norm_lang)
                    for sub_s, sub_l, sub_k in inner:
                        tokens.append((start + 1 + sub_s, sub_l, sub_k))
                    break
                continue
            tokens.append((start, length, "comment"))
            prev_ident = ""
        elif kind == "decorator":
            if norm_lang == "python":
                tokens.append((start, length, "type"))
            prev_ident = ""
        elif kind == "var":
            if norm_lang == "sql":
                tokens.append((start, length, "var"))
            prev_ident = ""
        elif kind == "tag":
            if norm_lang in ("html", "xml"):
                tokens.append((start, length, "keyword"))
            prev_ident = ""
        elif kind == "number":
            tokens.append((start, length, "number"))
            prev_ident = ""
        elif kind == "ident":
            word = m.group(0)
            idx = end
            while idx < n and line[idx] == " ":
                idx += 1
            has_call_parens = idx < n and line[idx] == "("

            if norm_lang == "sql":
                up = word.upper()
                if up in _SQL_ZERO_ARG_FUNCS and not has_call_parens:
                    tokens.append((start, length, "func"))
                elif up in _SQL_SIZED_TYPES:
                    tokens.append((start, length, "type"))
                elif has_call_parens and up not in _SQL_NON_FUNC_KEYWORDS:
                    tokens.append((start, length, "func"))
                elif up in _SQL_KEYWORDS:
                    tokens.append((start, length, "keyword"))
                elif up in _SQL_TYPES:
                    tokens.append((start, length, "type"))
            elif norm_lang == "python":
                if word in keywords:
                    tokens.append((start, length, "keyword"))
                elif prev_ident == "class":
                    tokens.append((start, length, "type"))
                elif has_call_parens or prev_ident == "def" or word in _PYTHON_BUILTINS:
                    tokens.append((start, length, "func"))
            else:
                if word in keywords:
                    tokens.append((start, length, "keyword"))
                elif has_call_parens:
                    tokens.append((start, length, "func"))
            prev_ident = word

    return tokens


def _emit_segment_tokens(
    out: list[tuple[int, int, str]], segment: str, offset: int, norm_lang: str
) -> None:
    if not segment:
        return
    for s, l, k in tokenize_code_line(segment, norm_lang):
        out.append((offset + s, l, k))


def tokenize_code_line_stateful(
    line: str, lang: str = "", prev_state: int = STATE_CODE_NORMAL
) -> tuple[list[tuple[int, int, str]], int]:
    """Tokenize one line tracking multi-line SQL /* */ comments and Python triple strings."""
    norm_lang = _normalize_lang(lang)
    state = prev_state if prev_state in (STATE_SQL_BLOCK_COMMENT, STATE_PY_TRIPLE_DQ, STATE_PY_TRIPLE_SQ) else STATE_CODE_NORMAL
    if norm_lang not in ("sql", "python"):
        return tokenize_code_line(line, norm_lang), STATE_CODE_NORMAL

    if not line:
        return [], state

    n = len(line)
    tokens: list[tuple[int, int, str]] = []
    pos = 0

    while pos < n:
        if state == STATE_SQL_BLOCK_COMMENT:
            end_idx = line.find("*/", pos)
            if end_idx == -1:
                tokens.append((pos, n - pos, "comment"))
                return tokens, STATE_SQL_BLOCK_COMMENT
            tokens.append((pos, end_idx + 2 - pos, "comment"))
            pos = end_idx + 2
            state = STATE_CODE_NORMAL
            continue

        if state in (STATE_PY_TRIPLE_DQ, STATE_PY_TRIPLE_SQ):
            delim = '"""' if state == STATE_PY_TRIPLE_DQ else "'''"
            i = pos
            closed_at = -1
            while i < n:
                if line[i] == "\\":
                    i += 2
                    continue
                if line.startswith(delim, i):
                    closed_at = i + 3
                    break
                i += 1
            if closed_at == -1:
                tokens.append((pos, n - pos, "string"))
                return tokens, state
            tokens.append((pos, closed_at - pos, "string"))
            pos = closed_at
            state = STATE_CODE_NORMAL
            continue

        # STATE_CODE_NORMAL: scan until line comment, unclosed block comment, or multi-line triple string
        seg_start = pos
        i = pos
        while i < n:
            ch = line[i]
            if norm_lang == "sql":
                if line.startswith("--", i):
                    _emit_segment_tokens(tokens, line[seg_start:], seg_start, norm_lang)
                    return tokens, STATE_CODE_NORMAL
                if line.startswith("/*", i):
                    _emit_segment_tokens(tokens, line[seg_start:i], seg_start, norm_lang)
                    end_idx = line.find("*/", i + 2)
                    if end_idx == -1:
                        tokens.append((i, n - i, "comment"))
                        return tokens, STATE_SQL_BLOCK_COMMENT
                    tokens.append((i, end_idx + 2 - i, "comment"))
                    pos = end_idx + 2
                    seg_start = pos
                    i = pos
                    continue
                if ch == "'":
                    i += 1
                    while i < n:
                        if line[i] == "'" and i + 1 < n and line[i + 1] == "'":
                            i += 2
                            continue
                        if line[i] == "\\" and i + 1 < n and line[i + 1] == "'":
                            i += 2
                            continue
                        if line[i] == "'":
                            i += 1
                            break
                        i += 1
                    continue
                if ch == '"':
                    i += 1
                    while i < n:
                        if line[i] == "\\":
                            i += 2
                            continue
                        if line[i] == '"':
                            i += 1
                            break
                        i += 1
                    continue
                i += 1
            else:  # python
                if ch == "#":
                    _emit_segment_tokens(tokens, line[seg_start:], seg_start, norm_lang)
                    return tokens, STATE_CODE_NORMAL
                if line.startswith('"""', i) or line.startswith("'''", i):
                    delim = line[i : i + 3]
                    new_state = STATE_PY_TRIPLE_DQ if delim == '"""' else STATE_PY_TRIPLE_SQ
                    s_start = i
                    for back in (1, 2):
                        if i - back >= seg_start and line[i - back] in "rRbBuUfF":
                            prev_ok = (i - back == 0) or not (line[i - back - 1].isalnum() or line[i - back - 1] == "_")
                            if prev_ok:
                                s_start = i - back
                    _emit_segment_tokens(tokens, line[seg_start:s_start], seg_start, norm_lang)
                    j = i + 3
                    closed_at = -1
                    while j < n:
                        if line[j] == "\\":
                            j += 2
                            continue
                        if line.startswith(delim, j):
                            closed_at = j + 3
                            break
                        j += 1
                    if closed_at == -1:
                        tokens.append((s_start, n - s_start, "string"))
                        return tokens, new_state
                    tokens.append((s_start, closed_at - s_start, "string"))
                    pos = closed_at
                    seg_start = pos
                    i = pos
                    continue
                if ch in ("'", '"'):
                    q = ch
                    i += 1
                    while i < n:
                        if line[i] == "\\":
                            i += 2
                            continue
                        if line[i] == q:
                            i += 1
                            break
                        i += 1
                    continue
                i += 1

        _emit_segment_tokens(tokens, line[seg_start:n], seg_start, norm_lang)
        pos = n

    return tokens, STATE_CODE_NORMAL


def build_code_char_formats(palette: ThemePalette) -> dict[str, QTextCharFormat]:
    """Create theme-aware QTextCharFormat map for code syntax tokens."""
    is_dark = palette.name == "dark"

    def _fmt(color_hex: str, italic: bool = False, bold: bool = False) -> QTextCharFormat:
        cf = QTextCharFormat()
        cf.setForeground(QColor(color_hex))
        if italic:
            cf.setFontItalic(True)
        if bold:
            cf.setFontWeight(int(QFont.Weight.DemiBold))
        return cf

    type_color = "#2DD4BF" if is_dark else "#0F766E"
    var_color = "#FBBF24" if is_dark else ("#92400E" if palette.name == "sepia" else "#B45309")
    return {
        "keyword": _fmt(palette.syn_keyword, bold=True),
        "string": _fmt(palette.syn_string),
        "comment": _fmt(palette.syn_comment, italic=True),
        "number": _fmt(palette.syn_number),
        "func": _fmt(palette.syn_func, bold=True),
        "type": _fmt(type_color),
        "var": _fmt(var_color),
    }


class CodeBlockSyntaxHighlighter(QSyntaxHighlighter):
    """Applies subtle syntax colors exclusively inside BLOCK_KIND_CODE blocks."""

    def __init__(self, doc: QTextDocument, palette: ThemePalette) -> None:
        super().__init__(doc)
        self._palette = palette
        self._formats: dict[str, QTextCharFormat] = {}
        self._rebuild_formats()

    def _rebuild_formats(self) -> None:
        self._formats = build_code_char_formats(self._palette)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._rebuild_formats()
        doc = self.document()
        if doc is None:
            return
        has_code = False
        blk = doc.begin()
        while blk.isValid():
            if blk.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_CODE:
                has_code = True
                break
            blk = blk.next()
        if has_code:
            was_mod = doc.isModified()
            self.rehighlight()
            doc.setModified(was_mod)

    def highlightBlock(self, text: str) -> None:
        block = self.currentBlock()
        bf = block.blockFormat()
        if bf.property(PROP_BLOCK_KIND) != BLOCK_KIND_CODE:
            return
        lang = str(bf.property(PROP_CODE_LANG) or "")
        for start, length, kind in tokenize_code_line(text, lang):
            cf = self._formats.get(kind)
            if cf is not None:
                self.setFormat(start, length, cf)
