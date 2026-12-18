"""Export documents to standalone HTML, plain TXT, Word DOCX, high-res PDF, or Print."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup, NavigableString, Tag
from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QColor, QPageLayout, QPageSize, QTextCursor, QTextDocument
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import QDialog, QWidget

from md_editor.md_codec import (
    BLOCK_KIND_CODE,
    BLOCK_KIND_HR,
    BLOCK_KIND_QUOTE,
    PROP_BLOCK_KIND,
    TypographyConfig,
    markdown_to_document,
    markdown_to_html_fragment,
    markdown_to_standalone_html,
)
from md_editor.themes import LIGHT_PALETTE, ThemePalette


def export_html(
    md_text: str,
    output_path: str | Path,
    title: str,
    palette: ThemePalette,
    typo: TypographyConfig,
) -> Path:
    """Write a self-contained HTML5 file with embedded styling."""
    out = Path(output_path)
    html_str = markdown_to_standalone_html(
        md_text=md_text,
        title=title,
        palette=palette,
        typo=typo,
        for_print=False,
    )
    out.write_text(html_str, encoding="utf-8")
    return out


def export_txt(text: str, output_path: str | Path) -> Path:
    """Write clean UTF-8 plain text (.txt) to disk."""
    out = Path(output_path)
    out.write_text(text or "", encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Word (.docx) Exporter
# ---------------------------------------------------------------------------


def _docx_set_run_font(run, font_name: str, pt_size: Optional[float] = None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = font_name
    if pt_size is not None:
        run.font.size = Pt(pt_size)

    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:eastAsia"), font_name)
    rFonts.set(qn("w:cs"), font_name)


def _docx_shade_paragraph(paragraph, fill_hex: str, left_border_hex: Optional[str] = None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex.lstrip("#"))
    pPr.append(shd)

    if left_border_hex:
        pBdr = OxmlElement("w:pBdr")
        left = OxmlElement("w:left")
        left.set(qn("w:val"), "single")
        left.set(qn("w:sz"), "18")
        left.set(qn("w:space"), "8")
        left.set(qn("w:color"), left_border_hex.lstrip("#"))
        pBdr.append(left)
        pPr.append(pBdr)


def _docx_bottom_border_paragraph(paragraph, color_hex: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color_hex.lstrip("#"))
    pBdr.append(bottom)
    pPr.append(pBdr)


def _docx_shade_cell(cell, fill_hex: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex.lstrip("#"))
    tcPr.append(shd)


def _docx_add_inline_nodes(
    paragraph,
    node: Tag | NavigableString,
    ui_font: str,
    code_font: str,
    base_pt: Optional[float],
    base_dir: Optional[str],
    bold: bool = False,
    italic: bool = False,
    strike: bool = False,
    color_rgb: Optional[tuple[int, int, int]] = None,
    underline: bool = False,
    highlight: bool = False,
) -> None:
    from docx.enum.text import WD_COLOR_INDEX
    from docx.shared import Inches, RGBColor

    for child in node.children:
        if isinstance(child, NavigableString):
            txt = str(child)
            if "\n" in txt:
                txt = re.sub(r"[ \t]*\n[ \t]*", " ", txt)
            if txt:
                run = paragraph.add_run(txt)
                run.bold = bold or None
                run.italic = italic or None
                run.font.strike = strike or None
                run.underline = underline or None
                if highlight:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
                if color_rgb:
                    run.font.color.rgb = RGBColor(*color_rgb)
                _docx_set_run_font(run, ui_font, base_pt)
            continue

        if not isinstance(child, Tag):
            continue

        tag = child.name.lower()
        if tag == "br":
            paragraph.add_run().add_break()
        elif tag in ("strong", "b"):
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=True, italic=italic, strike=strike, color_rgb=color_rgb, underline=underline, highlight=highlight,
            )
        elif tag in ("em", "i"):
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=bold, italic=True, strike=strike, color_rgb=color_rgb, underline=underline, highlight=highlight,
            )
        elif tag in ("del", "s", "strike"):
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=bold, italic=italic, strike=True, color_rgb=color_rgb, underline=underline, highlight=highlight,
            )
        elif tag == "u":
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=bold, italic=italic, strike=strike, color_rgb=color_rgb, underline=True, highlight=highlight,
            )
        elif tag == "mark":
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=bold, italic=italic, strike=strike, color_rgb=color_rgb, underline=underline, highlight=True,
            )
        elif tag == "code":
            run = paragraph.add_run(child.get_text())
            run.bold = bold or None
            run.italic = italic or None
            run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
            code_pt = max(8.5, (base_pt or 11.0) * 0.92)
            _docx_set_run_font(run, code_font, code_pt)
        elif tag == "a":
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=bold, italic=italic, strike=strike,
                color_rgb=(0x25, 0x63, 0xEB), underline=True, highlight=highlight,
            )
        elif tag == "img":
            src = child.get("src", "")
            alt = child.get("alt", "")
            inserted = False
            if src and not src.startswith(("http://", "https://", "data:")):
                cand = Path(src)
                if not cand.is_absolute() and base_dir:
                    cand = Path(base_dir) / cand
                if cand.exists() and cand.is_file():
                    try:
                        run = paragraph.add_run()
                        run.add_picture(str(cand), width=Inches(5.5))
                        inserted = True
                    except Exception:
                        inserted = False
            if not inserted:
                run = paragraph.add_run(f"[이미지: {alt or src}]")
                run.font.color.rgb = RGBColor(0x65, 0x6D, 0x76)
                _docx_set_run_font(run, ui_font, base_pt)
        else:
            _docx_add_inline_nodes(
                paragraph, child, ui_font, code_font, base_pt, base_dir,
                bold=bold, italic=italic, strike=strike, color_rgb=color_rgb, underline=underline, highlight=highlight,
            )


def _docx_add_list(
    doc,
    list_tag: Tag,
    ui_font: str,
    code_font: str,
    body_pt: float,
    base_dir: Optional[str],
    depth: int = 0,
) -> None:
    from docx.shared import Inches, Pt

    is_ordered = list_tag.name.lower() == "ol"
    counter = 0

    for child in list_tag.children:
        if not isinstance(child, Tag) or child.name.lower() != "li":
            continue
        counter += 1

        # Detect leading task checkbox text ([ ] / [x])
        task_prefix: Optional[str] = None
        for li_ch in child.children:
            if isinstance(li_ch, Tag) and li_ch.name.lower() in ("ul", "ol"):
                break
            target_str = None
            if isinstance(li_ch, NavigableString):
                target_str = li_ch
            elif isinstance(li_ch, Tag) and li_ch.name.lower() == "p":
                for p_ch in li_ch.children:
                    if isinstance(p_ch, NavigableString) and str(p_ch).strip():
                        target_str = p_ch
                        break
            if target_str is not None:
                stripped = str(target_str).lstrip(" ")
                m = re.match(r"^\[( |x|X)\]\s+(.*)$", stripped, flags=re.DOTALL)
                if m:
                    task_prefix = "☑ " if m.group(1).lower() == "x" else "☐ "
                    target_str.replace_with(NavigableString(m.group(2)))
                break

        nested: list[Tag] = []
        inline_parts: list[Tag | NavigableString] = []
        for li_ch in child.children:
            if isinstance(li_ch, Tag) and li_ch.name.lower() in ("ul", "ol"):
                nested.append(li_ch)
            elif isinstance(li_ch, Tag) and li_ch.name.lower() == "p":
                for p_sub in li_ch.children:
                    if isinstance(p_sub, Tag) and p_sub.name.lower() in ("ul", "ol"):
                        nested.append(p_sub)
                    else:
                        inline_parts.append(p_sub)
            else:
                inline_parts.append(li_ch)

        if task_prefix is not None:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25 * (depth + 1))
            p.paragraph_format.space_after = Pt(3)
            run = p.add_run(task_prefix)
            _docx_set_run_font(run, ui_font, body_pt)
        else:
            style_name = "List Number" if is_ordered else "List Bullet"
            try:
                p = doc.add_paragraph(style=style_name)
            except KeyError:
                p = doc.add_paragraph()
                marker_txt = f"{counter}. " if is_ordered else "• "
                r = p.add_run(marker_txt)
                _docx_set_run_font(r, ui_font, body_pt)
            if depth > 0:
                p.paragraph_format.left_indent = Inches(0.25 * (depth + 1))
            p.paragraph_format.space_after = Pt(3)

        dummy = BeautifulSoup("", "html.parser").new_tag("span")
        for part in inline_parts:
            if isinstance(part, NavigableString):
                dummy.append(NavigableString(str(part)))
            else:
                dummy.append(part)
        _docx_add_inline_nodes(p, dummy, ui_font, code_font, body_pt, base_dir)

        for sub in nested:
            _docx_add_list(doc, sub, ui_font, code_font, body_pt, base_dir, depth=depth + 1)


def export_docx(
    md_text: str,
    output_path: str | Path,
    title: str,
    typo: TypographyConfig,
    base_dir: Optional[str] = None,
) -> Path:
    """Export Markdown content into a formatted Word (.docx) document."""
    import docx
    from docx.shared import Mm, Pt, RGBColor

    out = Path(output_path)
    doc = docx.Document()
    doc.core_properties.title = title or "Maru Note Document"

    for sec in doc.sections:
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(20)
        sec.bottom_margin = Mm(20)
        sec.left_margin = Mm(20)
        sec.right_margin = Mm(20)

    ui_font = typo.font_family or "Malgun Gothic"
    code_font = typo.code_font_family or "Consolas"
    body_pt = max(9.5, min(14.0, float(typo.font_size - 2)))

    normal_style = doc.styles["Normal"]
    normal_style.font.name = ui_font
    normal_style.font.size = Pt(body_pt)

    html_frag = markdown_to_html_fragment(md_text)
    soup = BeautifulSoup(html_frag, "html.parser")

    for node in soup.children:
        if isinstance(node, NavigableString):
            txt = str(node).strip()
            if txt:
                p = doc.add_paragraph()
                r = p.add_run(txt)
                _docx_set_run_font(r, ui_font, body_pt)
            continue

        if not isinstance(node, Tag):
            continue

        tag = node.name.lower()
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lvl = min(4, int(tag[1]))
            h = doc.add_heading("", level=lvl)
            h_pt = {1: body_pt * 1.65, 2: body_pt * 1.38, 3: body_pt * 1.18, 4: body_pt * 1.05}[lvl]
            _docx_add_inline_nodes(h, node, ui_font, code_font, h_pt, base_dir, bold=True)
        elif tag == "p":
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = typo.line_height
            p.paragraph_format.space_after = Pt(6)
            _docx_add_inline_nodes(p, node, ui_font, code_font, body_pt, base_dir)
        elif tag == "blockquote":
            q_children = [
                c for c in node.children
                if not (isinstance(c, NavigableString) and not str(c).strip())
            ]
            if not q_children:
                p = doc.add_paragraph()
                _docx_shade_paragraph(p, "F8FAFC", left_border_hex="94A3B8")
            else:
                for qc in q_children:
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Mm(6)
                    p.paragraph_format.space_after = Pt(4)
                    _docx_shade_paragraph(p, "F8FAFC", left_border_hex="94A3B8")
                    if isinstance(qc, NavigableString):
                        r = p.add_run(str(qc).strip())
                        r.font.color.rgb = RGBColor(0x65, 0x6D, 0x76)
                        _docx_set_run_font(r, ui_font, body_pt)
                    elif isinstance(qc, Tag):
                        _docx_add_inline_nodes(
                            p, qc, ui_font, code_font, body_pt, base_dir,
                            color_rgb=(0x65, 0x6D, 0x76),
                        )
        elif tag == "pre":
            code_tag = node.find("code")
            raw_code = code_tag.get_text() if code_tag else node.get_text()
            if raw_code.endswith("\n"):
                raw_code = raw_code[:-1]
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Mm(3)
            p.paragraph_format.right_indent = Mm(3)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(8)
            _docx_shade_paragraph(p, "F3F4F6")
            r = p.add_run(raw_code)
            _docx_set_run_font(r, code_font, max(8.5, body_pt - 1.0))
        elif tag == "hr":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(8)
            _docx_bottom_border_paragraph(p, "D8DCE3")
        elif tag in ("ul", "ol"):
            _docx_add_list(doc, node, ui_font, code_font, body_pt, base_dir, depth=0)
        elif tag == "table":
            rows_data: list[tuple[bool, list[Tag]]] = []
            thead = node.find("thead")
            if thead:
                for tr in thead.find_all("tr", recursive=False):
                    cells = tr.find_all(["th", "td"], recursive=False)
                    if cells:
                        rows_data.append((True, cells))
            tbody = node.find("tbody")
            body_trs = tbody.find_all("tr", recursive=False) if tbody else [
                tr for tr in node.find_all("tr", recursive=False) if tr.parent == node
            ]
            for tr in body_trs:
                cells = tr.find_all(["th", "td"], recursive=False)
                if cells:
                    is_hdr = all(c.name.lower() == "th" for c in cells)
                    rows_data.append((is_hdr, cells))

            if rows_data:
                n_rows = len(rows_data)
                n_cols = max(len(c) for _, c in rows_data)
                tbl = doc.add_table(rows=n_rows, cols=n_cols)
                tbl.style = "Table Grid"
                for r_idx, (is_hdr, cells) in enumerate(rows_data):
                    for c_idx in range(n_cols):
                        cell = tbl.cell(r_idx, c_idx)
                        if is_hdr:
                            _docx_shade_cell(cell, "F3F4F6")
                        p = cell.paragraphs[0]
                        p.paragraph_format.space_after = Pt(2)
                        if c_idx < len(cells):
                            _docx_add_inline_nodes(
                                p, cells[c_idx], ui_font, code_font, body_pt, base_dir, bold=is_hdr
                            )
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_after = Pt(4)

    doc.save(str(out))
    return out


# ---------------------------------------------------------------------------
# PDF & Print Exporter
# ---------------------------------------------------------------------------


def _build_printable_document(
    md_text: str,
    typo: TypographyConfig,
    base_dir: Optional[str],
    printer: QPrinter,
) -> QTextDocument:
    """Build a Light-theme QTextDocument enhanced with block backgrounds for printing."""
    doc = QTextDocument()
    print_typo = TypographyConfig(
        font_family=typo.font_family,
        code_font_family=typo.code_font_family,
        font_size=max(10, min(13, typo.font_size - 2)),
        line_height=typo.line_height,
        zoom_percent=100,
    )
    markdown_to_document(
        md_text=md_text,
        doc=doc,
        palette=LIGHT_PALETTE,
        typo=print_typo,
        base_dir=base_dir,
    )

    # Apply native QTextBlockFormat shading for code blocks, quotes, and HR
    block = doc.begin()
    while block.isValid():
        bf = block.blockFormat()
        kind = bf.property(PROP_BLOCK_KIND)
        if kind == BLOCK_KIND_CODE:
            cur = QTextCursor(block)
            bf.setBackground(QColor(LIGHT_PALETTE.code_bg))
            cur.setBlockFormat(bf)
        elif kind == BLOCK_KIND_QUOTE:
            cur = QTextCursor(block)
            bf.setBackground(QColor(LIGHT_PALETTE.quote_bg))
            cur.setBlockFormat(bf)
        elif kind == BLOCK_KIND_HR:
            cur = QTextCursor(block)
            cur.select(QTextCursor.SelectionType.BlockUnderCursor)
            cur.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cur.insertText("─" * 52)
        block = block.next()

    page_rect = printer.pageRect(QPrinter.Unit.Point)
    doc.setPageSize(page_rect.size())
    return doc


def _configure_printer(printer: QPrinter) -> None:
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageOrientation(QPageLayout.Orientation.Portrait)
    printer.setPageMargins(QMarginsF(18.0, 18.0, 18.0, 18.0), QPageLayout.Unit.Millimeter)


def export_pdf(
    md_text: str,
    output_path: str | Path,
    title: str,
    typo: TypographyConfig,
    base_dir: Optional[str] = None,
) -> Path:
    """Export Markdown content to a crisp A4 PDF document."""
    out = Path(output_path)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(out))
    printer.setDocName(title or "Maru Note Document")
    _configure_printer(printer)

    doc = _build_printable_document(md_text, typo, base_dir, printer)
    doc.print_(printer)
    return out


def print_document(
    parent: Optional[QWidget],
    md_text: str,
    title: str,
    typo: TypographyConfig,
    base_dir: Optional[str] = None,
) -> bool:
    """Open native print dialog and print document if confirmed."""
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setDocName(title or "Maru Note Document")
    _configure_printer(printer)

    dialog = QPrintDialog(printer, parent)
    dialog.setWindowTitle("문서 인쇄")
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False

    doc = _build_printable_document(md_text, typo, base_dir, printer)
    doc.print_(printer)
    return True
