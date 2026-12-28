"""Raw Markdown source editor with line numbers and theme-aware syntax highlighting."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QTextEdit, QWidget

from md_editor.code_highlighter import build_code_char_formats, tokenize_code_line_stateful
from md_editor.doc_importer import ALL_OPEN_EXTENSIONS
from md_editor.md_codec import TypographyConfig
from md_editor.md_tags import find_inline_tag_spans
from md_editor.themes import LIGHT_PALETTE, ThemePalette

OPEN_EXTENSIONS = ALL_OPEN_EXTENSIONS


class MarkdownSyntaxHighlighter(QSyntaxHighlighter):
    """Theme-aware Markdown, SQL, and Python highlighter with multi-line tracking."""

    STATE_NORMAL = 0
    STATE_FENCED_CODE = 1

    def __init__(self, document, palette: ThemePalette, typo: TypographyConfig) -> None:
        super().__init__(document)
        self._palette = palette
        self._typo = typo
        self._language: str = "markdown"
        self._code_formats: dict[str, QTextCharFormat] = {}
        self._build_formats()

    def set_language(self, language: str) -> None:
        norm = (language or "markdown").strip().lower()
        if norm not in ("sql", "python", "batch", "json", "plain"):
            norm = "markdown"
        if norm == self._language:
            return
        self._language = norm
        doc = self.document()
        was_mod = doc.isModified() if doc is not None else False
        self.rehighlight()
        if doc is not None:
            doc.setModified(was_mod)

    def set_theme_and_typography(
        self, palette: ThemePalette, typo: TypographyConfig
    ) -> None:
        self._palette = palette
        self._typo = typo
        self._build_formats()
        doc = self.document()
        was_mod = doc.isModified() if doc is not None else False
        self.rehighlight()
        if doc is not None:
            doc.setModified(was_mod)

    def _build_formats(self) -> None:
        p = self._palette
        is_dark = p.name == "dark"
        self._code_formats = build_code_char_formats(p)

        self.fmt_heading = QTextCharFormat()
        self.fmt_heading.setForeground(QColor(p.accent))
        self.fmt_heading.setFontWeight(int(QFont.Weight.Bold))

        self.fmt_bold = QTextCharFormat()
        self.fmt_bold.setFontWeight(int(QFont.Weight.Bold))

        self.fmt_italic = QTextCharFormat()
        self.fmt_italic.setFontItalic(True)

        self.fmt_underline = QTextCharFormat()
        self.fmt_underline.setFontUnderline(True)

        self.fmt_strike = QTextCharFormat()
        self.fmt_strike.setFontStrikeOut(True)
        self.fmt_strike.setForeground(QColor(p.muted))

        self.fmt_highlight = QTextCharFormat()
        self.fmt_highlight.setBackground(QColor(p.highlight_bg))
        self.fmt_highlight.setForeground(QColor(p.highlight_fg))

        self.fmt_inline_code = QTextCharFormat()
        self.fmt_inline_code.setFontFamilies([self._typo.code_font_family])
        self.fmt_inline_code.setForeground(QColor(p.inline_code_fg))
        self.fmt_inline_code.setBackground(QColor(p.inline_code_bg))

        self.fmt_code_block = QTextCharFormat()
        self.fmt_code_block.setFontFamilies([self._typo.code_font_family])
        self.fmt_code_block.setForeground(QColor("#93C5FD" if is_dark else "#0F4C81"))
        self.fmt_code_block.setBackground(QColor(p.code_bg))

        self.fmt_fence = QTextCharFormat()
        self.fmt_fence.setFontFamilies([self._typo.code_font_family])
        self.fmt_fence.setForeground(QColor(p.muted))
        self.fmt_fence.setBackground(QColor(p.code_bg))

        self.fmt_quote = QTextCharFormat()
        self.fmt_quote.setForeground(QColor(p.muted))
        self.fmt_quote.setFontItalic(True)

        self.fmt_list = QTextCharFormat()
        self.fmt_list.setForeground(QColor("#34D399" if is_dark else "#047857"))
        self.fmt_list.setFontWeight(int(QFont.Weight.Bold))

        self.fmt_link = QTextCharFormat()
        self.fmt_link.setForeground(QColor(p.accent))
        self.fmt_link.setFontUnderline(True)

        self.fmt_hr = QTextCharFormat()
        self.fmt_hr.setForeground(QColor(p.muted))
        self.fmt_hr.setFontWeight(int(QFont.Weight.Bold))

        self.fmt_tag = QTextCharFormat()
        self.fmt_tag.setForeground(QColor("#C4B5FD" if is_dark else "#6D28D9"))
        self.fmt_tag.setBackground(QColor("#2E1065" if is_dark else "#F3E8FF"))
        self.fmt_tag.setFontWeight(int(QFont.Weight.DemiBold))

    def highlightBlock(self, text: str) -> None:
        if self._language == "plain":
            self.setCurrentBlockState(self.STATE_NORMAL)
            return
        if self._language in ("sql", "python", "batch", "json"):
            tokens, next_state = tokenize_code_line_stateful(
                text, self._language, self.previousBlockState()
            )
            self.setCurrentBlockState(next_state)
            for start, length, kind in tokens:
                cf = self._code_formats.get(kind)
                if cf is not None:
                    self.setFormat(start, length, cf)
            return

        prev_state = self.previousBlockState()
        stripped = text.lstrip()

        # Fenced code block state tracking
        is_fence = bool(re.match(r"^(`{3,}|~{3,})", stripped))
        if prev_state == self.STATE_FENCED_CODE:
            if is_fence:
                self.setFormat(0, len(text), self.fmt_fence)
                self.setCurrentBlockState(self.STATE_NORMAL)
            else:
                self.setFormat(0, len(text), self.fmt_code_block)
                self.setCurrentBlockState(self.STATE_FENCED_CODE)
            return

        if is_fence:
            self.setFormat(0, len(text), self.fmt_fence)
            self.setCurrentBlockState(self.STATE_FENCED_CODE)
            return

        self.setCurrentBlockState(self.STATE_NORMAL)

        # Headings
        if re.match(r"^\s*#{1,6}\s+", text):
            self.setFormat(0, len(text), self.fmt_heading)
            return

        # Horizontal rules
        if re.match(r"^\s*(?:---+|===+|\*\*\*+|___+)\s*$", text):
            self.setFormat(0, len(text), self.fmt_hr)
            return

        # Blockquote
        if re.match(r"^\s*>\s?", text):
            self.setFormat(0, len(text), self.fmt_quote)

        # List markers & task checkboxes
        m_list = re.match(r"^(\s*(?:[-*+]|\d+\.)\s+(?:\[[ xX]\]\s+)?)", text)
        if m_list:
            self.setFormat(m_list.start(1), len(m_list.group(1)), self.fmt_list)

        # Inline links & images
        for m in re.finditer(r"!?\[[^\]]+\]\([^)]+\)", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_link)

        # Inline code
        for m in re.finditer(r"`+[^`]+`+", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_inline_code)

        # Bold **...** or __...__
        for m in re.finditer(r"(\*\*|__)(.+?)\1", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_bold)

        # Italic *...*
        for m in re.finditer(r"(?<!\*)\*(?!\*)([^*]+)(?<!\*)\*(?!\*)", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_italic)

        # Highlight ==...==
        for m in re.finditer(r"==(.+?)==", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_highlight)

        # Underline <u>...</u>
        for m in re.finditer(r"<u>(.+?)</u>", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_underline)

        # Strikethrough ~~...~~
        for m in re.finditer(r"~~(.+?)~~", text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt_strike)

        # Inline #tags (skips inline code, links, headings, and CSS hex colors)
        for start, length, _tag in find_inline_tag_spans(text):
            self.setFormat(start, length, self.fmt_tag)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "RawMarkdownEditor") -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event: QPaintEvent) -> None:
        self._editor.paint_line_numbers(event)


class RawMarkdownEditor(QPlainTextEdit):
    """Raw Markdown source editor with gutter line numbers and formatting helpers."""

    file_dropped = Signal(str)
    zoom_step_requested = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RawEditor")
        self._palette: ThemePalette = LIGHT_PALETTE
        self._typo: TypographyConfig = TypographyConfig()
        self._diff_selections: list[QTextEdit.ExtraSelection] = []
        self._find_selections: list[QTextEdit.ExtraSelection] = []

        self.setAcceptDrops(True)
        self.setTabStopDistance(28)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

        self._line_area = _LineNumberArea(self)
        self._highlighter = MarkdownSyntaxHighlighter(
            self.document(), self._palette, self._typo
        )

        self.blockCountChanged.connect(self._update_line_number_width)
        self.updateRequest.connect(self._update_line_number_area)
        self.cursorPositionChanged.connect(self._refresh_extra_selections)

        self._update_line_number_width(0)
        self._refresh_extra_selections()

    def syntax_language(self) -> str:
        return self._highlighter._language

    def set_syntax_language(self, language: str) -> None:
        self._highlighter.set_language(language)

    def set_theme_and_typography(
        self, palette: ThemePalette, typo: TypographyConfig
    ) -> None:
        self._palette = palette
        self._typo = typo
        font = QFont(typo.code_font_family)
        font.setPointSizeF(typo.scaled_pt(max(9.0, float(typo.font_size - 1))))
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self._highlighter.set_theme_and_typography(palette, typo)
        self._update_line_number_width(0)
        self._refresh_extra_selections()
        self._line_area.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta == 0:
                delta = event.pixelDelta().y()
            if delta > 0:
                self.zoom_step_requested.emit(10)
            elif delta < 0:
                self.zoom_step_requested.emit(-10)
            event.accept()
            return
        super().wheelEvent(event)

    # ------------------------------------------------------------------
    # Line Numbers & Current Line Highlight
    # ------------------------------------------------------------------

    def line_number_area_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 18 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_number_width(self, _new_block_count: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 8, 12, 16)

    def _update_line_number_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_number_width(0)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_area.setGeometry(
            QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height())
        )

    def paint_line_numbers(self, event: QPaintEvent) -> None:
        painter = QPainter(self._line_area)
        painter.fillRect(event.rect(), QColor(self._palette.line_number_bg))

        # Right border of gutter
        painter.setPen(QColor(self._palette.gutter_border))
        painter.drawLine(
            self._line_area.width() - 1,
            event.rect().top(),
            self._line_area.width() - 1,
            event.rect().bottom(),
        )

        block = self.firstVisibleBlock()
        block_num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur_block_num = self.textCursor().blockNumber()

        num_font = QFont(self._typo.code_font_family)
        num_font.setPointSizeF(self._typo.scaled_pt(max(8.0, float(self._typo.font_size - 2))))
        painter.setFont(num_font)

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_num + 1)
                painter.setPen(
                    QColor(
                        self._palette.text
                        if block_num == cur_block_num
                        else self._palette.line_number_fg
                    )
                )
                painter.drawText(
                    0,
                    top,
                    self._line_area.width() - 10,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    number,
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_num += 1

        painter.end()

    def set_diff_extra_selections(self, selections: list[QTextEdit.ExtraSelection]) -> None:
        self._diff_selections = list(selections)
        self._refresh_extra_selections()

    def set_find_extra_selections(self, selections: list[QTextEdit.ExtraSelection]) -> None:
        self._find_selections = list(selections)
        self._refresh_extra_selections()

    def _refresh_extra_selections(self) -> None:
        selections: list[QTextEdit.ExtraSelection] = []
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor(self._palette.current_line_bg))
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()
            selections.append(sel)
        selections.extend(self._diff_selections)
        selections.extend(self._find_selections)
        self.setExtraSelections(selections)
        self._line_area.update()

    # ------------------------------------------------------------------
    # Drag & Drop & Paste
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in OPEN_EXTENSIONS:
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            dropped_paths = [
                url.toLocalFile()
                for url in event.mimeData().urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in OPEN_EXTENSIONS
            ]
            if dropped_paths:
                event.acceptProposedAction()
                for local_path in dropped_paths:
                    self.file_dropped.emit(local_path)
                return
        super().dropEvent(event)

    def paste_plain_text(self) -> None:
        cb = QApplication.clipboard()
        if cb and cb.text():
            self.insertPlainText(cb.text())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self.isReadOnly():
            step = 4 if self.syntax_language() in ("python", "sql", "batch") else 2
            if event.key() == Qt.Key.Key_Tab:
                self.insertPlainText(" " * step)
                return
            if event.key() == Qt.Key.Key_Backtab:
                cur = self.textCursor()
                blk = cur.block()
                txt = blk.text()
                lead = len(txt) - len(txt.lstrip(" "))
                trim = min(step, lead)
                if trim > 0:
                    c = QTextCursor(blk)
                    c.movePosition(
                        QTextCursor.MoveOperation.Right,
                        QTextCursor.MoveMode.KeepAnchor,
                        trim,
                    )
                    c.removeSelectedText()
                return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Formatting Helpers (keep toolbar working smoothly in Raw mode)
    # ------------------------------------------------------------------

    def wrap_selection(self, left: str, right: str, placeholder: str = "텍스트") -> None:
        cursor = self.textCursor()
        update_cursor = False
        cursor.beginEditBlock()
        selected = cursor.selectedText()
        if selected:
            if selected.startswith(left) and selected.endswith(right) and len(selected) >= len(left) + len(right):
                cursor.insertText(selected[len(left) : len(selected) - len(right)])
            else:
                doc = self.document()
                start = cursor.selectionStart()
                end = cursor.selectionEnd()
                before_pos = start - len(left)
                after_end = end + len(right)
                before_txt = (
                    "".join(doc.characterAt(i) for i in range(before_pos, start))
                    if before_pos >= 0
                    else ""
                )
                after_txt = (
                    "".join(doc.characterAt(i) for i in range(end, after_end))
                    if after_end <= doc.characterCount() - 1
                    else ""
                )
                if before_txt == left and after_txt == right:
                    cursor.setPosition(before_pos)
                    cursor.setPosition(after_end, QTextCursor.MoveMode.KeepAnchor)
                    cursor.insertText(selected)
                    cursor.setPosition(before_pos)
                    cursor.setPosition(before_pos + len(selected), QTextCursor.MoveMode.KeepAnchor)
                    update_cursor = True
                else:
                    cursor.insertText(f"{left}{selected}{right}")
        else:
            pos = cursor.position()
            cursor.insertText(f"{left}{placeholder}{right}")
            cursor.setPosition(pos + len(left))
            cursor.setPosition(pos + len(left) + len(placeholder), QTextCursor.MoveMode.KeepAnchor)
            update_cursor = True
        cursor.endEditBlock()
        if update_cursor:
            self.setTextCursor(cursor)
            self.ensureCursorVisible()

    def _toggle_line_prefix(self, prefix: str, strip_pattern: Optional[str] = None) -> None:
        cursor = self.textCursor()
        cursor.beginEditBlock()
        block = cursor.block()
        line_text = block.text()
        c = QTextCursor(block)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        if strip_pattern:
            cleaned = re.sub(strip_pattern, "", line_text)
        else:
            cleaned = line_text
        if line_text.startswith(prefix):
            c.insertText(cleaned)
        else:
            c.insertText(f"{prefix}{cleaned}")
        cursor.endEditBlock()

    def set_heading_level(self, level: int) -> None:
        cursor = self.textCursor()
        cursor.beginEditBlock()
        block = cursor.block()
        c = QTextCursor(block)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cleaned = re.sub(r"^#{1,6}\s+", "", block.text())
        if level <= 0:
            c.insertText(cleaned)
        else:
            c.insertText(f"{'#' * level} {cleaned}")
        cursor.endEditBlock()

    def toggle_bold(self) -> None:
        self.wrap_selection("**", "**", "굵은 글씨")

    def toggle_italic(self) -> None:
        self.wrap_selection("*", "*", "기울임")

    def toggle_underline(self) -> None:
        self.wrap_selection("<u>", "</u>", "밑줄")

    def toggle_strikethrough(self) -> None:
        self.wrap_selection("~~", "~~", "취소선")

    def toggle_highlight(self) -> None:
        self.wrap_selection("==", "==", "강조")

    def toggle_inline_code(self) -> None:
        self.wrap_selection("`", "`", "코드")

    def clear_formatting(self) -> None:
        if self.isReadOnly():
            return

        def _strip_md(raw_text: str) -> str:
            lines = raw_text.replace("\u2029", "\n").split("\n")
            cleaned_lines: list[str] = []
            inline_patterns = (
                (r"==(.+?)==", r"\1"),
                (r"\*\*(.+?)\*\*", r"\1"),
                (r"__(.+?)__", r"\1"),
                (r"~~(.+?)~~", r"\1"),
                (r"<u>(.+?)</u>", r"\1"),
                (r"`(.+?)`", r"\1"),
                (r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1"),
            )
            for line in lines:
                cur_line = re.sub(
                    r"^(?:\s*#{1,6}\s+|\s*>\s?|\s*[-*+]\s+\[[ xX]\]\s+|\s*[-*+]\s+|\s*\d+\.\s+)",
                    "",
                    line,
                )
                prev = None
                while prev != cur_line:
                    prev = cur_line
                    for pat, repl in inline_patterns:
                        cur_line = re.sub(pat, repl, cur_line)
                cleaned_lines.append(cur_line)
            return "\n".join(cleaned_lines)

        cursor = self.textCursor()
        cursor.beginEditBlock()
        if cursor.hasSelection():
            selected = cursor.selectedText()
            stripped = _strip_md(selected)
            pos = cursor.selectionStart()
            cursor.insertText(stripped)
            cursor.setPosition(pos)
            cursor.setPosition(pos + len(stripped), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
        else:
            block = cursor.block()
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(_strip_md(block.text()))
        cursor.endEditBlock()

    def toggle_bullet_list(self) -> None:
        self._toggle_line_prefix("- ", r"^(?:[-*+]\s+|\d+\.\s+|-\s+\[[ xX]\]\s+)")

    def toggle_numbered_list(self) -> None:
        self._toggle_line_prefix("1. ", r"^(?:[-*+]\s+|\d+\.\s+|-\s+\[[ xX]\]\s+)")

    def toggle_checklist(self) -> None:
        self._toggle_line_prefix("- [ ] ", r"^(?:[-*+]\s+\[[ xX]\]\s+|[-*+]\s+|\d+\.\s+)")

    def toggle_blockquote(self) -> None:
        self._toggle_line_prefix("> ", r"^>\s*")

    def insert_code_block(self, lang: str = "") -> None:
        cursor = self.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        body = selected or "여기에 코드를 입력하세요"
        cursor.insertText(f"\n```{lang}\n{body}\n```\n")

    def insert_horizontal_rule(self) -> None:
        self.textCursor().insertText("\n---\n\n")

    def insert_table(self, rows: int = 3, cols: int = 3) -> None:
        rows = max(2, rows)
        cols = max(1, cols)
        headers = "| " + " | ".join(f"제목 {c + 1}" for c in range(cols)) + " |"
        sep = "| " + " | ".join("---" for _ in range(cols)) + " |"
        body_row = "| " + " | ".join("   " for _ in range(cols)) + " |"
        lines = [headers, sep] + [body_row for _ in range(rows - 1)]
        self.textCursor().insertText("\n" + "\n".join(lines) + "\n\n")

    def insert_link(self, text: str, url: str) -> None:
        if not url.strip():
            return
        display = text.strip() or url.strip()
        self.textCursor().insertText(f"[{display}]({url.strip()})")

    def insert_image(self, file_path: str, alt: str = "") -> None:
        p = Path(file_path)
        self.textCursor().insertText(f"![{alt or p.stem}]({file_path})")

    def jump_to_block(self, line_number: int) -> None:
        block = self.document().findBlockByNumber(line_number)
        if not block.isValid():
            return
        cur = QTextCursor(block)
        self.setTextCursor(cur)
        self.centerCursor()
        self.setFocus()
