"""Bidirectional Markdown <-> QTextDocument codec, TOC extraction, stats, and HTML builder."""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import markdown
from bs4 import BeautifulSoup, NavigableString, Tag
from markdown.extensions import Extension
from markdown.inlinepatterns import SimpleTagInlineProcessor
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPen,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextImageFormat,
    QTextLength,
    QTextList,
    QTextListFormat,
    QTextTable,
    QTextTableCellFormat,
    QTextTableFormat,
)

from md_editor.md_tags import split_frontmatter
from md_editor.themes import LIGHT_PALETTE, ThemePalette

# Custom QTextFormat UserProperty identifiers
PROP_BLOCK_KIND = int(QTextFormat.Property.UserProperty) + 10
PROP_CODE_LANG = int(QTextFormat.Property.UserProperty) + 11
PROP_INLINE_CODE = int(QTextFormat.Property.UserProperty) + 12
PROP_IMAGE_ALT = int(QTextFormat.Property.UserProperty) + 13
PROP_IMAGE_ORIG_SRC = int(QTextFormat.Property.UserProperty) + 14
PROP_HIGHLIGHT = int(QTextFormat.Property.UserProperty) + 15
PROP_UNDERLINE = int(QTextFormat.Property.UserProperty) + 16

BLOCK_KIND_QUOTE = "blockquote"
BLOCK_KIND_CODE = "codeblock"
BLOCK_KIND_HR = "hr"

HEADING_SCALES = {
    1: 1.85,
    2: 1.48,
    3: 1.24,
    4: 1.10,
    5: 1.00,
    6: 0.95,
}

MAX_INLINE_IMAGE_WIDTH = 640


@dataclass(frozen=True)
class TypographyConfig:
    font_family: str = "Noto Sans CJK KR"
    code_font_family: str = "Noto Sans Mono CJK KR"
    font_size: int = 14
    line_height: float = 1.65
    zoom_percent: int = 100

    @property
    def scale(self) -> float:
        return max(0.5, min(2.5, self.zoom_percent / 100.0))

    def scaled_pt(self, base_pt: float) -> float:
        return max(6.0, round(base_pt * self.scale, 1))


@dataclass(frozen=True)
class TocEntry:
    level: int
    title: str
    block_number: int


@dataclass(frozen=True)
class DocumentStats:
    chars_with_spaces: int
    chars_without_spaces: int
    words: int
    lines: int
    reading_minutes_label: str


class _StrikethroughExtension(Extension):
    """Enable ~~strikethrough~~ syntax in Python-Markdown."""

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.inlinePatterns.register(
            SimpleTagInlineProcessor(r"()~~(.+?)~~", "del"),
            "del",
            175,
        )


class _HighlightExtension(Extension):
    """Enable ==highlight== syntax in Python-Markdown."""

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.inlinePatterns.register(
            SimpleTagInlineProcessor(r"()==(.+?)==", "mark"),
            "mark",
            174,
        )


def _create_markdown_parser() -> markdown.Markdown:
    return markdown.Markdown(
        extensions=[
            "fenced_code",
            "tables",
            "sane_lists",
            _StrikethroughExtension(),
            _HighlightExtension(),
        ],
        tab_length=2,
    )


def markdown_to_html_fragment(md_text: str) -> str:
    """Convert Markdown text (excluding YAML frontmatter) into an HTML body fragment."""
    _, body = split_frontmatter(md_text or "")
    parser = _create_markdown_parser()
    return parser.convert(body)


# ---------------------------------------------------------------------------
# Shared QTextFormat builders (used by both codec and WYSIWYG editor)
# ---------------------------------------------------------------------------


def make_body_block_format(typo: TypographyConfig) -> QTextBlockFormat:
    fmt = QTextBlockFormat()
    fmt.setLineHeight(
        round(typo.line_height * 100),
        int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value),
    )
    fmt.setTopMargin(round(3 * typo.scale, 1))
    fmt.setBottomMargin(round(7 * typo.scale, 1))
    fmt.setHeadingLevel(0)
    return fmt


def make_body_char_format(palette: ThemePalette, typo: TypographyConfig) -> QTextCharFormat:
    fmt = QTextCharFormat()
    font = QFont(typo.font_family)
    font.setPointSizeF(typo.scaled_pt(typo.font_size))
    fmt.setFont(font)
    fmt.setForeground(QColor(palette.text))
    return fmt


def make_heading_formats(
    level: int, palette: ThemePalette, typo: TypographyConfig
) -> tuple[QTextBlockFormat, QTextCharFormat]:
    level = max(1, min(6, level))
    scale = HEADING_SCALES.get(level, 1.0)
    base_pt = max(10.0, float(typo.font_size) * scale)
    pt_size = typo.scaled_pt(base_pt)

    bf = QTextBlockFormat()
    bf.setHeadingLevel(level)
    bf.setLineHeight(135, int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value))
    top_margin = {1: 18, 2: 16, 3: 13, 4: 10}.get(level, 8)
    bottom_margin = {1: 8, 2: 7, 3: 5, 4: 4}.get(level, 4)
    bf.setTopMargin(round(top_margin * typo.scale, 1))
    bf.setBottomMargin(round(bottom_margin * typo.scale, 1))

    cf = QTextCharFormat()
    font = QFont(typo.font_family)
    font.setPointSizeF(pt_size)
    font.setWeight(QFont.Weight.Bold)
    cf.setFont(font)
    cf.setFontWeight(int(QFont.Weight.Bold))
    cf.setForeground(QColor(palette.text))
    return bf, cf


def make_blockquote_formats(
    palette: ThemePalette, typo: TypographyConfig
) -> tuple[QTextBlockFormat, QTextCharFormat]:
    bf = QTextBlockFormat()
    bf.setProperty(PROP_BLOCK_KIND, BLOCK_KIND_QUOTE)
    bf.setLeftMargin(round(22 * typo.scale, 1))
    bf.setRightMargin(round(12 * typo.scale, 1))
    bf.setTopMargin(round(5 * typo.scale, 1))
    bf.setBottomMargin(round(5 * typo.scale, 1))
    bf.setLineHeight(
        round(typo.line_height * 100),
        int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value),
    )

    cf = QTextCharFormat()
    font = QFont(typo.font_family)
    font.setPointSizeF(typo.scaled_pt(typo.font_size))
    cf.setFont(font)
    cf.setForeground(QColor(palette.muted))
    return bf, cf


def make_codeblock_formats(
    palette: ThemePalette, typo: TypographyConfig, lang: str = ""
) -> tuple[QTextBlockFormat, QTextCharFormat]:
    bf = QTextBlockFormat()
    bf.setProperty(PROP_BLOCK_KIND, BLOCK_KIND_CODE)
    bf.setProperty(PROP_CODE_LANG, lang or "")
    bf.setLeftMargin(round(16 * typo.scale, 1))
    bf.setRightMargin(round(16 * typo.scale, 1))
    bf.setTopMargin(round(3 * typo.scale, 1))
    bf.setBottomMargin(round(3 * typo.scale, 1))
    bf.setLineHeight(145, int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value))

    cf = QTextCharFormat()
    code_pt = typo.scaled_pt(max(9.0, float(typo.font_size - 1)))
    font = QFont(typo.code_font_family)
    font.setPointSizeF(code_pt)
    font.setStyleHint(QFont.StyleHint.Monospace)
    cf.setFont(font)
    cf.setForeground(QColor(palette.text))
    return bf, cf


def make_inline_code_char_format(
    base_fmt: QTextCharFormat, palette: ThemePalette, typo: TypographyConfig
) -> QTextCharFormat:
    cf = QTextCharFormat(base_fmt)
    cf.setProperty(PROP_INLINE_CODE, True)
    base_pt = base_fmt.fontPointSize()
    pt = max(6.0, round((base_pt if base_pt > 0 else typo.scaled_pt(typo.font_size)) * 0.92, 1))
    font = QFont(typo.code_font_family)
    font.setPointSizeF(pt)
    font.setStyleHint(QFont.StyleHint.Monospace)
    cf.setFont(font)
    cf.setForeground(QColor(palette.inline_code_fg))
    cf.setBackground(QColor(palette.inline_code_bg))
    return cf


def make_highlight_char_format(
    base_fmt: QTextCharFormat, palette: ThemePalette
) -> QTextCharFormat:
    cf = QTextCharFormat(base_fmt)
    cf.setProperty(PROP_HIGHLIGHT, True)
    cf.setBackground(QColor(palette.highlight_bg))
    cf.setForeground(QColor(palette.highlight_fg))
    return cf


def make_hr_block_format() -> QTextBlockFormat:
    bf = QTextBlockFormat()
    bf.setProperty(PROP_BLOCK_KIND, BLOCK_KIND_HR)
    bf.setTopMargin(12)
    bf.setBottomMargin(12)
    return bf


# ---------------------------------------------------------------------------
# Markdown -> QTextDocument
# ---------------------------------------------------------------------------


def _make_placeholder_image(label: str, palette: ThemePalette) -> QImage:
    width, height = 360, 68
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor(palette.code_bg))
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(palette.border), 1.5))
    painter.drawRoundedRect(1, 1, width - 2, height - 2, 8, 8)
    painter.setPen(QColor(palette.muted))
    font = QFont("Noto Sans CJK KR", 10)
    painter.setFont(font)
    text = f"[이미지] {label}" if label else "[이미지]"
    painter.drawText(img.rect().adjusted(14, 0, -14, 0), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    return img


def _load_image_into_doc(
    doc: QTextDocument,
    src: str,
    alt: str,
    palette: ThemePalette,
    base_dir: Optional[str],
) -> QTextImageFormat:
    img: Optional[QImage] = None
    if src and not src.startswith(("http://", "https://", "data:")):
        candidate = Path(src)
        if not candidate.is_absolute() and base_dir:
            candidate = Path(base_dir) / candidate
        if candidate.exists() and candidate.is_file():
            loaded = QImage(str(candidate))
            if not loaded.isNull():
                if loaded.width() > MAX_INLINE_IMAGE_WIDTH:
                    loaded = loaded.scaledToWidth(
                        MAX_INLINE_IMAGE_WIDTH,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                img = loaded

    if img is None:
        img = _make_placeholder_image(alt or src, palette)

    resource_key = src or alt or "image"
    doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(resource_key), img)

    img_fmt = QTextImageFormat()
    img_fmt.setName(resource_key)
    img_fmt.setWidth(img.width())
    img_fmt.setHeight(img.height())
    img_fmt.setProperty(PROP_IMAGE_ALT, alt or "")
    img_fmt.setProperty(PROP_IMAGE_ORIG_SRC, src or "")
    return img_fmt


def _extract_leading_task_marker(li_tag: Tag) -> Optional[QTextBlockFormat.MarkerType]:
    """Detect and strip leading '[ ] ' or '[x] ' inside an <li> element."""
    # Find the very first NavigableString inside li before any nested <ul>/<ol>
    for child in li_tag.children:
        if isinstance(child, Tag) and child.name in ("ul", "ol"):
            return None
        if isinstance(child, NavigableString):
            text = str(child)
            stripped = text.lstrip(" ")
            m = re.match(r"^\[( |x|X)\]\s+(.*)$", stripped, flags=re.DOTALL)
            if m:
                marker = (
                    QTextBlockFormat.MarkerType.Checked
                    if m.group(1).lower() == "x"
                    else QTextBlockFormat.MarkerType.Unchecked
                )
                child.replace_with(NavigableString(m.group(2)))
                return marker
            if stripped:
                return None
        elif isinstance(child, Tag) and child.name == "p":
            # Loose list item wrapping text in <p>
            for p_child in child.children:
                if isinstance(p_child, NavigableString):
                    text = str(p_child)
                    stripped = text.lstrip(" ")
                    m = re.match(r"^\[( |x|X)\]\s+(.*)$", stripped, flags=re.DOTALL)
                    if m:
                        marker = (
                            QTextBlockFormat.MarkerType.Checked
                            if m.group(1).lower() == "x"
                            else QTextBlockFormat.MarkerType.Unchecked
                        )
                        p_child.replace_with(NavigableString(m.group(2)))
                        return marker
                    if stripped:
                        return None
            return None
        elif isinstance(child, Tag):
            return None
    return None


class _DocumentPopulator:
    def __init__(
        self,
        doc: QTextDocument,
        palette: ThemePalette,
        typo: TypographyConfig,
        base_dir: Optional[str],
    ) -> None:
        self.doc = doc
        self.palette = palette
        self.typo = typo
        self.base_dir = base_dir
        self.cursor = QTextCursor(doc)
        self.first_block = True

    def _prepare_new_block(
        self, bf: QTextBlockFormat, cf: QTextCharFormat
    ) -> None:
        if self.first_block:
            self.cursor.setBlockFormat(bf)
            self.cursor.setCharFormat(cf)
            self.first_block = False
        else:
            self.cursor.insertBlock(bf, cf)

    def _insert_inline_nodes(
        self,
        node: Tag | NavigableString,
        base_cf: QTextCharFormat,
        is_heading: bool = False,
        preserve_newlines: bool = False,
    ) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                text = str(child)
                if "\n" in text:
                    if preserve_newlines:
                        text = text.replace("\n", "\u2028")
                    else:
                        text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
                if text:
                    self.cursor.insertText(text, base_cf)
                continue

            if not isinstance(child, Tag):
                continue

            tag = child.name.lower()
            if tag == "br":
                self.cursor.insertText("\u2028", base_cf)
            elif tag in ("strong", "b"):
                cf = QTextCharFormat(base_cf)
                cf.setFontWeight(int(QFont.Weight.Bold))
                self._insert_inline_nodes(child, cf, is_heading=is_heading, preserve_newlines=preserve_newlines)
            elif tag in ("em", "i"):
                cf = QTextCharFormat(base_cf)
                cf.setFontItalic(True)
                self._insert_inline_nodes(child, cf, is_heading=is_heading, preserve_newlines=preserve_newlines)
            elif tag in ("del", "s", "strike"):
                cf = QTextCharFormat(base_cf)
                cf.setFontStrikeOut(True)
                self._insert_inline_nodes(child, cf, is_heading=is_heading, preserve_newlines=preserve_newlines)
            elif tag == "mark":
                cf = make_highlight_char_format(base_cf, self.palette)
                self._insert_inline_nodes(child, cf, is_heading=is_heading, preserve_newlines=preserve_newlines)
            elif tag == "u":
                cf = QTextCharFormat(base_cf)
                cf.setProperty(PROP_UNDERLINE, True)
                cf.setFontUnderline(True)
                self._insert_inline_nodes(child, cf, is_heading=is_heading, preserve_newlines=preserve_newlines)
            elif tag == "code":
                cf = make_inline_code_char_format(base_cf, self.palette, self.typo)
                self.cursor.insertText(child.get_text(), cf)
            elif tag == "a":
                href = child.get("href", "")
                cf = QTextCharFormat(base_cf)
                cf.setAnchor(True)
                cf.setAnchorHref(href)
                cf.setForeground(QColor(self.palette.accent))
                cf.setFontUnderline(True)
                self._insert_inline_nodes(child, cf, is_heading=is_heading, preserve_newlines=preserve_newlines)
            elif tag == "img":
                src = child.get("src", "")
                alt = child.get("alt", "")
                img_fmt = _load_image_into_doc(
                    self.doc, src, alt, self.palette, self.base_dir
                )
                self.cursor.insertImage(img_fmt)
            else:
                self._insert_inline_nodes(child, base_cf, is_heading=is_heading, preserve_newlines=preserve_newlines)

    def _insert_heading(self, tag: Tag, level: int) -> None:
        bf, cf = make_heading_formats(level, self.palette, self.typo)
        self._prepare_new_block(bf, cf)
        self._insert_inline_nodes(tag, cf, is_heading=True)

    def _insert_paragraph(self, tag: Tag, in_quote: bool = False) -> None:
        if in_quote:
            bf, cf = make_blockquote_formats(self.palette, self.typo)
        else:
            bf = make_body_block_format(self.typo)
            cf = make_body_char_format(self.palette, self.typo)
        self._prepare_new_block(bf, cf)
        self._insert_inline_nodes(tag, cf, preserve_newlines=in_quote)

    def _insert_blockquote(self, tag: Tag) -> None:
        children = [
            c for c in tag.children
            if not (isinstance(c, NavigableString) and not str(c).strip())
        ]
        if not children:
            bf, cf = make_blockquote_formats(self.palette, self.typo)
            self._prepare_new_block(bf, cf)
            return

        for child in children:
            if isinstance(child, NavigableString):
                text = str(child).strip()
                if text:
                    bf, cf = make_blockquote_formats(self.palette, self.typo)
                    self._prepare_new_block(bf, cf)
                    self.cursor.insertText(text, cf)
            elif isinstance(child, Tag):
                cname = child.name.lower()
                if cname == "p":
                    self._insert_paragraph(child, in_quote=True)
                elif cname == "blockquote":
                    self._insert_blockquote(child)
                else:
                    bf, cf = make_blockquote_formats(self.palette, self.typo)
                    self._prepare_new_block(bf, cf)
                    self._insert_inline_nodes(child, cf)

    def _insert_codeblock(self, pre_tag: Tag) -> None:
        code_tag = pre_tag.find("code")
        lang = ""
        if code_tag:
            classes = code_tag.get("class") or []
            for cls in classes:
                if cls.startswith("language-"):
                    lang = cls[len("language-") :]
                    break
            raw_code = code_tag.get_text()
        else:
            raw_code = pre_tag.get_text()

        # Strip only a single trailing newline emitted by <pre>
        if raw_code.endswith("\n"):
            raw_code = raw_code[:-1]
        lines = raw_code.split("\n") if raw_code else [""]

        for line in lines:
            bf, cf = make_codeblock_formats(self.palette, self.typo, lang=lang)
            self._prepare_new_block(bf, cf)
            if line:
                self.cursor.insertText(line, cf)

    def _insert_hr(self) -> None:
        bf = make_hr_block_format()
        cf = make_body_char_format(self.palette, self.typo)
        self._prepare_new_block(bf, cf)
        self.cursor.insertText("\u200b", cf)

    def _insert_list(
        self,
        list_tag: Tag,
        depth: int = 1,
        list_by_depth: Optional[dict[int, tuple[QTextList, QTextListFormat.Style]]] = None,
    ) -> None:
        if list_by_depth is None:
            list_by_depth = {}

        is_ordered = list_tag.name.lower() == "ol"
        style = (
            QTextListFormat.Style.ListDecimal
            if is_ordered
            else QTextListFormat.Style.ListDisc
        )

        # Create a fresh QTextList for this list container at this depth
        current_qlist: Optional[QTextList] = None

        for child in list_tag.children:
            if not isinstance(child, Tag) or child.name.lower() != "li":
                continue

            marker = _extract_leading_task_marker(child)
            bf = make_body_block_format(self.typo)
            bf.setTopMargin(2)
            bf.setBottomMargin(3)
            if marker is not None:
                bf.setMarker(marker)
            cf = make_body_char_format(self.palette, self.typo)

            self._prepare_new_block(bf, cf)
            if current_qlist is None:
                lf = QTextListFormat()
                lf.setStyle(style)
                lf.setIndent(depth)
                current_qlist = self.cursor.createList(lf)
                list_by_depth[depth] = (current_qlist, style)
            else:
                current_qlist.add(self.cursor.block())

            # Collect inline content vs nested sublists inside <li>
            nested_lists: list[Tag] = []
            inline_parts: list[Tag | NavigableString] = []
            for li_child in child.children:
                if isinstance(li_child, Tag) and li_child.name.lower() in ("ul", "ol"):
                    nested_lists.append(li_child)
                elif isinstance(li_child, Tag) and li_child.name.lower() == "p":
                    # Insert contents of first <p> inline into the list item
                    for p_sub in li_child.children:
                        if isinstance(p_sub, Tag) and p_sub.name.lower() in ("ul", "ol"):
                            nested_lists.append(p_sub)
                        else:
                            inline_parts.append(p_sub)
                else:
                    inline_parts.append(li_child)

            # Create a temporary wrapper-like iteration for inline_parts
            for part in inline_parts:
                if isinstance(part, NavigableString):
                    txt = str(part)
                    if "\n" in txt:
                        txt = re.sub(r"[ \t]*\n[ \t]*", " ", txt)
                    # Strip leading whitespace immediately before nothing or after marker
                    if txt:
                        self.cursor.insertText(txt, cf)
                elif isinstance(part, Tag):
                    # Wrap single tag cleanly
                    dummy = BeautifulSoup("", "html.parser").new_tag("span")
                    # Instead of mutating tree, invoke helper with single-item fake container
                    self._insert_single_inline_tag(part, cf)

            for sub_list in nested_lists:
                self._insert_list(sub_list, depth=depth + 1, list_by_depth=list_by_depth)

    def _insert_single_inline_tag(self, tag: Tag, base_cf: QTextCharFormat) -> None:
        tname = tag.name.lower()
        if tname == "br":
            self.cursor.insertText("\u2028", base_cf)
        elif tname in ("strong", "b"):
            cf = QTextCharFormat(base_cf)
            cf.setFontWeight(int(QFont.Weight.Bold))
            self._insert_inline_nodes(tag, cf)
        elif tname in ("em", "i"):
            cf = QTextCharFormat(base_cf)
            cf.setFontItalic(True)
            self._insert_inline_nodes(tag, cf)
        elif tname in ("del", "s", "strike"):
            cf = QTextCharFormat(base_cf)
            cf.setFontStrikeOut(True)
            self._insert_inline_nodes(tag, cf)
        elif tname == "code":
            cf = make_inline_code_char_format(base_cf, self.palette, self.typo)
            self.cursor.insertText(tag.get_text(), cf)
        elif tname == "a":
            href = tag.get("href", "")
            cf = QTextCharFormat(base_cf)
            cf.setAnchor(True)
            cf.setAnchorHref(href)
            cf.setForeground(QColor(self.palette.accent))
            cf.setFontUnderline(True)
            self._insert_inline_nodes(tag, cf)
        elif tname == "img":
            src = tag.get("src", "")
            alt = tag.get("alt", "")
            img_fmt = _load_image_into_doc(
                self.doc, src, alt, self.palette, self.base_dir
            )
            self.cursor.insertImage(img_fmt)
        else:
            self._insert_inline_nodes(tag, base_cf)

    def _insert_table(self, table_tag: Tag) -> None:
        rows_data: list[tuple[bool, list[Tag]]] = []
        thead = table_tag.find("thead")
        if thead:
            for tr in thead.find_all("tr", recursive=False):
                cells = tr.find_all(["th", "td"], recursive=False)
                if cells:
                    rows_data.append((True, cells))
        tbody = table_tag.find("tbody")
        body_trs = tbody.find_all("tr", recursive=False) if tbody else [
            tr for tr in table_tag.find_all("tr", recursive=False)
            if tr.parent == table_tag
        ]
        for tr in body_trs:
            cells = tr.find_all(["th", "td"], recursive=False)
            if cells:
                is_header = all(c.name.lower() == "th" for c in cells)
                rows_data.append((is_header, cells))

        if not rows_data:
            return

        num_rows = len(rows_data)
        num_cols = max(len(cells) for _, cells in rows_data)
        if num_cols <= 0:
            return

        if not self.first_block:
            self.cursor.insertBlock(
                make_body_block_format(self.typo),
                make_body_char_format(self.palette, self.typo),
            )
        else:
            self.first_block = False

        t_fmt = QTextTableFormat()
        t_fmt.setBorder(1.0)
        t_fmt.setBorderBrush(QColor(self.palette.table_border))
        t_fmt.setBorderStyle(QTextTableFormat.BorderStyle.BorderStyle_Solid)
        t_fmt.setCellPadding(max(4, round(8 * self.typo.scale)))
        t_fmt.setCellSpacing(0)
        t_fmt.setTopMargin(round(8 * self.typo.scale, 1))
        t_fmt.setBottomMargin(round(10 * self.typo.scale, 1))
        t_fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))

        table = self.cursor.insertTable(num_rows, num_cols, t_fmt)
        header_cell_fmt = QTextTableCellFormat()
        header_cell_fmt.setBackground(QColor(self.palette.table_header_bg))
        body_cell_fmt = QTextTableCellFormat()
        body_cell_fmt.setBackground(QColor(self.palette.canvas))

        for r_idx, (is_header, cells) in enumerate(rows_data):
            for c_idx in range(num_cols):
                cell = table.cellAt(r_idx, c_idx)
                cell.setFormat(header_cell_fmt if is_header else body_cell_fmt)
                cell_cursor = cell.firstCursorPosition()
                cf = make_body_char_format(self.palette, self.typo)
                if is_header:
                    cf.setFontWeight(int(QFont.Weight.Bold))
                cell_bf = QTextBlockFormat()
                cell_bf.setLineHeight(
                    140, int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
                )
                cell_cursor.setBlockFormat(cell_bf)
                cell_cursor.setCharFormat(cf)
                if c_idx < len(cells):
                    # Temporarily redirect self.cursor into cell
                    prev_cursor = self.cursor
                    self.cursor = cell_cursor
                    self._insert_inline_nodes(cells[c_idx], cf)
                    self.cursor = prev_cursor

        # Move cursor cleanly to the block created after the table
        self.cursor.movePosition(QTextCursor.MoveOperation.End)
        # Note: Qt automatically adds a block after insertTable; mark first_block=True ONLY
        # for that trailing empty block if we want the next block to reuse it!
        if self.cursor.block().text() == "" and self.cursor.currentTable() is None:
            self.first_block = True

    def populate(self, md_text: str) -> None:
        html_frag = markdown_to_html_fragment(md_text)
        soup = BeautifulSoup(html_frag, "html.parser")

        was_undo_enabled = self.doc.isUndoRedoEnabled()
        self.doc.setUndoRedoEnabled(False)
        try:
            self.doc.clear()
            default_font = QFont(self.typo.font_family)
            default_font.setPointSizeF(self.typo.scaled_pt(self.typo.font_size))
            self.doc.setDefaultFont(default_font)
            if self.base_dir:
                self.doc.setBaseUrl(QUrl.fromLocalFile(str(Path(self.base_dir)) + "/"))

            self.cursor = QTextCursor(self.doc)
            self.cursor.beginEditBlock()
            self.first_block = True

            for node in soup.children:
                if isinstance(node, NavigableString):
                    text = str(node).strip()
                    if text:
                        bf = make_body_block_format(self.typo)
                        cf = make_body_char_format(self.palette, self.typo)
                        self._prepare_new_block(bf, cf)
                        self.cursor.insertText(text, cf)
                    continue

                if not isinstance(node, Tag):
                    continue

                tag = node.name.lower()
                if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    self._insert_heading(node, int(tag[1]))
                elif tag == "p":
                    self._insert_paragraph(node)
                elif tag == "blockquote":
                    self._insert_blockquote(node)
                elif tag == "pre":
                    self._insert_codeblock(node)
                elif tag == "hr":
                    self._insert_hr()
                elif tag in ("ul", "ol"):
                    self._insert_list(node, depth=1)
                elif tag == "table":
                    self._insert_table(node)
                else:
                    bf = make_body_block_format(self.typo)
                    cf = make_body_char_format(self.palette, self.typo)
                    self._prepare_new_block(bf, cf)
                    self._insert_inline_nodes(node, cf)

            # Ensure empty doc still has clean default body format
            if self.first_block and self.doc.blockCount() == 1 and self.doc.begin().text() == "":
                bf = make_body_block_format(self.typo)
                cf = make_body_char_format(self.palette, self.typo)
                self.cursor.setBlockFormat(bf)
                self.cursor.setCharFormat(cf)

            self.cursor.endEditBlock()
        finally:
            self.doc.setUndoRedoEnabled(was_undo_enabled)
            self.doc.clearUndoRedoStacks()
            self.doc.setModified(False)


def markdown_to_document(
    md_text: str,
    doc: QTextDocument,
    palette: ThemePalette,
    typo: TypographyConfig,
    base_dir: Optional[str] = None,
) -> None:
    """Render Markdown text directly into a styled QTextDocument."""
    populator = _DocumentPopulator(doc, palette, typo, base_dir)
    populator.populate(md_text)


# ---------------------------------------------------------------------------
# QTextDocument -> Markdown
# ---------------------------------------------------------------------------


def _escape_code_span(text: str) -> str:
    if "`" not in text:
        return f"`{text}`"
    # Find max consecutive backticks and use one more
    runs = re.findall(r"`+", text)
    max_len = max((len(r) for r in runs), default=1)
    fence = "`" * (max_len + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _wrap_preserving_spaces(text: str, prefix: str, suffix: str) -> str:
    if not text:
        return ""
    leading = len(text) - len(text.lstrip(" \t"))
    trailing = len(text) - len(text.rstrip(" \t"))
    core_end = len(text) - trailing
    core = text[leading:core_end]
    if not core:
        return text
    return f"{text[:leading]}{prefix}{core}{suffix}{text[core_end:]}"


def _serialize_block_inline(block: QTextBlock, is_heading: bool = False) -> str:
    """Serialize all fragments of a QTextBlock into Markdown inline syntax."""
    # Collect items: either ("img", md_str) or ("txt", text, style_tuple)
    # style_tuple = (is_code, bold, italic, underline, strike, highlight, href)
    tokens: list[tuple] = []

    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid():
            cf = frag.charFormat()
            if cf.isImageFormat():
                img_fmt = cf.toImageFormat()
                alt = str(img_fmt.property(PROP_IMAGE_ALT) or "")
                src = str(img_fmt.property(PROP_IMAGE_ORIG_SRC) or img_fmt.name() or "")
                tokens.append(("img", f"![{alt}]({src})"))
            else:
                text = frag.text()
                # Replace object replacement chars and zero-width markers
                text = text.replace("\ufffc", "").replace("\u200b", "")
                text = text.replace("\u2028", "\n")
                if text:
                    is_code = bool(cf.property(PROP_INLINE_CODE))
                    bold = (
                        False
                        if is_heading
                        else cf.fontWeight() >= int(QFont.Weight.Bold)
                    )
                    italic = cf.fontItalic()
                    underline = bool(cf.property(PROP_UNDERLINE))
                    strike = cf.fontStrikeOut()
                    highlight = bool(cf.property(PROP_HIGHLIGHT))
                    href = cf.anchorHref() if cf.isAnchor() else ""
                    style_key = (is_code, bold, italic, underline, strike, highlight, href)
                    if (
                        tokens
                        and tokens[-1][0] == "txt"
                        and tokens[-1][2] == style_key
                    ):
                        tokens[-1] = ("txt", tokens[-1][1] + text, style_key)
                    else:
                        tokens.append(("txt", text, style_key))
        it += 1

    out: list[str] = []
    for tok in tokens:
        if tok[0] == "img":
            out.append(tok[1])
            continue

        _, text, (is_code, bold, italic, underline, strike, highlight, href) = tok
        if is_code:
            rendered = _escape_code_span(text)
            if href:
                rendered = f"[{rendered}]({href})"
            out.append(rendered)
            continue

        rendered = text
        if italic:
            rendered = _wrap_preserving_spaces(rendered, "*", "*")
        if bold:
            rendered = _wrap_preserving_spaces(rendered, "**", "**")
        if strike:
            rendered = _wrap_preserving_spaces(rendered, "~~", "~~")
        if highlight:
            rendered = _wrap_preserving_spaces(rendered, "==", "==")
        if underline:
            rendered = _wrap_preserving_spaces(rendered, "<u>", "</u>")
        if href:
            # Keep outer spaces outside link syntax if all text was wrapped
            lead = len(rendered) - len(rendered.lstrip(" \t"))
            trail = len(rendered) - len(rendered.rstrip(" \t"))
            end_idx = len(rendered) - trail
            core = rendered[lead:end_idx]
            if core:
                rendered = f"{rendered[:lead]}[{core}]({href}){rendered[end_idx:]}"
        out.append(rendered)

    return "".join(out)


def _serialize_table(table: QTextTable) -> str:
    rows = table.rows()
    cols = table.columns()
    if rows <= 0 or cols <= 0:
        return ""

    matrix: list[list[str]] = []
    for r in range(rows):
        row_cells: list[str] = []
        for c in range(cols):
            cell = table.cellAt(r, c)
            parts: list[str] = []
            b = cell.firstCursorPosition().block()
            last_block_num = cell.lastCursorPosition().block().blockNumber()
            while b.isValid() and b.blockNumber() <= last_block_num:
                txt = _serialize_block_inline(b, is_heading=(r == 0)).strip()
                txt = txt.replace("\n", "<br>")
                parts.append(txt)
                if b.blockNumber() == last_block_num:
                    break
                b = b.next()
            cell_md = "<br>".join(p for p in parts if p)
            cell_md = cell_md.replace("|", r"\|")
            row_cells.append(cell_md)
        matrix.append(row_cells)

    lines: list[str] = []
    lines.append("| " + " | ".join(matrix[0]) + " |")
    lines.append("| " + " | ".join(["---"] * cols) + " |")
    for row in matrix[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def document_to_markdown(doc: QTextDocument) -> str:
    """Serialize a QTextDocument back into clean GitHub-Flavored Markdown."""
    sections: list[str] = []
    visited_tables: set[int] = set()
    ordered_counters: dict[int, int] = {}

    block = doc.begin()
    while block.isValid():
        cursor = QTextCursor(block)
        table = cursor.currentTable()
        if table is not None:
            table_id = id(table)
            # Identify table uniquely by first cell position since PySide6 wrappers may differ
            table_key = table.cellAt(0, 0).firstPosition()
            if table_key not in visited_tables:
                visited_tables.add(table_key)
                ordered_counters.clear()
                table_md = _serialize_table(table)
                if table_md:
                    sections.append(table_md)
            last_pos = table.lastCursorPosition().position()
            # Advance to first block strictly after the table
            while block.isValid() and block.position() <= last_pos:
                block = block.next()
            # Skip trailing empty block automatically created after a table if it's the final empty block
            if (
                block.isValid()
                and not block.next().isValid()
                and block.text() == ""
                and not block.textList()
                and not block.blockFormat().property(PROP_BLOCK_KIND)
            ):
                block = block.next()
            continue

        bf = block.blockFormat()
        kind = bf.property(PROP_BLOCK_KIND)

        # 1. Fenced code block group
        if kind == BLOCK_KIND_CODE:
            ordered_counters.clear()
            lang = str(bf.property(PROP_CODE_LANG) or "")
            code_lines: list[str] = []
            while block.isValid() and block.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_CODE:
                if not lang:
                    lang = str(block.blockFormat().property(PROP_CODE_LANG) or "")
                code_lines.append(block.text().replace("\u2028", "\n"))
                block = block.next()
            body = "\n".join(code_lines)
            fence = "```"
            while fence in body:
                fence += "`"
            sections.append(f"{fence}{lang}\n{body}\n{fence}")
            continue

        # 2. Horizontal rule
        if kind == BLOCK_KIND_HR:
            ordered_counters.clear()
            sections.append("---")
            block = block.next()
            continue

        # 3. Blockquote group
        if kind == BLOCK_KIND_QUOTE:
            ordered_counters.clear()
            quote_lines: list[str] = []
            while block.isValid() and block.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_QUOTE:
                inline = _serialize_block_inline(block, is_heading=False)
                for subline in inline.split("\n"):
                    quote_lines.append(f"> {subline}" if subline else ">")
                block = block.next()
            sections.append("\n".join(quote_lines))
            continue

        # 4. List group
        tlist = block.textList()
        if tlist is not None:
            list_lines: list[str] = []
            prev_top_kind: Optional[str] = None
            while block.isValid() and block.textList() is not None:
                cur_list = block.textList()
                lfmt = cur_list.format()
                indent = max(1, lfmt.indent())
                prefix_spaces = "  " * (indent - 1)
                marker = block.blockFormat().marker()

                # Reset deeper counters when returning to shallower indent
                for d in list(ordered_counters.keys()):
                    if d > indent:
                        del ordered_counters[d]

                is_task = marker in (
                    QTextBlockFormat.MarkerType.Checked,
                    QTextBlockFormat.MarkerType.Unchecked,
                )
                is_ordered = (
                    not is_task
                    and lfmt.style()
                    in (
                        QTextListFormat.Style.ListDecimal,
                        QTextListFormat.Style.ListLowerAlpha,
                        QTextListFormat.Style.ListUpperAlpha,
                        QTextListFormat.Style.ListLowerRoman,
                        QTextListFormat.Style.ListUpperRoman,
                    )
                )
                item_kind = "task" if is_task else ("ordered" if is_ordered else "bullet")
                if indent == 1 and prev_top_kind is not None and item_kind != prev_top_kind:
                    sections.append("\n".join(list_lines))
                    list_lines = []
                    ordered_counters.clear()
                if indent == 1:
                    prev_top_kind = item_kind

                if marker == QTextBlockFormat.MarkerType.Checked:
                    bullet = "- [x] "
                elif marker == QTextBlockFormat.MarkerType.Unchecked:
                    bullet = "- [ ] "
                elif is_ordered:
                    num = ordered_counters.get(indent, 0) + 1
                    ordered_counters[indent] = num
                    bullet = f"{num}. "
                else:
                    bullet = "- "

                inline = _serialize_block_inline(block, is_heading=False).replace("\n", " ").rstrip()
                list_lines.append(f"{prefix_spaces}{bullet}{inline}")
                block = block.next()
            ordered_counters.clear()
            if list_lines:
                sections.append("\n".join(list_lines))
            continue

        ordered_counters.clear()

        # 5. Headings
        heading_level = bf.headingLevel()
        if heading_level > 0:
            inline = _serialize_block_inline(block, is_heading=True).replace("\n", " ")
            sections.append(f"{'#' * heading_level} {inline}".rstrip())
            block = block.next()
            continue

        # 6. Normal paragraph
        inline = _serialize_block_inline(block, is_heading=False)
        if inline.strip() or (doc.blockCount() > 1 and block.next().isValid()):
            if inline.strip():
                sections.append(inline)
        block = block.next()

    if not sections:
        return ""
    return "\n\n".join(sections).rstrip() + "\n"


def _plain_inline(block: QTextBlock) -> str:
    txt = block.text().replace("\u200b", "").replace("\ufffc", "")
    return txt.replace("\u2028", "\n")


def document_to_plain_text(doc: QTextDocument) -> str:
    """Serialize a QTextDocument into clean Notepad-friendly plain text (.txt)."""
    sections: list[str] = []
    visited_tables: set[int] = set()
    ordered_counters: dict[int, int] = {}

    block = doc.begin()
    while block.isValid():
        cursor = QTextCursor(block)
        table = cursor.currentTable()
        if table is not None:
            table_key = table.cellAt(0, 0).firstPosition()
            if table_key not in visited_tables:
                visited_tables.add(table_key)
                ordered_counters.clear()
                rows = table.rows()
                cols = table.columns()
                t_lines: list[str] = []
                for r in range(rows):
                    row_vals: list[str] = []
                    for c in range(cols):
                        cell = table.cellAt(r, c)
                        parts: list[str] = []
                        cb = cell.firstCursorPosition().block()
                        last_num = cell.lastCursorPosition().block().blockNumber()
                        while cb.isValid() and cb.blockNumber() <= last_num:
                            parts.append(_plain_inline(cb).strip())
                            if cb.blockNumber() == last_num:
                                break
                            cb = cb.next()
                        row_vals.append(" ".join(p for p in parts if p))
                    t_lines.append("\t".join(row_vals))
                if t_lines:
                    sections.append("\n".join(t_lines))
            last_pos = table.lastCursorPosition().position()
            while block.isValid() and block.position() <= last_pos:
                block = block.next()
            if (
                block.isValid()
                and not block.next().isValid()
                and block.text() == ""
                and not block.textList()
                and not block.blockFormat().property(PROP_BLOCK_KIND)
            ):
                block = block.next()
            continue

        bf = block.blockFormat()
        kind = bf.property(PROP_BLOCK_KIND)

        if kind == BLOCK_KIND_CODE:
            ordered_counters.clear()
            code_lines: list[str] = []
            while block.isValid() and block.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_CODE:
                code_lines.append(_plain_inline(block))
                block = block.next()
            sections.append("\n".join(code_lines))
            continue

        if kind == BLOCK_KIND_HR:
            ordered_counters.clear()
            sections.append("-" * 40)
            block = block.next()
            continue

        if kind == BLOCK_KIND_QUOTE:
            ordered_counters.clear()
            q_lines: list[str] = []
            while block.isValid() and block.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_QUOTE:
                q_lines.append(_plain_inline(block))
                block = block.next()
            sections.append("\n".join(q_lines))
            continue

        tlist = block.textList()
        if tlist is not None:
            l_lines: list[str] = []
            while block.isValid() and block.textList() is not None:
                cur_list = block.textList()
                lfmt = cur_list.format()
                indent = max(1, lfmt.indent())
                spaces = "  " * (indent - 1)
                marker = block.blockFormat().marker()
                for d in list(ordered_counters.keys()):
                    if d > indent:
                        del ordered_counters[d]

                if marker == QTextBlockFormat.MarkerType.Checked:
                    prefix = "[x] "
                elif marker == QTextBlockFormat.MarkerType.Unchecked:
                    prefix = "[ ] "
                elif lfmt.style() in (
                    QTextListFormat.Style.ListDecimal,
                    QTextListFormat.Style.ListLowerAlpha,
                    QTextListFormat.Style.ListUpperAlpha,
                    QTextListFormat.Style.ListLowerRoman,
                    QTextListFormat.Style.ListUpperRoman,
                ):
                    num = ordered_counters.get(indent, 0) + 1
                    ordered_counters[indent] = num
                    prefix = f"{num}. "
                else:
                    prefix = "- "
                l_lines.append(f"{spaces}{prefix}{_plain_inline(block).rstrip()}")
                block = block.next()
            ordered_counters.clear()
            sections.append("\n".join(l_lines))
            continue

        ordered_counters.clear()
        txt = _plain_inline(block)
        if txt.strip():
            sections.append(txt)
        block = block.next()

    if not sections:
        return ""
    return "\n\n".join(sections).rstrip() + "\n"


# ---------------------------------------------------------------------------
# TOC Extraction & Document Statistics
# ---------------------------------------------------------------------------


def extract_toc_from_document(doc: QTextDocument, max_level: int = 4) -> list[TocEntry]:
    """Extract headings (H1..H4) directly from a live QTextDocument."""
    entries: list[TocEntry] = []
    block = doc.begin()
    while block.isValid():
        lvl = block.blockFormat().headingLevel()
        if 1 <= lvl <= max_level:
            title = block.text().replace("\u200b", "").strip()
            if title:
                entries.append(TocEntry(level=lvl, title=title, block_number=block.blockNumber()))
        block = block.next()
    return entries


def extract_toc_from_markdown(md_text: str, max_level: int = 4) -> list[TocEntry]:
    """Extract ATX headings from raw Markdown while skipping frontmatter and fenced code blocks."""
    entries: list[TocEntry] = []
    fm_block, _ = split_frontmatter(md_text or "")
    fm_line_count = len(fm_block.splitlines()) if fm_block is not None else 0
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line_idx, raw_line in enumerate((md_text or "").splitlines()):
        if line_idx < fm_line_count:
            continue
        stripped = raw_line.lstrip()
        fence_match = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue

        if in_fence:
            continue

        h_match = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if h_match:
            lvl = len(h_match.group(1))
            if 1 <= lvl <= max_level:
                title = h_match.group(2).strip()
                if title:
                    entries.append(TocEntry(level=lvl, title=title, block_number=line_idx))
    return entries


def compute_stats(plain_text: str) -> DocumentStats:
    """Compute character, word, line counts, and Korean-friendly reading time."""
    text = (plain_text or "").replace("\u200b", "").replace("\ufffc", "")
    chars_with_spaces = len(text)
    chars_without_spaces = len(re.sub(r"\s+", "", text))
    words = len(re.findall(r"\S+", text))
    lines = len(text.splitlines()) if text else 0

    korean_chars = len(re.findall(r"[\uac00-\ud7a3\u3131-\u318e]", text))
    non_korean_words = len(re.findall(r"[A-Za-z0-9_]+", text))

    if chars_without_spaces == 0:
        reading_label = "0분"
    elif chars_without_spaces < 150 and words < 40:
        reading_label = "1분 미만"
    else:
        est = max(1, round((korean_chars / 500.0) + (non_korean_words / 200.0)))
        reading_label = f"약 {est}분"

    return DocumentStats(
        chars_with_spaces=chars_with_spaces,
        chars_without_spaces=chars_without_spaces,
        words=words,
        lines=lines,
        reading_minutes_label=reading_label,
    )


# ---------------------------------------------------------------------------
# Standalone HTML Export (also used for clean HTML/Print rendering)
# ---------------------------------------------------------------------------


def _postprocess_task_lists_html(body_html: str) -> str:
    """Convert '[ ] ' and '[x] ' inside <li> into real HTML checkboxes."""
    soup = BeautifulSoup(body_html, "html.parser")
    for li in soup.find_all("li"):
        marker = _extract_leading_task_marker(li)
        if marker is not None:
            li["class"] = list(li.get("class", [])) + ["task-item"]
            checkbox = soup.new_tag("input", type="checkbox", disabled="")
            if marker == QTextBlockFormat.MarkerType.Checked:
                checkbox["checked"] = ""
            # Insert checkbox at beginning of li (or inside first <p> if loose list)
            first_p = li.find("p", recursive=False)
            target = first_p if first_p else li
            target.insert(0, " ")
            target.insert(0, checkbox)
    return str(soup)


def markdown_to_standalone_html(
    md_text: str,
    title: str,
    palette: ThemePalette,
    typo: TypographyConfig,
    for_print: bool = False,
) -> str:
    """Build a complete self-contained HTML5 document for export or printing."""
    p = LIGHT_PALETTE if for_print else palette
    raw_body = markdown_to_html_fragment(md_text)
    body = _postprocess_task_lists_html(raw_body)
    safe_title = html_lib.escape(title or "문서")

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
  <style>
    :root {{
      color-scheme: {p.name};
    }}
    * {{
      box-sizing: border-box;
    }}
    body {{
      margin: 0;
      padding: 40px 24px 64px;
      background-color: {p.canvas};
      color: {p.text};
      font-family: "{typo.font_family}", "Noto Sans CJK KR", "Malgun Gothic", -apple-system, sans-serif;
      font-size: {typo.font_size}pt;
      line-height: {typo.line_height};
      -webkit-font-smoothing: antialiased;
    }}
    main {{
      max-width: 820px;
      margin: 0 auto;
    }}
    h1, h2, h3, h4, h5, h6 {{
      margin-top: 1.4em;
      margin-bottom: 0.55em;
      font-weight: 700;
      line-height: 1.35;
      color: {p.text};
    }}
    h1 {{ font-size: 1.85em; padding-bottom: 0.25em; border-bottom: 1px solid {p.border}; }}
    h2 {{ font-size: 1.48em; }}
    h3 {{ font-size: 1.24em; }}
    h4 {{ font-size: 1.10em; }}
    p {{
      margin: 0 0 0.85em;
    }}
    a {{
      color: {p.accent};
      text-decoration: underline;
    }}
    mark {{
      background-color: {p.highlight_bg};
      color: {p.highlight_fg};
      padding: 0.08em 0.25em;
      border-radius: 3px;
    }}
    u {{
      text-decoration: underline;
      text-underline-offset: 2px;
    }}
    code {{
      font-family: "{typo.code_font_family}", "D2Coding", Consolas, monospace;
      font-size: 0.9em;
      background-color: {p.inline_code_bg};
      color: {p.inline_code_fg};
      padding: 0.14em 0.4em;
      border-radius: 4px;
    }}
    pre {{
      background-color: {p.code_bg};
      border: 1px solid {p.border};
      border-radius: 8px;
      padding: 14px 18px;
      overflow-x: auto;
      line-height: 1.5;
      margin: 1em 0;
    }}
    pre code {{
      background: transparent;
      color: {p.text};
      padding: 0;
      font-size: 0.9em;
    }}
    blockquote {{
      margin: 1em 0;
      padding: 10px 16px;
      background-color: {p.quote_bg};
      border-left: 4px solid {p.quote_bar};
      border-radius: 0 6px 6px 0;
      color: {p.muted};
    }}
    blockquote p:last-child {{
      margin-bottom: 0;
    }}
    ul, ol {{
      padding-left: 1.6em;
      margin: 0.5em 0 0.9em;
    }}
    li {{
      margin: 0.25em 0;
    }}
    li.task-item {{
      list-style: none;
      margin-left: -1.3em;
    }}
    li.task-item input[type="checkbox"] {{
      margin-right: 0.45em;
      accent-color: {p.accent};
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin: 1.1em 0;
      font-size: 0.95em;
    }}
    th, td {{
      border: 1px solid {p.table_border};
      padding: 8px 12px;
      text-align: left;
    }}
    th {{
      background-color: {p.table_header_bg};
      font-weight: 700;
    }}
    hr {{
      border: none;
      border-top: 1.5px solid {p.border};
      margin: 1.5em 0;
    }}
    img {{
      max-width: 100%;
      height: auto;
      border-radius: 6px;
    }}
    @media print {{
      body {{
        padding: 0;
        background: #FFFFFF;
        color: #1F2328;
      }}
      main {{
        max-width: 100%;
      }}
      pre, blockquote, table {{
        break-inside: avoid;
      }}
    }}
  </style>
</head>
<body>
  <main>
    {body}
  </main>
</body>
</html>
"""
