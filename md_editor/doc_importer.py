"""Convert external document formats (PDF, Word DOCX, PowerPoint PPTX, HTML, CSV/TSV) into editable Markdown."""

from __future__ import annotations

import csv
import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup, NavigableString, Tag

from md_editor.office_viewer import (
    OFFICE_PPT_EXTENSIONS,
    OFFICE_VIEWER_EXTENSIONS,
    OFFICE_WORD_EXTENSIONS,
)
from md_editor.pdf_importer import PdfImportError, pdf_to_markdown


class DocImportError(RuntimeError):
    """Raised when an external document cannot be read or converted to Markdown."""


MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdown", ".mkd", ".mdx"}
CODE_TEXT_EXTENSIONS = {".sql", ".py", ".bat", ".cmd", ".json"}
CODE_EXT_TO_LANG = {".sql": "sql", ".py": "python", ".bat": "batch", ".cmd": "batch", ".json": "json"}
NATIVE_TEXT_EXTENSIONS = MARKDOWN_EXTENSIONS | {".txt"} | CODE_TEXT_EXTENSIONS
CONVERTIBLE_EXTENSIONS = {".pdf", ".docx", ".doc", ".pptx", ".ppt", ".html", ".htm", ".csv", ".tsv"}
ALL_OPEN_EXTENSIONS = NATIVE_TEXT_EXTENSIONS | CONVERTIBLE_EXTENSIONS


def encoding_display_label(encoding: str) -> str:
    labels = {
        "utf-16-le-bom": "UTF-16 LE",
        "utf-16-be-bom": "UTF-16 BE",
        "utf-16-le": "UTF-16 LE",
        "utf-16-be": "UTF-16 BE",
        "utf-32-le-bom": "UTF-32 LE",
        "utf-32-be-bom": "UTF-32 BE",
        "utf-8-sig": "UTF-8 BOM",
        "cp949": "CP949",
        "euc-kr": "EUC-KR",
        "utf-8": "UTF-8",
    }
    return labels.get((encoding or "utf-8").lower(), "UTF-8")


def read_text_with_meta(path: Path) -> tuple[str, str, str]:
    """Read text detecting BOM/BOM-less UTF-16, UTF-8, and Korean encodings plus EOL."""
    raw = path.read_bytes()
    decoded: Optional[str] = None
    encoding = "utf-8"

    bom_specs = (
        (b"\xff\xfe\x00\x00", "utf-32-le", "utf-32-le-bom"),
        (b"\x00\x00\xfe\xff", "utf-32-be", "utf-32-be-bom"),
        (b"\xff\xfe", "utf-16-le", "utf-16-le-bom"),
        (b"\xfe\xff", "utf-16-be", "utf-16-be-bom"),
        (b"\xef\xbb\xbf", "utf-8", "utf-8-sig"),
    )
    for bom, codec, key in bom_specs:
        if raw.startswith(bom):
            payload = raw[len(bom) :]
            try:
                decoded = payload.decode(codec)
            except UnicodeDecodeError:
                decoded = payload.decode(codec, errors="replace")
            encoding = key
            break

    if decoded is None:
        sample = raw[:4096]
        if b"\x00" in sample and len(raw) >= 2 and len(raw) % 2 == 0:
            pairs = len(sample) // 2
            even_nuls = sum(1 for i in range(0, pairs * 2, 2) if sample[i] == 0)
            odd_nuls = sum(1 for i in range(1, pairs * 2, 2) if sample[i] == 0)
            if pairs > 0 and odd_nuls * 4 >= pairs and odd_nuls > even_nuls * 3:
                try:
                    decoded = raw.decode("utf-16-le")
                    encoding = "utf-16-le"
                except UnicodeDecodeError:
                    decoded = None
            elif pairs > 0 and even_nuls * 4 >= pairs and even_nuls > odd_nuls * 3:
                try:
                    decoded = raw.decode("utf-16-be")
                    encoding = "utf-16-be"
                except UnicodeDecodeError:
                    decoded = None

    if decoded is None:
        for codec in ("utf-8", "cp949", "euc-kr"):
            try:
                decoded = raw.decode(codec)
                encoding = codec
                break
            except UnicodeDecodeError:
                continue

    if decoded is None:
        decoded = raw.decode("utf-8", errors="replace")
        encoding = "utf-8"

    line_ending = "\r\n" if "\r\n" in decoded else "\n"
    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    return normalized, encoding, line_ending


def write_text_with_meta(
    path: Path, text: str, encoding: str = "utf-8", line_ending: str = "\n"
) -> None:
    """Write text preserving the original BOM/encoding and line endings."""
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    out_text = norm.replace("\n", "\r\n") if line_ending == "\r\n" else norm
    enc = (encoding or "utf-8").lower()

    if enc == "utf-8-sig":
        payload = b"\xef\xbb\xbf" + out_text.encode("utf-8")
    elif enc == "utf-16-le-bom":
        payload = b"\xff\xfe" + out_text.encode("utf-16-le")
    elif enc == "utf-16-be-bom":
        payload = b"\xfe\xff" + out_text.encode("utf-16-be")
    elif enc == "utf-16-le":
        payload = out_text.encode("utf-16-le")
    elif enc == "utf-16-be":
        payload = out_text.encode("utf-16-be")
    elif enc == "utf-32-le-bom":
        payload = b"\xff\xfe\x00\x00" + out_text.encode("utf-32-le")
    elif enc == "utf-32-be-bom":
        payload = b"\x00\x00\xfe\xff" + out_text.encode("utf-32-be")
    elif enc in ("cp949", "euc-kr"):
        try:
            payload = out_text.encode(enc)
        except UnicodeEncodeError:
            payload = out_text.encode("utf-8")
    else:
        payload = out_text.encode("utf-8")

    path.write_bytes(payload)


def _read_text_with_fallback(path: Path) -> str:
    return read_text_with_meta(path)[0]


def _wrap_inline(text: str, left: str, right: str) -> str:
    if not text:
        return ""
    lead = len(text) - len(text.lstrip(" \t"))
    trail = len(text) - len(text.rstrip(" \t"))
    end = len(text) - trail
    core = text[lead:end]
    if not core:
        return text
    return f"{text[:lead]}{left}{core}{right}{text[end:]}"


def _escape_table_cell(text: str) -> str:
    cleaned = re.sub(r"\s*\n\s*", "<br>", (text or "").strip())
    return cleaned.replace("|", r"\|")


# ---------------------------------------------------------------------------
# Word (.docx) -> Markdown
# ---------------------------------------------------------------------------


def _docx_heading_level(style_name: str, p_el) -> int:
    from docx.oxml.ns import qn

    low = (style_name or "").strip().lower()
    if low == "title":
        return 1
    if low == "subtitle":
        return 2
    m = re.match(r"heading\s*([1-6])", low)
    if m:
        return int(m.group(1))
    m_ko = re.match(r"제목\s*([1-6])", low)
    if m_ko:
        return int(m_ko.group(1))
    if p_el is not None:
        pPr = p_el.find(qn("w:pPr"))
        if pPr is not None:
            ol = pPr.find(qn("w:outlineLvl"))
            if ol is not None:
                val = ol.get(qn("w:val"))
                if val is not None and val.isdigit():
                    lvl = int(val) + 1
                    if 1 <= lvl <= 6:
                        return lvl
    return 0


def _docx_run_to_md(run_obj, is_heading: bool = False, in_link: bool = False) -> str:
    txt = run_obj.text or ""
    if not txt:
        return ""

    font_name = (run_obj.font.name or "").lower()
    is_mono = any(tok in font_name for tok in ("consolas", "courier", "mono", "d2coding"))
    if is_mono and "`" not in txt:
        return f"`{txt}`"

    rendered = txt
    if run_obj.italic:
        rendered = _wrap_inline(rendered, "*", "*")
    if run_obj.bold and not is_heading:
        rendered = _wrap_inline(rendered, "**", "**")
    if run_obj.font.strike:
        rendered = _wrap_inline(rendered, "~~", "~~")
    if run_obj.font.highlight_color is not None:
        rendered = _wrap_inline(rendered, "==", "==")
    if run_obj.underline and not in_link:
        rendered = _wrap_inline(rendered, "<u>", "</u>")
    return rendered


def _docx_paragraph_inline_md(paragraph, doc, is_heading: bool = False) -> str:
    from docx.oxml.ns import qn
    from docx.text.run import Run

    parts: list[str] = []
    for child in paragraph._p:
        tag = child.tag
        if tag == qn("w:r"):
            r = Run(child, paragraph)
            parts.append(_docx_run_to_md(r, is_heading=is_heading, in_link=False))
        elif tag == qn("w:hyperlink"):
            r_id = child.get(qn("r:id"))
            href = ""
            if r_id and r_id in doc.part.rels:
                href = doc.part.rels[r_id].target_ref or ""
            link_parts: list[str] = []
            for sub in child:
                if sub.tag == qn("w:r"):
                    r = Run(sub, paragraph)
                    link_parts.append(_docx_run_to_md(r, is_heading=is_heading, in_link=True))
            link_text = "".join(link_parts).strip()
            if href and link_text:
                parts.append(f"[{link_text}]({href})")
            elif link_text:
                parts.append(link_text)
    return "".join(parts)


def docx_to_markdown(docx_path: str | Path) -> tuple[str, str]:
    """Convert a .docx file to Markdown, returning (markdown_text, summary_label)."""
    p = Path(docx_path)
    if not p.exists() or not p.is_file():
        raise DocImportError(f"Word 파일을 찾을 수 없습니다: {p}")

    try:
        import docx
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        document = docx.Document(str(p))
    except Exception as exc:
        raise DocImportError(f"Word(.docx) 파일을 여는 데 실패했습니다: {exc}") from exc

    sections: list[str] = []
    list_buf: list[str] = []
    para_count = 0
    table_count = 0

    def _flush_list() -> None:
        if list_buf:
            sections.append("\n".join(list_buf))
            list_buf.clear()

    body = document.element.body
    ordered_idx = 0
    for child in body:
        if child.tag == qn("w:p"):
            para = Paragraph(child, document)
            para_count += 1
            style_name = para.style.name if para.style else ""
            h_level = _docx_heading_level(style_name, child)
            inline = _docx_paragraph_inline_md(para, document, is_heading=(h_level > 0)).strip()

            pPr = child.find(qn("w:pPr"))
            has_num = pPr is not None and pPr.find(qn("w:numPr")) is not None
            low_style = (style_name or "").lower()

            # Horizontal rule check (empty paragraph with bottom border)
            if not inline and pPr is not None and pPr.find(qn("w:pBdr")) is not None:
                _flush_list()
                sections.append("---")
                ordered_idx = 0
                continue

            if not inline:
                continue

            if h_level > 0:
                _flush_list()
                ordered_idx = 0
                sections.append(f"{'#' * min(6, h_level)} {inline}")
            elif inline.startswith("☑ "):
                ordered_idx = 0
                list_buf.append(f"- [x] {inline[2:].strip()}")
            elif inline.startswith("☐ "):
                ordered_idx = 0
                list_buf.append(f"- [ ] {inline[2:].strip()}")
            elif has_num or "list" in low_style:
                is_num = "number" in low_style
                if is_num:
                    ordered_idx += 1
                    list_buf.append(f"{ordered_idx}. {inline}")
                else:
                    ordered_idx = 0
                    list_buf.append(f"- {inline}")
            else:
                _flush_list()
                ordered_idx = 0
                sections.append(inline)

        elif child.tag == qn("w:tbl"):
            _flush_list()
            ordered_idx = 0
            tbl = Table(child, document)
            rows = tbl.rows
            if not rows:
                continue
            table_count += 1
            matrix: list[list[str]] = []
            max_cols = 0
            for row in rows:
                row_vals = [_escape_table_cell(cell.text) for cell in row.cells]
                max_cols = max(max_cols, len(row_vals))
                matrix.append(row_vals)
            if max_cols == 0:
                continue
            for r in matrix:
                while len(r) < max_cols:
                    r.append("")
            t_lines = ["| " + " | ".join(matrix[0]) + " |"]
            t_lines.append("| " + " | ".join(["---"] * max_cols) + " |")
            for row_vals in matrix[1:]:
                t_lines.append("| " + " | ".join(row_vals) + " |")
            sections.append("\n".join(t_lines))

    _flush_list()
    md_out = "\n\n".join(s for s in sections if s.strip()).strip()
    if md_out:
        md_out += "\n"
    summary = f"문단 {para_count}개"
    if table_count:
        summary += f", 표 {table_count}개"
    return md_out, summary


# ---------------------------------------------------------------------------
# HTML (.html / .htm) -> Markdown
# ---------------------------------------------------------------------------


def _html_inline_to_md(node: Tag | NavigableString) -> str:
    if isinstance(node, NavigableString):
        txt = str(node)
        txt = re.sub(r"[ \t]*\r?\n[ \t]*", " ", txt)
        return txt
    if not isinstance(node, Tag):
        return ""

    tag = node.name.lower()
    if tag == "br":
        return "  \n"
    if tag == "img":
        alt = str(node.get("alt") or "")
        src = str(node.get("src") or "")
        return f"![{alt}]({src})" if src else ""

    inner = "".join(_html_inline_to_md(ch) for ch in node.children)
    if tag in ("strong", "b"):
        return _wrap_inline(inner, "**", "**")
    if tag in ("em", "i"):
        return _wrap_inline(inner, "*", "*")
    if tag in ("del", "s", "strike"):
        return _wrap_inline(inner, "~~", "~~")
    if tag == "u":
        return _wrap_inline(inner, "<u>", "</u>")
    if tag == "mark":
        return _wrap_inline(inner, "==", "==")
    if tag == "code":
        code_txt = node.get_text()
        if "`" in code_txt:
            return f"`` {code_txt} ``"
        return f"`{code_txt}`"
    if tag == "a":
        href = str(node.get("href") or "").strip()
        label = inner.strip() or href
        return f"[{label}]({href})" if href else label
    return inner


def _html_list_to_md(list_tag: Tag, depth: int = 0) -> str:
    is_ordered = list_tag.name.lower() == "ol"
    lines: list[str] = []
    idx = 0
    indent = "  " * depth
    for child in list_tag.children:
        if not isinstance(child, Tag) or child.name.lower() != "li":
            continue
        idx += 1
        inline_parts: list[str] = []
        sublists: list[Tag] = []
        chk_prefix = ""
        checkbox = child.find("input", attrs={"type": "checkbox"}, recursive=False)
        if checkbox is not None:
            chk_prefix = "[x] " if checkbox.has_attr("checked") else "[ ] "

        for li_ch in child.children:
            if isinstance(li_ch, Tag) and li_ch.name.lower() in ("ul", "ol"):
                sublists.append(li_ch)
            elif isinstance(li_ch, Tag) and li_ch.name.lower() == "input":
                continue
            elif isinstance(li_ch, Tag) and li_ch.name.lower() == "p":
                sub_chk = li_ch.find("input", attrs={"type": "checkbox"}, recursive=False)
                if sub_chk is not None and not chk_prefix:
                    chk_prefix = "[x] " if sub_chk.has_attr("checked") else "[ ] "
                for p_ch in li_ch.children:
                    if isinstance(p_ch, Tag) and p_ch.name.lower() in ("ul", "ol"):
                        sublists.append(p_ch)
                    elif isinstance(p_ch, Tag) and p_ch.name.lower() == "input":
                        continue
                    else:
                        inline_parts.append(_html_inline_to_md(p_ch))
            else:
                inline_parts.append(_html_inline_to_md(li_ch))

        text_line = "".join(inline_parts).strip()
        if chk_prefix:
            bullet = f"- {chk_prefix}"
        elif is_ordered:
            bullet = f"{idx}. "
        else:
            bullet = "- "
        lines.append(f"{indent}{bullet}{text_line}".rstrip())
        for sub in sublists:
            sub_md = _html_list_to_md(sub, depth=depth + 1)
            if sub_md:
                lines.append(sub_md)
    return "\n".join(lines)


def _html_blocks_to_sections(container: Tag) -> list[str]:
    sections: list[str] = []
    for child in container.children:
        if isinstance(child, NavigableString):
            txt = re.sub(r"\s+", " ", str(child)).strip()
            if txt:
                sections.append(txt)
            continue
        if not isinstance(child, Tag):
            continue

        tag = child.name.lower()
        if tag in ("script", "style", "noscript", "head", "svg"):
            continue
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lvl = int(tag[1])
            txt = "".join(_html_inline_to_md(c) for c in child.children).strip()
            if txt:
                sections.append(f"{'#' * lvl} {txt}")
        elif tag == "p":
            txt = "".join(_html_inline_to_md(c) for c in child.children).strip()
            if txt:
                sections.append(txt)
        elif tag == "hr":
            sections.append("---")
        elif tag == "pre":
            code_tag = child.find("code")
            lang = ""
            if code_tag:
                for cls in (code_tag.get("class") or []):
                    if cls.startswith("language-"):
                        lang = cls[len("language-"):]
                        break
                code_text = code_tag.get_text()
            else:
                code_text = child.get_text()
            code_text = code_text.rstrip("\n")
            sections.append(f"```{lang}\n{code_text}\n```")
        elif tag == "blockquote":
            sub = _html_blocks_to_sections(child)
            if sub:
                q_lines = []
                for blk in sub:
                    for ln in blk.splitlines():
                        q_lines.append(f"> {ln}" if ln else ">")
                sections.append("\n".join(q_lines))
        elif tag in ("ul", "ol"):
            l_md = _html_list_to_md(child)
            if l_md:
                sections.append(l_md)
        elif tag == "table":
            rows_trs = child.find_all("tr")
            matrix: list[list[str]] = []
            max_cols = 0
            for tr in rows_trs:
                cells = tr.find_all(["th", "td"], recursive=False)
                if not cells:
                    continue
                vals = [_escape_table_cell("".join(_html_inline_to_md(c) for c in cell.children)) for cell in cells]
                max_cols = max(max_cols, len(vals))
                matrix.append(vals)
            if matrix and max_cols > 0:
                for r in matrix:
                    while len(r) < max_cols:
                        r.append("")
                t_lines = ["| " + " | ".join(matrix[0]) + " |"]
                t_lines.append("| " + " | ".join(["---"] * max_cols) + " |")
                for r in matrix[1:]:
                    t_lines.append("| " + " | ".join(r) + " |")
                sections.append("\n".join(t_lines))
        else:
            sections.extend(_html_blocks_to_sections(child))
    return sections


def html_to_markdown(html_path: str | Path) -> tuple[str, str]:
    """Convert a .html/.htm file to Markdown, returning (markdown_text, summary_label)."""
    p = Path(html_path)
    if not p.exists() or not p.is_file():
        raise DocImportError(f"HTML 파일을 찾을 수 없습니다: {p}")

    html_text = _read_text_with_fallback(p)
    soup = BeautifulSoup(html_text, "html.parser")
    root = soup.body if soup.body else soup
    sections = _html_blocks_to_sections(root)
    md_out = "\n\n".join(s for s in sections if s.strip()).strip()
    if md_out:
        md_out += "\n"
    return md_out, f"HTML 블록 {len(sections)}개"


# ---------------------------------------------------------------------------
# CSV / TSV -> Markdown Table
# ---------------------------------------------------------------------------


def csv_to_markdown(csv_path: str | Path) -> tuple[str, str]:
    """Convert a .csv or .tsv file into a Markdown heading + GFM pipe table."""
    p = Path(csv_path)
    if not p.exists() or not p.is_file():
        raise DocImportError(f"CSV/TSV 파일을 찾을 수 없습니다: {p}")

    text = _read_text_with_fallback(p)
    delimiter = "\t" if p.suffix.lower() == ".tsv" else ","
    if p.suffix.lower() == ".csv" and text.strip():
        sample = "\n".join(text.splitlines()[:10])
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return f"# {p.stem}\n\n_(빈 표 파일)_\n", "0행"

    max_cols = max(len(r) for r in rows)
    norm_rows: list[list[str]] = []
    for r in rows:
        padded = [_escape_table_cell(c) for c in r] + [""] * (max_cols - len(r))
        norm_rows.append(padded)

    lines = [
        f"# {p.stem}",
        "",
        "| " + " | ".join(norm_rows[0]) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    for row_vals in norm_rows[1:]:
        lines.append("| " + " | ".join(row_vals) + " |")
    return "\n".join(lines) + "\n", f"{len(norm_rows)}행 × {max_cols}열"


# ---------------------------------------------------------------------------
# PowerPoint (.pptx) -> Markdown (stdlib zipfile + xml.etree.ElementTree)
# ---------------------------------------------------------------------------


_PPTX_SKIP_PH_TYPES = {"sldnum", "ftr", "dt", "hdr"}


def _xml_local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _xml_attr(el: ET.Element, local_name: str) -> Optional[str]:
    if local_name in el.attrib:
        return el.attrib[local_name]
    for k, v in el.attrib.items():
        if _xml_local(k) == local_name:
            return v
    return None


def _xml_children(el: ET.Element, local_name: str) -> list[ET.Element]:
    return [ch for ch in el if _xml_local(ch.tag) == local_name]


def _xml_child(el: ET.Element, local_name: str) -> Optional[ET.Element]:
    for ch in el:
        if _xml_local(ch.tag) == local_name:
            return ch
    return None


def _parse_ooxml_rels(zf: zipfile.ZipFile, rels_path: str, base_dir: str) -> tuple[dict[str, str], Optional[str]]:
    """Parse OOXML .rels file into (id -> target map, notesSlide normalized path)."""
    names_ci = {n.lower(): n for n in zf.namelist()}
    actual = names_ci.get(rels_path.lower())
    if not actual:
        return {}, None
    try:
        root = ET.fromstring(zf.read(actual))
    except ET.ParseError:
        return {}, None
    targets: dict[str, str] = {}
    notes_path: Optional[str] = None
    for rel in _xml_children(root, "Relationship"):
        rid = _xml_attr(rel, "Id") or ""
        target = (_xml_attr(rel, "Target") or "").strip()
        rel_type = (_xml_attr(rel, "Type") or "").strip()
        target_mode = (_xml_attr(rel, "TargetMode") or "").strip().lower()
        if not rid or not target:
            continue
        if target_mode == "external" or re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", target):
            targets[rid] = target
        else:
            norm = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(base_dir, target))
            targets[rid] = norm
            if rel_type.endswith("/notesSlide") and notes_path is None:
                notes_path = norm
    return targets, notes_path


def _resolve_pptx_slide_paths(zf: zipfile.ZipFile) -> list[str]:
    names_ci = {n.lower(): n for n in zf.namelist()}
    pres_actual = names_ci.get("ppt/presentation.xml")
    if pres_actual:
        pres_rels, _ = _parse_ooxml_rels(zf, "ppt/_rels/presentation.xml.rels", "ppt")
        try:
            pres_root = ET.fromstring(zf.read(pres_actual))
            sld_id_lst = _xml_child(pres_root, "sldIdLst")
            if sld_id_lst is not None:
                ordered: list[str] = []
                for sld_id in _xml_children(sld_id_lst, "sldId"):
                    rid = _xml_attr(sld_id, "id")
                    # Prefer r:id (namespaced) over numeric slide id attribute
                    r_id = None
                    for k, v in sld_id.attrib.items():
                        if "}" in k and _xml_local(k) == "id":
                            r_id = v
                            break
                    target = pres_rels.get(r_id or "") or pres_rels.get(rid or "")
                    if target and target.lower() in names_ci:
                        ordered.append(names_ci[target.lower()])
                if ordered:
                    return ordered
        except ET.ParseError:
            pass

    fallback: list[tuple[int, str]] = []
    for name in zf.namelist():
        m = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name, flags=re.IGNORECASE)
        if m:
            fallback.append((int(m.group(1)), name))
    fallback.sort(key=lambda item: item[0])
    return [n for _, n in fallback]


def _pptx_run_to_md(run_el: ET.Element, hlink_map: dict[str, str], is_heading: bool = False) -> str:
    t_el = _xml_child(run_el, "t")
    txt = t_el.text if (t_el is not None and t_el.text is not None) else ""
    if not txt:
        return ""
    r_pr = _xml_child(run_el, "rPr")
    href = ""
    rendered = txt
    if r_pr is not None:
        hlink = _xml_child(r_pr, "hlinkClick")
        if hlink is not None:
            for k, v in hlink.attrib.items():
                if _xml_local(k) == "id" and v in hlink_map:
                    cand = hlink_map[v]
                    if cand.lower().startswith(("http://", "https://", "mailto:")):
                        href = cand
                    break
        italic = (_xml_attr(r_pr, "i") or "") in ("1", "true", "on")
        bold = (_xml_attr(r_pr, "b") or "") in ("1", "true", "on")
        strike_val = (_xml_attr(r_pr, "strike") or "").lower()
        strike = strike_val not in ("", "nostrike")
        u_val = (_xml_attr(r_pr, "u") or "").lower()
        underline = u_val not in ("", "none")

        if italic:
            rendered = _wrap_inline(rendered, "*", "*")
        if bold and not is_heading:
            rendered = _wrap_inline(rendered, "**", "**")
        if strike:
            rendered = _wrap_inline(rendered, "~~", "~~")
        if underline and not href:
            rendered = _wrap_inline(rendered, "<u>", "</u>")
    if href:
        return f"[{rendered.strip() or href}]({href})"
    return rendered


def _pptx_paragraph_to_md(
    p_el: ET.Element,
    hlink_map: dict[str, str],
    *,
    is_heading: bool = False,
    allow_body_bullet_default: bool = False,
) -> tuple[str, str]:
    """Return (text_or_md_line, raw_plain_text) for a DrawingML a:p element."""
    parts: list[str] = []
    plain_parts: list[str] = []
    for ch in p_el:
        loc = _xml_local(ch.tag)
        if loc in ("r", "fld"):
            t_el = _xml_child(ch, "t")
            if t_el is not None and t_el.text:
                plain_parts.append(t_el.text)
            parts.append(_pptx_run_to_md(ch, hlink_map, is_heading=is_heading))
        elif loc == "br":
            plain_parts.append("\n")
            parts.append("  \n")
    raw_plain = "".join(plain_parts).strip()
    inline = "".join(parts).strip()
    if not inline:
        return "", ""
    if is_heading:
        return inline, raw_plain

    p_pr = _xml_child(p_el, "pPr")
    lvl = 0
    prefix = ""
    if p_pr is not None:
        lvl_str = _xml_attr(p_pr, "lvl") or "0"
        if lvl_str.isdigit():
            lvl = max(0, min(6, int(lvl_str)))
        indent = "  " * lvl
        if _xml_child(p_pr, "buNone") is not None:
            prefix = indent
        elif _xml_child(p_pr, "buAutoNum") is not None:
            prefix = f"{indent}1. "
        elif _xml_child(p_pr, "buChar") is not None or _xml_child(p_pr, "buBlip") is not None or lvl > 0:
            prefix = f"{indent}- "
        elif allow_body_bullet_default:
            prefix = f"{indent}- "
    elif allow_body_bullet_default:
        prefix = "- "
    return f"{prefix}{inline}", raw_plain


def _pptx_placeholder_type(sp_el: ET.Element) -> str:
    nv_sp_pr = _xml_child(sp_el, "nvSpPr")
    if nv_sp_pr is None:
        return ""
    nv_pr = _xml_child(nv_sp_pr, "nvPr")
    if nv_pr is None:
        return ""
    ph = _xml_child(nv_pr, "ph")
    if ph is None:
        return ""
    return (_xml_attr(ph, "type") or "body").strip().lower()


def _pptx_table_to_md(tbl_el: ET.Element, hlink_map: dict[str, str]) -> str:
    matrix: list[list[str]] = []
    max_cols = 0
    for tr in _xml_children(tbl_el, "tr"):
        row_vals: list[str] = []
        for tc in _xml_children(tr, "tc"):
            tx_body = _xml_child(tc, "txBody")
            cell_lines: list[str] = []
            if tx_body is not None:
                for p_el in _xml_children(tx_body, "p"):
                    line, _ = _pptx_paragraph_to_md(p_el, hlink_map, is_heading=False, allow_body_bullet_default=False)
                    if line:
                        cell_lines.append(line)
            row_vals.append(_escape_table_cell("\n".join(cell_lines)))
        if row_vals:
            max_cols = max(max_cols, len(row_vals))
            matrix.append(row_vals)
    if not matrix or max_cols == 0:
        return ""
    for row in matrix:
        while len(row) < max_cols:
            row.append("")
    out = ["| " + " | ".join(matrix[0]) + " |", "| " + " | ".join(["---"] * max_cols) + " |"]
    for row in matrix[1:]:
        out.append("| " + " | ".join(row) + " |")
    return "\n".join(out)


def _walk_pptx_shapes(
    container: ET.Element,
    hlink_map: dict[str, str],
    titles: list[str],
    subtitles: list[str],
    blocks: list[str],
    counts: dict[str, int],
) -> None:
    for child in container:
        loc = _xml_local(child.tag)
        if loc == "grpSp":
            _walk_pptx_shapes(child, hlink_map, titles, subtitles, blocks, counts)
        elif loc == "sp":
            ph_type = _pptx_placeholder_type(child)
            if ph_type in _PPTX_SKIP_PH_TYPES:
                continue
            tx_body = _xml_child(child, "txBody")
            if tx_body is None:
                continue
            if ph_type in ("title", "ctrtitle"):
                t_parts: list[str] = []
                for p_el in _xml_children(tx_body, "p"):
                    _, plain = _pptx_paragraph_to_md(p_el, hlink_map, is_heading=True)
                    if plain:
                        t_parts.append(plain.replace("\n", " "))
                if t_parts:
                    titles.append(" ".join(t_parts).strip())
            elif ph_type == "subtitle":
                for p_el in _xml_children(tx_body, "p"):
                    line, _ = _pptx_paragraph_to_md(p_el, hlink_map, is_heading=True)
                    if line:
                        subtitles.append(line)
            else:
                is_body_ph = ph_type == "body"
                para_lines: list[str] = []
                for p_el in _xml_children(tx_body, "p"):
                    line, _ = _pptx_paragraph_to_md(
                        p_el,
                        hlink_map,
                        is_heading=False,
                        allow_body_bullet_default=is_body_ph,
                    )
                    if line:
                        para_lines.append(line)
                if para_lines:
                    blocks.append("\n".join(para_lines))
        elif loc == "graphicFrame":
            for desc in child.iter():
                if _xml_local(desc.tag) == "tbl":
                    tbl_md = _pptx_table_to_md(desc, hlink_map)
                    if tbl_md:
                        blocks.append(tbl_md)
                        counts["tables"] += 1


def pptx_to_markdown(pptx_path: str | Path) -> tuple[str, str]:
    """Convert a .pptx file into structured Markdown slides (titles, bullets, tables, notes)."""
    p = Path(pptx_path)
    if not p.exists() or not p.is_file():
        raise DocImportError(f"PowerPoint 파일을 찾을 수 없습니다: {p}")
    if p.suffix.lower() == ".ppt":
        raise DocImportError(
            ".ppt(구형 바이너리 PowerPoint) 형식은 직접 열 수 없습니다. PowerPoint에서 .pptx로 저장한 뒤 열어 주세요."
        )

    try:
        zf = zipfile.ZipFile(p, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise DocImportError(f"PowerPoint(.pptx) 파일을 여는 데 실패했습니다: {exc}") from exc

    with zf:
        slide_paths = _resolve_pptx_slide_paths(zf)
        if not slide_paths:
            raise DocImportError("슬라이드를 찾을 수 없는 PowerPoint(.pptx) 파일입니다.")

        names_ci = {n.lower(): n for n in zf.namelist()}
        slide_sections: list[str] = []
        counts = {"tables": 0, "notes": 0}

        for idx, s_path in enumerate(slide_paths, start=1):
            try:
                slide_root = ET.fromstring(zf.read(s_path))
            except ET.ParseError as exc:
                raise DocImportError(f"슬라이드 {idx} XML을 해석할 수 없습니다: {exc}") from exc

            base = posixpath.basename(s_path)
            s_dir = posixpath.dirname(s_path)
            rels_path = posixpath.join(s_dir, "_rels", f"{base}.rels")
            hlink_map, notes_path = _parse_ooxml_rels(zf, rels_path, s_dir)

            titles: list[str] = []
            subtitles: list[str] = []
            blocks: list[str] = []
            c_sld = _xml_child(slide_root, "cSld")
            sp_tree = _xml_child(c_sld, "spTree") if c_sld is not None else None
            if sp_tree is not None:
                _walk_pptx_shapes(sp_tree, hlink_map, titles, subtitles, blocks, counts)

            title_text = titles[0] if titles else ""
            header = f"## 슬라이드 {idx} — {title_text}" if title_text else f"## 슬라이드 {idx}"
            parts: list[str] = [header]
            for extra_t in titles[1:]:
                parts.append(f"### {extra_t}")
            for sub in subtitles:
                parts.append(f"### {sub}")
            parts.extend(blocks)

            # Speaker notes
            if notes_path and notes_path.lower() in names_ci:
                try:
                    notes_root = ET.fromstring(zf.read(names_ci[notes_path.lower()]))
                    notes_c = _xml_child(notes_root, "cSld")
                    notes_tree = _xml_child(notes_c, "spTree") if notes_c is not None else None
                    note_lines: list[str] = []
                    if notes_tree is not None:
                        for sp in notes_tree.iter():
                            if _xml_local(sp.tag) != "sp":
                                continue
                            ph_type = _pptx_placeholder_type(sp)
                            if ph_type in {"sldnum", "sldimg", "hdr", "ftr", "dt"}:
                                continue
                            tx = _xml_child(sp, "txBody")
                            if tx is None:
                                continue
                            for p_el in _xml_children(tx, "p"):
                                _, plain = _pptx_paragraph_to_md(p_el, {}, is_heading=True)
                                if plain:
                                    note_lines.extend(plain.splitlines())
                    if note_lines:
                        quoted = "\n".join(f"> {ln}" if ln else ">" for ln in note_lines)
                        parts.append(f"> **발표자 노트**\n{quoted}")
                        counts["notes"] += 1
                except ET.ParseError:
                    pass

            slide_sections.append("\n\n".join(parts))

    body = "\n\n---\n\n".join(slide_sections)
    md_out = f"# {p.stem}\n\n{body}\n"
    summary = f"슬라이드 {len(slide_paths)}장"
    if counts["tables"]:
        summary += f", 표 {counts['tables']}개"
    if counts["notes"]:
        summary += f", 발표자 노트 {counts['notes']}개"
    return md_out, summary


# ---------------------------------------------------------------------------
# Unified Importer Entry Point
# ---------------------------------------------------------------------------


def import_document_to_markdown(path: str | Path) -> tuple[str, str, str]:
    """Convert PDF/DOCX/PPTX/HTML/CSV/TSV to (markdown_text, badge_label, summary_text)."""
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise DocImportError(f"파일을 찾을 수 없습니다: {p}")

    ext = p.suffix.lower()
    if ext == ".pdf":
        try:
            md_text, pages = pdf_to_markdown(p)
        except PdfImportError as exc:
            raise DocImportError(str(exc)) from exc
        return md_text, "PDF", f"{pages}쪽"
    if ext == ".docx":
        md_text, summary = docx_to_markdown(p)
        return md_text, "Word", summary
    if ext == ".doc":
        raise DocImportError(
            ".doc(구형 바이너리 Word) 형식은 마크다운으로 직접 변환할 수 없습니다. "
            "MS Word 또는 LibreOffice가 설치된 PC에서 PDF 뷰어로 열거나, Word에서 .docx로 저장한 뒤 열어 주세요."
        )
    if ext == ".pptx":
        md_text, summary = pptx_to_markdown(p)
        return md_text, "PowerPoint", summary
    if ext == ".ppt":
        raise DocImportError(
            ".ppt(구형 바이너리 PowerPoint) 형식은 마크다운으로 직접 변환할 수 없습니다. "
            "MS PowerPoint 또는 LibreOffice가 설치된 PC에서 PDF 뷰어로 열거나, PowerPoint에서 .pptx로 저장한 뒤 열어 주세요."
        )
    if ext in (".html", ".htm"):
        md_text, summary = html_to_markdown(p)
        return md_text, "HTML", summary
    if ext in (".csv", ".tsv"):
        md_text, summary = csv_to_markdown(p)
        return md_text, ext.lstrip(".").upper(), summary

    raise DocImportError(f"변환을 지원하지 않는 파일 형식입니다: {p.suffix}")
