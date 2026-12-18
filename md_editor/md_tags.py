"""Markdown frontmatter/inline tag parser, SHA-256 hasher, and summary reporters."""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from md_editor.doc_importer import MARKDOWN_EXTENSIONS, read_text_with_meta

_OPEN_FENCE_RE = re.compile(r"^---\s*$")
_CLOSE_FENCE_RE = re.compile(r"^(?:---|\.\.\.)\s*$")
_YAML_KEY_LINE_RE = re.compile(r"^([A-Za-z0-9_\-\uac00-\ud7a3\u3131-\u318e\u4e00-\u9fff]+)\s*:\s*(.*)$")
_INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
_URL_RE = re.compile(r"https?://\S+")
_LINK_DEST_RE = re.compile(r"(\!?\[[^\]]*\]\()[^)]+(\))")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_INLINE_TAG_RE = re.compile(
    r"(?:^|(?<=[\s(\[{,]))#([A-Za-z0-9_\uac00-\ud7a3\u3131-\u318e\u4e00-\u9fff]"
    r"[A-Za-z0-9_\-./\uac00-\ud7a3\u3131-\u318e\u4e00-\u9fff]*)"
)
_HEX_CHARS_RE = re.compile(r"^[0-9a-fA-F]+$")
_CODE_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")

_SKIP_SCAN_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "build",
    "dist",
}


def normalize_tag(raw: str) -> str:
    """Normalize a tag string by stripping whitespace/# and replacing inner spaces."""
    s = (raw or "").strip().lstrip("#").strip()
    if not s:
        return ""
    s = re.sub(r"\s+", "-", s)
    s = s.strip("/.")
    return s


def _dedupe_tags(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in tags:
        t = normalize_tag(raw)
        if not t:
            continue
        key = t.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def is_hex_color_token(token: str) -> bool:
    """True when token without leading '#' looks like a 3/6/8-char CSS hex color."""
    if len(token) not in (3, 6, 8):
        return False
    if not _HEX_CHARS_RE.fullmatch(token):
        return False
    return any(c in "abcdefABCDEF" for c in token) or token in ("000", "000000", "00000000")


def split_frontmatter(md_text: str) -> tuple[Optional[str], str]:
    """Split leading YAML frontmatter block from Markdown body without touching normal <hr>."""
    if not md_text:
        return None, ""

    text = md_text[1:] if md_text.startswith("\ufeff") else md_text
    lines = text.splitlines(keepends=True)
    if not lines:
        return None, md_text

    first = lines[0].rstrip("\r\n")
    if not _OPEN_FENCE_RE.match(first):
        return None, md_text

    close_idx: Optional[int] = None
    limit = min(len(lines), 150)
    for idx in range(1, limit):
        stripped = lines[idx].rstrip("\r\n")
        if _CLOSE_FENCE_RE.match(stripped):
            close_idx = idx
            break

    if close_idx is None:
        return None, md_text

    inner_lines = [ln.rstrip("\r\n") for ln in lines[1:close_idx]]
    non_comment_empty = all((ln.strip() == "" or ln.lstrip().startswith("# ")) for ln in inner_lines)
    # Require either at least one YAML key: value line or empty/comment-only YAML block
    has_yaml_key = any(_YAML_KEY_LINE_RE.match(ln.strip()) for ln in inner_lines)
    # Reject lines that look like Markdown headings inside ambiguous blocks when there's no YAML key
    looks_like_markdown_heading = any(_HEADING_RE.match(ln.lstrip()) for ln in inner_lines)

    if not has_yaml_key and (not non_comment_empty or looks_like_markdown_heading):
        return None, md_text

    fm_lines = [ln.rstrip("\r\n") for ln in lines[: close_idx + 1]]
    fm_block = "\n".join(fm_lines)
    body = "".join(lines[close_idx + 1 :]).lstrip("\r\n")
    return fm_block, body


def combine_frontmatter(frontmatter: Optional[str], body_md: str) -> str:
    """Recombine YAML frontmatter block and Markdown body cleanly."""
    body = body_md or ""
    if not frontmatter or not frontmatter.strip():
        return body
    fm_clean = frontmatter.rstrip("\r\n")
    stripped_body = body.lstrip("\r\n")
    if not stripped_body:
        return f"{fm_clean}\n"
    return f"{fm_clean}\n\n{stripped_body}"


def _unquote_yaml_scalar(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        inner = s[1:-1]
        if s[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        else:
            inner = inner.replace("''", "'")
        return inner
    return s


def _quote_yaml_tag(tag: str) -> str:
    if any(ch in tag for ch in (":", ",", "[", "]", "{", "}", '"', "#", "&", "*")) or tag.startswith("-"):
        escaped = tag.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return tag


def _parse_inline_yaml_list_value(raw_val: str) -> list[str]:
    val = raw_val.strip()
    if not val:
        return []
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        parts: list[str] = []
        buf: list[str] = []
        quote: Optional[str] = None
        escape = False
        for ch in inner:
            if escape:
                buf.append(ch)
                escape = False
            elif quote is not None:
                buf.append(ch)
                if ch == "\\":
                    escape = True
                elif ch == quote:
                    quote = None
            elif ch in ('"', "'"):
                quote = ch
                buf.append(ch)
            elif ch == ",":
                parts.append(_unquote_yaml_scalar("".join(buf)))
                buf.clear()
            else:
                buf.append(ch)
        if buf:
            parts.append(_unquote_yaml_scalar("".join(buf)))
        return parts

    if "," in val:
        return [_unquote_yaml_scalar(part) for part in val.split(",")]
    return [_unquote_yaml_scalar(part) for part in val.split()]


def extract_frontmatter_tags(frontmatter: Optional[str]) -> list[str]:
    """Extract normalized tags from a YAML frontmatter block."""
    if not frontmatter:
        return []
    lines = frontmatter.splitlines()
    if len(lines) >= 2 and _OPEN_FENCE_RE.match(lines[0].strip()):
        lines = lines[1:]
    if lines and _CLOSE_FENCE_RE.match(lines[-1].strip()):
        lines = lines[:-1]

    raw_tags: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = _YAML_KEY_LINE_RE.match(line.strip())
        if m and m.group(1).lower() in ("tags", "tag") and not line.startswith((" ", "\t")):
            rest = m.group(2).strip()
            if rest:
                raw_tags.extend(_parse_inline_yaml_list_value(rest))
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                nxt_strip = nxt.strip()
                if not nxt_strip:
                    j += 1
                    continue
                if nxt.startswith((" ", "\t")) or nxt_strip.startswith("-"):
                    m_item = re.match(r"^\s*-\s+(.*)$", nxt)
                    if m_item:
                        raw_tags.extend(_parse_inline_yaml_list_value(m_item.group(1)))
                    j += 1
                    continue
                break
            i = j
            continue
        i += 1
    return _dedupe_tags(raw_tags)


def update_frontmatter_tags(md_text: str, new_tags: list[str]) -> str:
    """Set or clear YAML frontmatter tags while preserving existing YAML keys and body."""
    clean_tags = _dedupe_tags(new_tags)
    fm_block, body = split_frontmatter(md_text or "")

    inner_lines: list[str] = []
    insert_at: Optional[int] = None

    if fm_block is not None:
        raw_lines = fm_block.splitlines()
        raw_inner = raw_lines[1:-1] if len(raw_lines) >= 2 else []
        i = 0
        while i < len(raw_inner):
            line = raw_inner[i]
            m = _YAML_KEY_LINE_RE.match(line.strip())
            if m and m.group(1).lower() in ("tags", "tag") and not line.startswith((" ", "\t")):
                if insert_at is None:
                    insert_at = len(inner_lines)
                rest = m.group(2).strip()
                j = i + 1
                if not rest:
                    while j < len(raw_inner):
                        nxt = raw_inner[j]
                        nxt_strip = nxt.strip()
                        if not nxt_strip:
                            j += 1
                            continue
                        if nxt.startswith((" ", "\t")) or nxt_strip.startswith("-"):
                            j += 1
                            continue
                        break
                else:
                    while j < len(raw_inner) and raw_inner[j].strip().startswith("-"):
                        j += 1
                i = j
                continue
            inner_lines.append(line)
            i += 1

    if clean_tags:
        tag_line = f"tags: [{', '.join(_quote_yaml_tag(t) for t in clean_tags)}]"
        if insert_at is None or insert_at > len(inner_lines):
            inner_lines.append(tag_line)
        else:
            inner_lines.insert(insert_at, tag_line)
        new_fm = "---\n" + "\n".join(inner_lines) + "\n---"
        return combine_frontmatter(new_fm, body)

    if any(ln.strip() for ln in inner_lines):
        new_fm = "---\n" + "\n".join(inner_lines) + "\n---"
        return combine_frontmatter(new_fm, body)
    return body


def _mask_non_tag_spans(line: str) -> str:
    masked = _INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)
    masked = _LINK_DEST_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}", masked)
    masked = _URL_RE.sub(lambda m: " " * len(m.group(0)), masked)
    return masked


def find_inline_tag_spans(line: str) -> list[tuple[int, int, str]]:
    """Return [(start_idx, length, normalized_tag)] of inline #tags on a single body line."""
    masked = _mask_non_tag_spans(line)
    spans: list[tuple[int, int, str]] = []
    for m in _INLINE_TAG_RE.finditer(masked):
        raw_token = m.group(1).rstrip("/.")
        if not raw_token or is_hex_color_token(raw_token):
            continue
        norm = normalize_tag(raw_token)
        if not norm:
            continue
        # Span covers '#' + tag text
        hash_pos = m.start(1) - 1
        spans.append((hash_pos, 1 + len(raw_token), norm))
    return spans


def extract_inline_tags(body_md: str) -> list[str]:
    """Extract inline #tags from Markdown body skipping fenced code, inline code, links, and headings."""
    _, body = split_frontmatter(body_md or "")
    found: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for raw_line in body.splitlines():
        stripped = raw_line.lstrip()
        m_fence = _CODE_FENCE_RE.match(stripped)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        if re.match(r"^#{1,6}(?:\s|$)", stripped):
            continue
        for _, _, tag in find_inline_tag_spans(raw_line):
            found.append(tag)

    return _dedupe_tags(found)


def extract_body_headings(body_md: str, max_level: int = 4) -> list[tuple[int, str]]:
    """Extract (level, title) tuples of ATX headings (#..) skipping frontmatter and fenced code."""
    _, body = split_frontmatter(body_md or "")
    headings: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for raw_line in body.splitlines():
        stripped = raw_line.lstrip()
        m_fence = _CODE_FENCE_RE.match(stripped)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        m_h = _HEADING_RE.match(stripped)
        if m_h:
            lvl = len(m_h.group(1))
            title = m_h.group(2).strip()
            if 1 <= lvl <= max_level and title:
                headings.append((lvl, title))
    return headings


@dataclass(frozen=True)
class DocumentTagSummary:
    """Tag, # heading outline, and SHA-256 hash summary for a Markdown document."""

    file_path: Optional[Path]
    display_name: str
    frontmatter_tags: list[str]
    inline_tags: list[str]
    all_tags: list[str]
    headings: list[tuple[int, str]]
    sha256_full: str

    @property
    def sha256_short(self) -> str:
        return self.sha256_full[:8]


def analyze_markdown_tags_and_hashes(
    md_text: str,
    display_name: str = "",
    file_path: Optional[Path] = None,
) -> DocumentTagSummary:
    """Compute tags, # heading summary, and normalized SHA-256 hash for a single document."""
    norm = (md_text or "").replace("\r\n", "\n").replace("\r", "\n")
    sha256_full = hashlib.sha256(norm.encode("utf-8")).hexdigest()
    fm, body = split_frontmatter(norm)
    fm_tags = extract_frontmatter_tags(fm)
    in_tags = extract_inline_tags(body)
    all_tags = _dedupe_tags([*fm_tags, *in_tags])
    headings = extract_body_headings(body)
    resolved = file_path.resolve() if file_path is not None else None
    name = display_name or (resolved.name if resolved is not None else "제목 없음.md")
    return DocumentTagSummary(
        file_path=resolved,
        display_name=name,
        frontmatter_tags=fm_tags,
        inline_tags=in_tags,
        all_tags=all_tags,
        headings=headings,
        sha256_full=sha256_full,
    )


def scan_folder_markdown_summaries(
    root_folder: Path,
    include_subfolders: bool = True,
    open_overrides: Optional[dict[Path, str]] = None,
) -> list[DocumentTagSummary]:
    """Scan Markdown files under a folder and build DocumentTagSummary entries without body dumps."""
    try:
        root = root_folder.resolve()
    except OSError:
        return []
    if not root.is_dir():
        return []

    overrides: dict[Path, str] = {}
    for p, content in (open_overrides or {}).items():
        try:
            overrides[Path(p).resolve()] = content
        except OSError:
            continue

    md_files: list[Path] = []
    if include_subfolders:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames if not d.startswith(".") and d not in _SKIP_SCAN_DIRS
            )
            base = Path(dirpath)
            for fname in filenames:
                fp = base / fname
                if fp.suffix.lower() in MARKDOWN_EXTENSIONS and fp.is_file():
                    md_files.append(fp)
    else:
        try:
            for fp in root.iterdir():
                if fp.is_file() and fp.suffix.lower() in MARKDOWN_EXTENSIONS:
                    md_files.append(fp)
        except OSError:
            return []

    summaries: list[DocumentTagSummary] = []
    for fp in md_files:
        try:
            rp = fp.resolve()
            rel_name = rp.relative_to(root).as_posix()
        except Exception:
            rp = fp
            rel_name = fp.name

        if rp in overrides:
            text = overrides[rp]
        else:
            try:
                text, _enc, _eol = read_text_with_meta(rp)
            except OSError:
                continue
        summaries.append(analyze_markdown_tags_and_hashes(text, display_name=rel_name, file_path=rp))

    summaries.sort(key=lambda s: s.display_name.lower())
    return summaries


def aggregate_tag_counts(summaries: list[DocumentTagSummary]) -> list[tuple[str, int]]:
    """Aggregate (tag, document_count) sorted by descending frequency then tag name."""
    counts: dict[str, int] = {}
    canon: dict[str, str] = {}
    for s in summaries:
        for t in s.all_tags:
            key = t.lower()
            canon.setdefault(key, t)
            counts[key] = counts.get(key, 0) + 1
    result = [(canon[k], cnt) for k, cnt in counts.items()]
    result.sort(key=lambda pair: (-pair[1], pair[0].lower()))
    return result


def parse_tag_query(query: Optional[str]) -> list[str]:
    """Split a typed tag query like '#기획, 우선순위' into normalized deduplicated tokens."""
    if not query:
        return []
    return _dedupe_tags(re.split(r"[,\s]+", query))


def filter_summaries_by_query(
    summaries: list[DocumentTagSummary],
    query: Optional[str] = None,
    *,
    match_all: bool = True,
    exact: bool = False,
) -> list[DocumentTagSummary]:
    """Filter summaries by typed tag query (comma/space separated, AND/OR, exact or substring)."""
    tokens = parse_tag_query(query)
    if not tokens:
        return list(summaries)

    needles = [t.lower() for t in tokens]
    matched: list[DocumentTagSummary] = []
    for s in summaries:
        tags_lower = [t.lower() for t in s.all_tags]
        if not tags_lower:
            continue
        if exact:
            hits = (any(tl == n for tl in tags_lower) for n in needles)
        else:
            hits = (any(n in tl for tl in tags_lower) for n in needles)
        if all(hits) if match_all else any(hits):
            matched.append(s)
    return matched


def _filter_summaries_by_tag(
    summaries: list[DocumentTagSummary],
    filter_tag: Optional[str],
    *,
    match_all: bool = True,
    exact: bool = False,
) -> list[DocumentTagSummary]:
    return filter_summaries_by_query(
        summaries,
        filter_tag,
        match_all=match_all,
        exact=exact,
    )


def _format_headings_summary(headings: list[tuple[int, str]], limit: int = 10) -> str:
    if not headings:
        return "-"
    shown = [f"{'#' * lvl} {title}" for lvl, title in headings[:limit]]
    if len(headings) > limit:
        shown.append(f"외 {len(headings) - limit}개")
    return " / ".join(shown)


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ")


def format_tag_hash_report_markdown(
    summaries: list[DocumentTagSummary],
    *,
    title: str = "문서별 태그 · 해시 요약",
    include_tags: bool = True,
    include_headings: bool = True,
    include_sha256: bool = True,
    filter_tag: Optional[str] = None,
    full_hash: bool = False,
    match_all: bool = True,
    exact_tag: bool = False,
    link_files: bool = False,
) -> str:
    """Format a Markdown table containing ONLY document names, tags, # headings, and SHA-256 hashes."""
    rows = filter_summaries_by_query(
        summaries,
        filter_tag,
        match_all=match_all,
        exact=exact_tag,
    )
    tag_counts = aggregate_tag_counts(rows)

    lines: list[str] = [f"# {title}", ""]
    meta = f"대상 문서 {len(rows)}개 · 고유 태그 {len(tag_counts)}개"
    tokens = parse_tag_query(filter_tag)
    if tokens:
        joiner = " AND " if match_all else " OR "
        meta += " · 필터: " + joiner.join(f"`#{t}`" for t in tokens)
    lines.append(meta)
    lines.append("")

    if tag_counts:
        dist = " · ".join(f"`#{t}` ({cnt})" for t, cnt in tag_counts)
        lines.append(f"**전체 태그 분포:** {dist}")
        lines.append("")

    if not rows:
        lines.append("_표시할 마크다운 문서가 없습니다._")
        lines.append("")
        return "\n".join(lines)

    has_links = False
    headers = ["문서"]
    if include_tags:
        headers.append("태그")
    if include_headings:
        headers.append("# 제목(해시) 요약")
    if include_sha256:
        headers.append("파일 해시 (SHA-256)")

    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join(["---"] * len(headers)) + " |")

    for s in rows:
        disp_escaped = _escape_md_cell(s.display_name)
        if link_files and s.file_path is not None:
            doc_cell = f"[{disp_escaped}]({s.file_path.as_uri()})"
            has_links = True
        else:
            doc_cell = disp_escaped
        cells = [doc_cell]
        if include_tags:
            tags_str = ", ".join(f"#{t}" for t in s.all_tags) if s.all_tags else "-"
            cells.append(_escape_md_cell(tags_str))
        if include_headings:
            cells.append(_escape_md_cell(_format_headings_summary(s.headings)))
        if include_sha256:
            h_val = s.sha256_full if full_hash else s.sha256_short
            cells.append(f"`{h_val}`")
        lines.append("| " + " | ".join(cells) + " |")

    if has_links:
        lines.append("")
        lines.append("_문서명을 Ctrl+클릭(읽기 모드에서는 클릭)하면 해당 문서가 새 탭으로 바로 열립니다._")

    lines.append("")
    return "\n".join(lines)


def format_tag_hash_report_csv(
    summaries: list[DocumentTagSummary],
    *,
    include_tags: bool = True,
    include_headings: bool = True,
    include_sha256: bool = True,
    filter_tag: Optional[str] = None,
    full_hash: bool = False,
    match_all: bool = True,
    exact_tag: bool = False,
) -> str:
    """Format a CSV index containing document names, tags, # headings, and SHA-256 hashes."""
    rows = filter_summaries_by_query(
        summaries,
        filter_tag,
        match_all=match_all,
        exact=exact_tag,
    )
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")

    headers = ["문서"]
    if include_tags:
        headers.append("태그")
    if include_headings:
        headers.append("# 제목(해시) 요약")
    if include_sha256:
        headers.append("파일 해시 (SHA-256)")
    writer.writerow(headers)

    for s in rows:
        row = [s.display_name]
        if include_tags:
            row.append(", ".join(f"#{t}" for t in s.all_tags) if s.all_tags else "")
        if include_headings:
            row.append(" / ".join(f"{'#' * lvl} {t}" for lvl, t in s.headings))
        if include_sha256:
            row.append(s.sha256_full if full_hash else s.sha256_short)
        writer.writerow(row)

    return buf.getvalue()
