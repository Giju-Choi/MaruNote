"""Convert PDF documents into editable GitHub-Flavored Markdown via PyMuPDF."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pymupdf


class PdfImportError(Exception):
    """Raised when a PDF file cannot be opened or converted."""


_MONO_HINTS = ("mono", "courier", "consolas", "d2coding", "menlo", "fira", "code")
_BULLET_PREFIX_RE = re.compile(r"^[•●▪▫◦‣∙]\s*(.+)$")
_CHECK_UNCHECKED_RE = re.compile(r"^(?:[☐□]|\[ \])\s*(.+)$")
_CHECK_CHECKED_RE = re.compile(r"^(?:[☑☒✓✔]|\[[xX]\])\s*(.+)$")
_ORDERED_RE = re.compile(r"^(\d{1,3})[.)]\s+(.+)$")


def _wrap_inline(text: str, bold: bool, italic: bool, mono: bool) -> str:
    if not text:
        return ""
    lead = len(text) - len(text.lstrip(" \t"))
    trail = len(text) - len(text.rstrip(" \t"))
    end_idx = len(text) - trail
    core = text[lead:end_idx]
    if not core:
        return text
    if mono:
        return f"{text[:lead]}`{core}`{text[end_idx:]}"
    out = core
    if italic:
        out = f"*{out}*"
    if bold:
        out = f"**{out}**"
    return f"{text[:lead]}{out}{text[end_idx:]}"


def _format_spans(spans: list[dict], allow_emphasis: bool = True) -> tuple[str, float, bool, bool]:
    """Combine line spans into inline Markdown and return (md_text, max_size, all_bold, all_mono)."""
    if not spans:
        return "", 0.0, False, False

    max_size = 0.0
    non_space_chars = 0
    bold_chars = 0
    mono_chars = 0

    # Coalesce adjacent spans with identical style
    merged: list[tuple[str, bool, bool, bool]] = []
    for sp in spans:
        raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\t\xa0]+", " ", str(sp.get("text", "")))
        if not raw:
            continue
        size = float(sp.get("size", 11.0))
        if raw.strip() and size > max_size:
            max_size = size

        flags = int(sp.get("flags", 0))
        font_name = str(sp.get("font", "")).lower()
        is_bold = bool(flags & 16) or ("bold" in font_name) or ("semibold" in font_name) or ("w7" in font_name) or ("w6" in font_name)
        is_italic = bool(flags & 2) or ("italic" in font_name) or ("oblique" in font_name)
        is_mono = bool(flags & 8) or any(h in font_name for h in _MONO_HINTS)

        n_non_space = len(raw.strip())
        non_space_chars += n_non_space
        if is_bold:
            bold_chars += n_non_space
        if is_mono:
            mono_chars += n_non_space

        if merged and merged[-1][1:] == (is_bold, is_italic, is_mono):
            merged[-1] = (merged[-1][0] + raw, is_bold, is_italic, is_mono)
        else:
            merged.append((raw, is_bold, is_italic, is_mono))

    all_bold = non_space_chars > 0 and (bold_chars / non_space_chars) >= 0.85
    all_mono = non_space_chars > 0 and (mono_chars / non_space_chars) >= 0.85

    if not allow_emphasis or all_mono:
        plain = "".join(part[0] for part in merged)
        return plain, max_size, all_bold, all_mono

    parts: list[str] = []
    for text, b, it, mo in merged:
        # Don't wrap heading lines in ** if the entire line is uniform bold
        parts.append(_wrap_inline(text, b and not all_bold, it, mo))
    return "".join(parts), max_size, all_bold, all_mono


def _compute_body_font_size(doc: pymupdf.Document) -> float:
    """Compute character-weighted median font size across the PDF."""
    weights: Counter[float] = Counter()
    for page in doc:
        try:
            d = page.get_text("dict")
        except Exception:
            continue
        for block in d.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for sp in line.get("spans", []):
                    txt = str(sp.get("text", "")).strip()
                    if txt:
                        sz = round(float(sp.get("size", 11.0)) * 2.0) / 2.0
                        weights[sz] += len(txt)
    if not weights:
        return 11.0
    return weights.most_common(1)[0][0]


def _extract_tables_on_page(page: pymupdf.Page) -> list[tuple[float, float, tuple[float, float, float, float], str]]:
    results: list[tuple[float, float, tuple[float, float, float, float], str]] = []
    try:
        finder = page.find_tables()
        tables = finder.tables if finder else []
    except Exception:
        return results

    for tbl in tables:
        try:
            rows = tbl.extract()
            bbox = tuple(float(v) for v in tbl.bbox)
        except Exception:
            continue
        if not rows or len(rows) < 2:
            continue
        max_cols = max((len(r) for r in rows), default=0)
        if max_cols < 2:
            continue

        cleaned_rows: list[list[str]] = []
        has_any_text = False
        for r in rows:
            cells: list[str] = []
            for c_idx in range(max_cols):
                val = r[c_idx] if c_idx < len(r) else ""
                txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\t\xa0]+", " ", (val or "")).strip()
                txt = re.sub(r"\s*\n\s*", "<br>", txt)
                txt = txt.replace("|", r"\|")
                if txt:
                    has_any_text = True
                cells.append(txt)
            cleaned_rows.append(cells)

        if not has_any_text:
            continue

        md_lines = [
            "| " + " | ".join(cleaned_rows[0]) + " |",
            "| " + " | ".join(["---"] * max_cols) + " |",
        ]
        for row in cleaned_rows[1:]:
            md_lines.append("| " + " | ".join(row) + " |")
        results.append((bbox[1], bbox[0], bbox, "\n".join(md_lines)))
    return results


def _point_in_any_bbox(cx: float, cy: float, bboxes: list[tuple[float, float, float, float]]) -> bool:
    for x0, y0, x1, y1 in bboxes:
        if (x0 - 2.0) <= cx <= (x1 + 2.0) and (y0 - 2.0) <= cy <= (y1 + 2.0):
            return True
    return False


def _convert_text_block(block: dict, body_size: float) -> str:
    lines_raw = block.get("lines", [])
    if not lines_raw:
        return ""

    line_infos: list[tuple[str, str, float, bool, bool]] = []
    for ln in lines_raw:
        spans = ln.get("spans", [])
        plain = re.sub(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\t\xa0]+",
            " ",
            "".join(str(sp.get("text", "")) for sp in spans),
        ).rstrip()
        if not plain.strip():
            continue
        md_line, max_sz, all_bold, all_mono = _format_spans(spans, allow_emphasis=True)
        # Recompute emphasis-enabled line if not all bold
        if all_bold:
            plain_clean = plain.strip()
            md_line = plain_clean
        else:
            md_line = md_line.strip()
        line_infos.append((plain.strip(), md_line, max_sz, all_bold, all_mono))

    if not line_infos:
        return ""

    # 1. Monospace code block detection
    if all(info[4] for info in line_infos) and len(line_infos) >= 1:
        code_body = "\n".join(info[0] for info in line_infos)
        # Only emit fenced block if multi-line or clearly code-like; single inline word stays paragraph
        if len(line_infos) >= 2 or len(code_body) >= 24 or any(tok in code_body for tok in ("def ", "import ", "class ", "()", "{}", "=>", "return ")):
            fence = "```"
            while fence in code_body:
                fence += "`"
            return f"{fence}\n{code_body}\n{fence}"

    # 2. Heading detection (short single/two-line block significantly larger than body, or bold larger header)
    avg_max_sz = max(info[2] for info in line_infos)
    full_plain = " ".join(info[0] for info in line_infos).strip()
    ratio = avg_max_sz / max(6.0, body_size)
    is_short_heading_candidate = len(line_infos) <= 2 and len(full_plain) <= 120 and not full_plain.endswith((".", "다.", "요."))

    if len(line_infos) <= 2 and ratio >= 1.60 and len(full_plain) <= 140:
        return f"# {full_plain}"
    if len(line_infos) <= 2 and ratio >= 1.32 and len(full_plain) <= 140:
        return f"## {full_plain}"
    if is_short_heading_candidate and (ratio >= 1.15 or (ratio >= 1.04 and all(info[3] for info in line_infos))):
        return f"### {full_plain}"

    # 3. List / Checkbox block detection (per line)
    formatted_lines: list[str] = []
    list_line_count = 0
    for plain, md_line, _sz, all_bold, _mono in line_infos:
        # Restore bold wrapping for normal lines that happened to be completely bold
        rich = f"**{md_line}**" if (all_bold and not md_line.startswith("**")) else md_line

        m_chk_x = _CHECK_CHECKED_RE.match(plain)
        m_chk_u = _CHECK_UNCHECKED_RE.match(plain)
        m_bul = _BULLET_PREFIX_RE.match(plain)
        m_ord = _ORDERED_RE.match(plain)

        if m_chk_x:
            formatted_lines.append(f"- [x] {m_chk_x.group(1).strip()}")
            list_line_count += 1
        elif m_chk_u:
            formatted_lines.append(f"- [ ] {m_chk_u.group(1).strip()}")
            list_line_count += 1
        elif m_bul:
            formatted_lines.append(f"- {m_bul.group(1).strip()}")
            list_line_count += 1
        elif plain.startswith(("- ", "* ")):
            formatted_lines.append(f"- {plain[2:].strip()}")
            list_line_count += 1
        elif m_ord:
            formatted_lines.append(f"{m_ord.group(1)}. {m_ord.group(2).strip()}")
            list_line_count += 1
        else:
            formatted_lines.append(rich)

    if list_line_count > 0:
        return "\n".join(formatted_lines)

    # 4. Normal paragraph: join wrapped lines cleanly
    return " ".join(formatted_lines)


def _document_to_markdown(doc: pymupdf.Document, stem: str) -> tuple[str, int]:
    """Convert an opened PyMuPDF Document into editable Markdown."""
    if doc.needs_pass and not doc.authenticate(""):
        raise PdfImportError("암호로 보호된 PDF 파일은 변환할 수 없습니다.")

    page_count = len(doc)
    if page_count == 0:
        raise PdfImportError("페이지가 없는 빈 PDF 파일입니다.")

    body_size = _compute_body_font_size(doc)
    page_sections: list[str] = []

    for page in doc:
        tables = _extract_tables_on_page(page)
        table_bboxes = [t[2] for t in tables]

        items: list[tuple[float, float, str]] = [
            (y0, x0, md) for (y0, x0, _bbox, md) in tables
        ]

        try:
            page_dict = page.get_text("dict")
        except Exception:
            page_dict = {"blocks": []}

        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            bbox = block.get("bbox", (0.0, 0.0, 0.0, 0.0))
            cx = (float(bbox[0]) + float(bbox[2])) * 0.5
            cy = (float(bbox[1]) + float(bbox[3])) * 0.5
            if _point_in_any_bbox(cx, cy, table_bboxes):
                continue
            md_block = _convert_text_block(block, body_size)
            if md_block.strip():
                items.append((float(bbox[1]), float(bbox[0]), md_block))

        items.sort(key=lambda item: (round(item[0] / 4.0), item[1]))
        if items:
            merged_blocks: list[str] = []
            for _y, _x, blk_md in items:
                if (
                    merged_blocks
                    and merged_blocks[-1].startswith("```\n")
                    and merged_blocks[-1].endswith("\n```")
                    and blk_md.startswith("```\n")
                    and blk_md.endswith("\n```")
                ):
                    prev_body = merged_blocks[-1][4:-4]
                    cur_body = blk_md[4:-4]
                    merged_blocks[-1] = f"```\n{prev_body}\n{cur_body}\n```"
                else:
                    merged_blocks.append(blk_md)
            page_sections.append("\n\n".join(merged_blocks))

    if not page_sections:
        fallback = (
            f"# {stem}\n\n"
            "> 이 PDF 파일에는 추출 가능한 텍스트가 없습니다(스캔 이미지 PDF 등). "
            "아래에 내용을 직접 작성할 수 있습니다.\n"
        )
        return fallback, page_count

    full_md = "\n\n---\n\n".join(page_sections).rstrip() + "\n"
    return full_md, page_count


def pdf_bytes_to_markdown(pdf_bytes: bytes, source_name: str = "document.pdf") -> tuple[str, int]:
    """Convert in-memory PDF bytes (e.g., edited PdfTab buffer) into Markdown."""
    if not pdf_bytes:
        raise PdfImportError("빈 PDF 데이터입니다.")
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise PdfImportError(f"PDF 데이터를 읽을 수 없습니다: {exc}") from exc
    try:
        stem = Path(source_name).stem or "document"
        return _document_to_markdown(doc, stem)
    finally:
        doc.close()


def pdf_to_markdown(pdf_path: str | Path) -> tuple[str, int]:
    """Convert a PDF file into editable Markdown. Returns (markdown_text, page_count)."""
    path = Path(pdf_path)
    if not path.exists() or not path.is_file():
        raise PdfImportError(f"PDF 파일을 찾을 수 없습니다: {path}")

    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:
        raise PdfImportError(f"PDF 파일을 열 수 없습니다: {exc}") from exc

    try:
        return _document_to_markdown(doc, path.stem)
    finally:
        doc.close()
