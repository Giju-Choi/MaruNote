"""WYSIWYG Markdown editor built on QTextEdit with notepad-like ergonomics."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextImageFormat,
    QTextLength,
    QTextListFormat,
    QTextTable,
    QTextTableCellFormat,
    QTextTableFormat,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QMenu, QTextEdit

from md_editor.code_highlighter import CodeBlockSyntaxHighlighter
from md_editor.doc_importer import ALL_OPEN_EXTENSIONS
from md_editor.md_codec import (
    BLOCK_KIND_CODE,
    BLOCK_KIND_HR,
    BLOCK_KIND_QUOTE,
    MAX_INLINE_IMAGE_WIDTH,
    PROP_BLOCK_KIND,
    PROP_CODE_LANG,
    PROP_HIGHLIGHT,
    PROP_IMAGE_ALT,
    PROP_IMAGE_ORIG_SRC,
    PROP_INLINE_CODE,
    PROP_UNDERLINE,
    TypographyConfig,
    make_blockquote_formats,
    make_body_block_format,
    make_body_char_format,
    make_codeblock_formats,
    make_heading_formats,
    make_highlight_char_format,
    make_hr_block_format,
    make_inline_code_char_format,
)
from md_editor.themes import LIGHT_PALETTE, ThemePalette

OPEN_EXTENSIONS = ALL_OPEN_EXTENSIONS
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

MAX_WIDTH_BY_MODE = {
    "comfortable": 840,
    "wide": 1100,
    "full": 100000,
}


class WysiwygEditor(QTextEdit):
    """Notepad-friendly WYSIWYG Markdown editor with live visual blocks."""

    file_dropped = Signal(str)
    format_state_changed = Signal()
    document_edited = Signal()
    zoom_step_requested = Signal(int)
    link_activated = Signal(str)
    code_copied = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("WysiwygEditor")
        self._palette: ThemePalette = LIGHT_PALETTE
        self._typo: TypographyConfig = TypographyConfig()
        self._content_width_mode: str = "comfortable"
        self._auto_markdown: bool = True
        self._base_dir: Optional[str] = None
        self._last_margins: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._code_copy_rects: list[tuple[QRectF, int, int]] = []
        self._copied_code_block: Optional[int] = None
        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1500)
        self._copy_reset_timer.timeout.connect(self._clear_copied_badge)
        self._placeholder_text = "여기에 메모장처럼 자유롭게 작성하세요...  (# 제목, - 목록, [] 할 일, ``` 코드)"

        self.setAcceptDrops(True)
        self.setAcceptRichText(False)
        self.setUndoRedoEnabled(True)
        self.setTabStopDistance(32)
        self.setMouseTracking(True)

        self._code_highlighter = CodeBlockSyntaxHighlighter(self.document(), self._palette)

        self.cursorPositionChanged.connect(self.format_state_changed)
        self.selectionChanged.connect(self.format_state_changed)
        self.textChanged.connect(self._on_text_changed)

        self.apply_layout_width()

    def _clear_copied_badge(self) -> None:
        self._copied_code_block = None
        self.viewport().update()

    def _on_text_changed(self) -> None:
        self.format_state_changed.emit()

    # ------------------------------------------------------------------
    # Configuration & Layout
    # ------------------------------------------------------------------

    def set_theme_and_typography(
        self,
        palette: ThemePalette,
        typo: TypographyConfig,
        content_width_mode: str,
        auto_markdown: bool,
    ) -> None:
        self._palette = palette
        self._typo = typo
        self._content_width_mode = content_width_mode
        self._auto_markdown = auto_markdown
        default_font = QFont(typo.font_family)
        default_font.setPointSizeF(typo.scaled_pt(typo.font_size))
        self.document().setDefaultFont(default_font)
        self._code_highlighter.set_palette(palette)
        self.apply_layout_width()
        vp_w = max(120.0, float(self.viewport().width()))
        if abs(self.document().textWidth() - vp_w) > 2.0:
            self.document().setTextWidth(vp_w)
        self.viewport().update()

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

    def set_base_dir(self, base_dir: Optional[str]) -> None:
        self._base_dir = base_dir

    def apply_layout_width(self) -> None:
        total_w = self.width()
        max_w = MAX_WIDTH_BY_MODE.get(self._content_width_mode, 840)
        if self._content_width_mode == "full" or total_w <= max_w + 64:
            side = 28 if total_w >= 480 else 14
        else:
            side = max(28, (total_w - max_w) // 2)
        margins = (side, 18, side, 28)
        if margins == self._last_margins:
            return
        self._last_margins = margins
        self.setViewportMargins(*margins)

    def resizeEvent(self, event: QResizeEvent) -> None:
        sb = self.verticalScrollBar()
        prev_scroll = sb.value()
        self.apply_layout_width()
        super().resizeEvent(event)
        vp_w = max(120.0, float(self.viewport().width()))
        if abs(self.document().textWidth() - vp_w) > 2.0:
            self.document().setTextWidth(vp_w)
        if prev_scroll > 0 and sb.value() == 0:
            sb.setValue(min(prev_scroll, sb.maximum()))

    # ------------------------------------------------------------------
    # Custom Block Background & Placeholder Painting
    # ------------------------------------------------------------------

    def _block_viewport_rect(self, block: QTextBlock) -> QRectF:
        layout = self.document().documentLayout()
        rect = layout.blockBoundingRect(block)
        sx = self.horizontalScrollBar().value()
        sy = self.verticalScrollBar().value()
        return rect.translated(-sx, -sy)

    def _paint_block_backgrounds(self) -> None:
        self._code_copy_rects = []
        doc = self.document()
        vp_rect = self.viewport().rect()
        vp_w = float(vp_rect.width())
        if vp_w <= 20:
            return

        # Start slightly above viewport to include blocks partially scrolled off top
        top_cursor = self.cursorForPosition(QPoint(0, 0))
        block = top_cursor.block()
        # Walk backwards up to 30 blocks if inside a multi-line codeblock/quote so full group bounds are known
        steps = 0
        while block.previous().isValid() and steps < 40:
            prev_kind = block.previous().blockFormat().property(PROP_BLOCK_KIND)
            cur_kind = block.blockFormat().property(PROP_BLOCK_KIND)
            if cur_kind in (BLOCK_KIND_CODE, BLOCK_KIND_QUOTE) and prev_kind == cur_kind:
                block = block.previous()
                steps += 1
            else:
                break

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        while block.isValid():
            rect = self._block_viewport_rect(block)
            if rect.top() > vp_rect.bottom() + 40:
                break

            kind = block.blockFormat().property(PROP_BLOCK_KIND)

            if kind == BLOCK_KIND_CODE:
                lang = str(block.blockFormat().property(PROP_CODE_LANG) or "")
                first_blk_num = block.blockNumber()
                group_top = rect.top()
                group_bottom = rect.bottom()
                last_block = block
                nxt = block.next()
                while nxt.isValid() and nxt.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_CODE:
                    nxt_rect = self._block_viewport_rect(nxt)
                    group_bottom = nxt_rect.bottom()
                    if not lang:
                        lang = str(nxt.blockFormat().property(PROP_CODE_LANG) or "")
                    last_block = nxt
                    nxt = nxt.next()
                    if nxt_rect.top() > vp_rect.bottom() + 120:
                        break

                last_blk_num = last_block.blockNumber()
                box = QRectF(4.0, group_top - 6.0, vp_w - 8.0, (group_bottom - group_top) + 12.0)
                painter.setPen(QPen(QColor(self._palette.border), 1.0))
                painter.setBrush(QColor(self._palette.code_bg))
                painter.drawRoundedRect(box, 8.0, 8.0)

                is_copied = self._copied_code_block == first_blk_num
                btn_label = "복사됨 ✓" if is_copied else "복사"
                copy_w = 58.0 if is_copied else 42.0
                copy_h = 18.0
                copy_rect = QRectF(box.right() - copy_w - 8.0, box.top() + 5.0, copy_w, copy_h)
                self._code_copy_rects.append((copy_rect, first_blk_num, last_blk_num))

                copy_bg = QColor(self._palette.accent_soft if is_copied else self._palette.canvas)
                copy_border = QColor(self._palette.accent if is_copied else self._palette.border)
                copy_fg = QColor(self._palette.accent if is_copied else self._palette.muted)
                painter.setPen(QPen(copy_border, 1.0))
                painter.setBrush(copy_bg)
                painter.drawRoundedRect(copy_rect, 4.0, 4.0)

                btn_font = QFont(self._typo.font_family)
                btn_font.setPointSize(8)
                btn_font.setWeight(QFont.Weight.DemiBold)
                painter.setFont(btn_font)
                painter.setPen(copy_fg)
                painter.drawText(copy_rect, Qt.AlignmentFlag.AlignCenter, btn_label)

                if lang:
                    badge_font = QFont(self._typo.code_font_family, 9)
                    painter.setFont(badge_font)
                    painter.setPen(QColor(self._palette.muted))
                    badge_w = max(10.0, copy_rect.left() - box.left() - 20.0)
                    badge_rect = QRectF(box.left() + 12.0, box.top() + 5.0, badge_w, 18.0)
                    painter.drawText(
                        badge_rect,
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        lang,
                    )

                block = last_block.next()
                continue

            if kind == BLOCK_KIND_QUOTE:
                group_top = rect.top()
                group_bottom = rect.bottom()
                last_block = block
                nxt = block.next()
                while nxt.isValid() and nxt.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_QUOTE:
                    nxt_rect = self._block_viewport_rect(nxt)
                    group_bottom = nxt_rect.bottom()
                    last_block = nxt
                    nxt = nxt.next()
                    if nxt_rect.top() > vp_rect.bottom() + 120:
                        break

                q_rect = QRectF(6.0, group_top - 3.0, vp_w - 12.0, (group_bottom - group_top) + 6.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(self._palette.quote_bg))
                painter.drawRoundedRect(q_rect, 6.0, 6.0)

                bar_rect = QRectF(6.0, q_rect.top(), 4.0, q_rect.height())
                painter.setBrush(QColor(self._palette.quote_bar))
                painter.drawRoundedRect(bar_rect, 2.0, 2.0)

                block = last_block.next()
                continue

            if kind == BLOCK_KIND_HR:
                cy = rect.center().y()
                painter.setPen(QPen(QColor(self._palette.border), 1.5))
                painter.drawLine(QPoint(6, int(cy)), QPoint(int(vp_w - 6), int(cy)))

            block = block.next()

        painter.end()

    def _paint_placeholder_if_empty(self) -> None:
        doc = self.document()
        if doc.blockCount() == 1 and doc.begin().text() == "" and not doc.begin().textList():
            if doc.begin().blockFormat().property(PROP_BLOCK_KIND) is not None:
                return
            painter = QPainter(self.viewport())
            painter.setPen(QColor(self._palette.muted))
            painter.setFont(QFont(self._typo.font_family, self._typo.font_size))
            rect = self.viewport().rect().adjusted(8, 10, -8, -8)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                self._placeholder_text,
            )
            painter.end()

    def paintEvent(self, event: QPaintEvent) -> None:
        self._paint_block_backgrounds()
        super().paintEvent(event)
        self._paint_placeholder_if_empty()

    # ------------------------------------------------------------------
    # Mouse & Link / Checkbox / Code-Copy Interactivity
    # ------------------------------------------------------------------

    def _code_copy_range_at(self, pos: QPoint) -> Optional[tuple[int, int]]:
        pf = QPointF(pos)
        for rect, start_b, end_b in self._code_copy_rects:
            if rect.adjusted(-2.0, -2.0, 2.0, 2.0).contains(pf):
                return start_b, end_b
        return None

    def _copy_code_block_range(self, start_blk: int, end_blk: int) -> None:
        lines: list[str] = []
        blk = self.document().findBlockByNumber(start_blk)
        while blk.isValid() and blk.blockNumber() <= end_blk:
            lines.append(blk.text().replace("\u2028", "\n"))
            blk = blk.next()
        text = "\n".join(lines)
        cb = QApplication.clipboard()
        if cb:
            cb.setText(text)
        self._copied_code_block = start_blk
        self._copy_reset_timer.start()
        self.viewport().update()
        self.code_copied.emit()

    def _checkbox_block_at(self, pos: QPoint) -> Optional[QTextBlock]:
        cursor = self.cursorForPosition(pos)
        block = cursor.block()
        if not block.isValid():
            return None
        marker = block.blockFormat().marker()
        if marker not in (
            QTextBlockFormat.MarkerType.Checked,
            QTextBlockFormat.MarkerType.Unchecked,
        ):
            return None
        # Compute left edge of text inside the list item
        block_start_cursor = QTextCursor(block)
        c_rect = self.cursorRect(block_start_cursor)
        # Checkbox glyph sits strictly to the left of the first character
        if (c_rect.left() - 28) <= pos.x() <= (c_rect.left() - 3):
            if (c_rect.top() - 4) <= pos.y() <= (c_rect.bottom() + 4):
                return block
        return None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() == Qt.MouseButton.NoButton:
            pos = event.position().toPoint()
            if self._code_copy_range_at(pos) is not None:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            elif not self.isReadOnly() and self._checkbox_block_at(pos) is not None:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                href = self.anchorAt(pos)
                if href and (self.isReadOnly() or (event.modifiers() & Qt.KeyboardModifier.ControlModifier)):
                    self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(event)

    def set_find_extra_selections(self, selections: list[QTextEdit.ExtraSelection]) -> None:
        self.setExtraSelections(selections)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            copy_hit = self._code_copy_range_at(pos)
            if copy_hit is not None:
                self._copy_code_block_range(copy_hit[0], copy_hit[1])
                event.accept()
                return

            if not self.isReadOnly():
                cb_block = self._checkbox_block_at(pos)
                if cb_block is not None:
                    self._toggle_block_checkbox(cb_block)
                    event.accept()
                    return

            href = self.anchorAt(pos)
            if href and (
                self.isReadOnly()
                or (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            ):
                self.link_activated.emit(href)
                event.accept()
                return

        super().mousePressEvent(event)

    def _toggle_block_checkbox(self, block: QTextBlock) -> None:
        cur = QTextCursor(block)
        cur.beginEditBlock()
        bf = block.blockFormat()
        if bf.marker() == QTextBlockFormat.MarkerType.Checked:
            bf.setMarker(QTextBlockFormat.MarkerType.Unchecked)
        else:
            bf.setMarker(QTextBlockFormat.MarkerType.Checked)
        cur.setBlockFormat(bf)
        cur.endEditBlock()
        self.viewport().update()
        self.document_edited.emit()
        self.format_state_changed.emit()

    # ------------------------------------------------------------------
    # Context Menu (with Plain Paste & Table Row/Col Editing)
    # ------------------------------------------------------------------

    def contextMenuEvent(self, event) -> None:
        menu = self.createStandardContextMenu()
        if not self.isReadOnly():
            paste_plain = QAction("서식 없이 붙여넣기 (Ctrl+Shift+V)", menu)
            paste_plain.triggered.connect(self.paste_plain_text)
            menu.insertAction(menu.actions()[0] if menu.actions() else None, paste_plain)

            cursor = self.textCursor()
            table = cursor.currentTable()
            if table is not None:
                menu.addSeparator()
                table_menu = QMenu("표 편집", menu)
                act_add_row = table_menu.addAction("아래에 행 추가")
                act_add_col = table_menu.addAction("오른쪽에 열 추가")
                table_menu.addSeparator()
                act_del_row = table_menu.addAction("현재 행 삭제")
                act_del_col = table_menu.addAction("현재 열 삭제")

                cell = table.cellAt(cursor)
                row, col = cell.row(), cell.column()
                act_add_row.triggered.connect(lambda: self._table_add_row(table, row + 1))
                act_add_col.triggered.connect(lambda: self._table_add_col(table, col + 1))
                act_del_row.triggered.connect(lambda: self._table_remove_row(table, row))
                act_del_col.triggered.connect(lambda: self._table_remove_col(table, col))
                menu.addMenu(table_menu)

        menu.exec(event.globalPos())

    def _table_add_row(self, table: QTextTable, at_row: int) -> None:
        cur = self.textCursor()
        cur.beginEditBlock()
        table.insertRows(at_row, 1)
        body_cf = make_body_char_format(self._palette, self._typo)
        cell_fmt = QTextTableCellFormat()
        cell_fmt.setBackground(QColor(self._palette.canvas))
        for c in range(table.columns()):
            cell = table.cellAt(at_row, c)
            cell.setFormat(cell_fmt)
            cc = cell.firstCursorPosition()
            cc.setCharFormat(body_cf)
        cur.endEditBlock()
        self.document_edited.emit()

    def _table_add_col(self, table: QTextTable, at_col: int) -> None:
        cur = self.textCursor()
        cur.beginEditBlock()
        table.insertColumns(at_col, 1)
        for r in range(table.rows()):
            cell = table.cellAt(r, at_col)
            cell_fmt = QTextTableCellFormat()
            cell_fmt.setBackground(
                QColor(self._palette.table_header_bg if r == 0 else self._palette.canvas)
            )
            cell.setFormat(cell_fmt)
            cc = cell.firstCursorPosition()
            cf = make_body_char_format(self._palette, self._typo)
            if r == 0:
                cf.setFontWeight(int(QFont.Weight.Bold))
            cc.setCharFormat(cf)
        cur.endEditBlock()
        self.document_edited.emit()

    def _table_remove_row(self, table: QTextTable, row: int) -> None:
        if table.rows() <= 1:
            return
        cur = self.textCursor()
        cur.beginEditBlock()
        table.removeRows(row, 1)
        cur.endEditBlock()
        self.document_edited.emit()

    def _table_remove_col(self, table: QTextTable, col: int) -> None:
        if table.columns() <= 1:
            return
        cur = self.textCursor()
        cur.beginEditBlock()
        table.removeColumns(col, 1)
        cur.endEditBlock()
        self.document_edited.emit()

    # ------------------------------------------------------------------
    # Clean Paste & Drag-and-Drop
    # ------------------------------------------------------------------

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        if source.hasUrls() or source.hasImage() or source.hasText():
            return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData) -> None:
        if source.hasUrls():
            for url in source.urls():
                if url.isLocalFile():
                    local_path = url.toLocalFile()
                    ext = Path(local_path).suffix.lower()
                    if ext in OPEN_EXTENSIONS:
                        self.file_dropped.emit(local_path)
                        return
                    if ext in IMAGE_EXTENSIONS:
                        self.insert_image(local_path)
                        return

        if source.hasImage():
            img = source.imageData()
            if isinstance(img, QImage) and not img.isNull():
                self._insert_qimage(img, alt="image", src="")
                return

        if source.hasText():
            # Always paste clean plain text so arbitrary external HTML doesn't break MD formatting
            self.insertPlainText(source.text())
            return

        super().insertFromMimeData(source)

    def paste_plain_text(self) -> None:
        from PySide6.QtWidgets import QApplication

        cb = QApplication.clipboard()
        if cb and cb.text():
            self.insertPlainText(cb.text())

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in (
                    OPEN_EXTENSIONS | IMAGE_EXTENSIONS
                ):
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
            open_paths: list[str] = []
            image_paths: list[str] = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    local_path = url.toLocalFile()
                    ext = Path(local_path).suffix.lower()
                    if ext in OPEN_EXTENSIONS:
                        open_paths.append(local_path)
                    elif ext in IMAGE_EXTENSIONS:
                        image_paths.append(local_path)
            if open_paths or image_paths:
                event.acceptProposedAction()
                for local_path in open_paths:
                    self.file_dropped.emit(local_path)
                for img_path in image_paths:
                    self.insert_image(img_path)
                return
        super().dropEvent(event)

    # ------------------------------------------------------------------
    # Notepad-style Keyboard Ergonomics & Auto-Markdown
    # ------------------------------------------------------------------

    def _finish_cursor_update(self, cursor: QTextCursor) -> None:
        """Apply updated cursor strictly AFTER endEditBlock so layout never jumps to top."""
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _reset_cursor_block_to_body(self, cursor: QTextCursor) -> None:
        if cursor.block().textList() is not None:
            cursor.block().textList().remove(cursor.block())
        bf = make_body_block_format(self._typo)
        bf.setMarker(QTextBlockFormat.MarkerType.NoMarker)
        cf = make_body_char_format(self._palette, self._typo)
        cursor.setBlockFormat(bf)
        cursor.setCharFormat(cf)
        cursor.setBlockCharFormat(cf)

    def _apply_heading_on_cursor(self, cursor: QTextCursor, level: int) -> None:
        if cursor.block().textList() is not None:
            cursor.block().textList().remove(cursor.block())

        if level <= 0:
            bf = make_body_block_format(self._typo)
            bf.setMarker(QTextBlockFormat.MarkerType.NoMarker)
            cf = make_body_char_format(self._palette, self._typo)
        else:
            bf, cf = make_heading_formats(level, self._palette, self._typo)

        cursor.setBlockFormat(bf)
        c_full = QTextCursor(cursor.block())
        c_full.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c_full.mergeCharFormat(cf)
        cursor.setCharFormat(cf)
        cursor.setBlockCharFormat(cf)

    def _apply_list_on_cursor(
        self,
        cursor: QTextCursor,
        style: QTextListFormat.Style,
        checked_marker: Optional[QTextBlockFormat.MarkerType] = None,
    ) -> None:
        block = cursor.block()
        existing_list = block.textList()
        existing_marker = block.blockFormat().marker()

        is_same = False
        if existing_list is not None:
            if checked_marker is not None:
                is_same = existing_marker in (
                    QTextBlockFormat.MarkerType.Checked,
                    QTextBlockFormat.MarkerType.Unchecked,
                )
            else:
                is_same = (
                    existing_list.format().style() == style
                    and existing_marker == QTextBlockFormat.MarkerType.NoMarker
                )

        if is_same:
            self._reset_cursor_block_to_body(cursor)
            return

        bf = make_body_block_format(self._typo)
        bf.setTopMargin(2)
        bf.setBottomMargin(3)
        bf.setMarker(
            checked_marker
            if checked_marker is not None
            else QTextBlockFormat.MarkerType.NoMarker
        )
        cf = make_body_char_format(self._palette, self._typo)
        cursor.setBlockFormat(bf)
        c_full = QTextCursor(block)
        c_full.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        c_full.setCharFormat(cf)

        lf = QTextListFormat()
        lf.setStyle(style)
        lf.setIndent(1)
        cursor.createList(lf)

    def _apply_blockquote_on_cursor(self, cursor: QTextCursor) -> None:
        block = cursor.block()
        if block.blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_QUOTE:
            self._reset_cursor_block_to_body(cursor)
            c_full = QTextCursor(block)
            c_full.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c_full.setCharFormat(make_body_char_format(self._palette, self._typo))
        else:
            if block.textList() is not None:
                block.textList().remove(block)
            bf, cf = make_blockquote_formats(self._palette, self._typo)
            cursor.setBlockFormat(bf)
            c_full = QTextCursor(block)
            c_full.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c_full.mergeCharFormat(cf)
            cursor.setCharFormat(cf)
            cursor.setBlockCharFormat(cf)

    def _try_auto_markdown_on_space(self) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection() or cursor.currentTable() is not None:
            return False
        block = cursor.block()
        if (
            block.textList() is not None
            or block.blockFormat().headingLevel() > 0
            or block.blockFormat().property(PROP_BLOCK_KIND) is not None
        ):
            return False

        pos_in_block = cursor.positionInBlock()
        prefix = block.text()[:pos_in_block]

        def _consume_prefix() -> QTextCursor:
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, pos_in_block)
            c.removeSelectedText()
            return c

        # Headings: # .. ####
        m_head = re.match(r"^(#{1,4})$", prefix)
        if m_head:
            level = len(m_head.group(1))
            cursor.beginEditBlock()
            c = _consume_prefix()
            self._apply_heading_on_cursor(c, level)
            cursor.endEditBlock()
            self._finish_cursor_update(c)
            self.format_state_changed.emit()
            return True

        # Checklists: [] / [ ] / - [] / - [ ] / [x] / - [x]
        m_todo = re.match(r"^(?:-\s)?\[( |x|X)?\]$", prefix)
        if m_todo:
            checked = (m_todo.group(1) or "").lower() == "x"
            cursor.beginEditBlock()
            c = _consume_prefix()
            self._apply_list_on_cursor(
                c,
                QTextListFormat.Style.ListDisc,
                checked_marker=(
                    QTextBlockFormat.MarkerType.Checked
                    if checked
                    else QTextBlockFormat.MarkerType.Unchecked
                ),
            )
            cursor.endEditBlock()
            self._finish_cursor_update(c)
            self.format_state_changed.emit()
            return True

        # Bullet list: - or *
        if prefix in ("-", "*"):
            cursor.beginEditBlock()
            c = _consume_prefix()
            self._apply_list_on_cursor(c, QTextListFormat.Style.ListDisc)
            cursor.endEditBlock()
            self._finish_cursor_update(c)
            self.format_state_changed.emit()
            return True

        # Numbered list: 1.
        if prefix == "1.":
            cursor.beginEditBlock()
            c = _consume_prefix()
            self._apply_list_on_cursor(c, QTextListFormat.Style.ListDecimal)
            cursor.endEditBlock()
            self._finish_cursor_update(c)
            self.format_state_changed.emit()
            return True

        # Blockquote: >
        if prefix == ">":
            cursor.beginEditBlock()
            c = _consume_prefix()
            self._apply_blockquote_on_cursor(c)
            cursor.endEditBlock()
            self._finish_cursor_update(c)
            self.viewport().update()
            self.format_state_changed.emit()
            return True

        return False

    def _try_auto_markdown_on_enter(self) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection() or cursor.currentTable() is not None:
            return False
        block = cursor.block()
        if (
            block.textList() is not None
            or block.blockFormat().headingLevel() > 0
            or block.blockFormat().property(PROP_BLOCK_KIND) is not None
        ):
            return False

        text = block.text().strip()
        if text in ("---", "***", "___"):
            cursor.beginEditBlock()
            c2 = QTextCursor(block)
            c2.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c2.removeSelectedText()
            c2.setBlockFormat(make_hr_block_format())
            c2.insertText("\u200b", make_body_char_format(self._palette, self._typo))
            c2.insertBlock(
                make_body_block_format(self._typo),
                make_body_char_format(self._palette, self._typo),
            )
            cursor.endEditBlock()
            self._finish_cursor_update(c2)
            self.viewport().update()
            return True

        m_fence = re.match(r"^```([A-Za-z0-9_+-]*)$", text)
        if m_fence:
            lang = m_fence.group(1)
            cursor.beginEditBlock()
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
            bf, cf = make_codeblock_formats(self._palette, self._typo, lang=lang)
            c.setBlockFormat(bf)
            c.setCharFormat(cf)
            c.setBlockCharFormat(cf)
            cursor.endEditBlock()
            self._finish_cursor_update(c)
            self.viewport().update()
            return True

        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.isReadOnly():
            super().keyPressEvent(event)
            return

        key = event.key()
        mods = event.modifiers()
        cursor = self.textCursor()
        block = cursor.block()
        bf = block.blockFormat()
        kind = bf.property(PROP_BLOCK_KIND)

        # Space: Auto-Markdown shortcuts
        if key == Qt.Key.Key_Space and mods == Qt.KeyboardModifier.NoModifier and self._auto_markdown:
            if self._try_auto_markdown_on_space():
                return

        # Enter / Return behavior
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Inside code block
            if kind == BLOCK_KIND_CODE:
                if mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier):
                    cursor.beginEditBlock()
                    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    cursor.insertBlock(
                        make_body_block_format(self._typo),
                        make_body_char_format(self._palette, self._typo),
                    )
                    cursor.endEditBlock()
                    self._finish_cursor_update(cursor)
                    return
                # Double-Enter at empty trailing code line exits code block
                if (
                    block.text() == ""
                    and block.previous().isValid()
                    and block.previous().blockFormat().property(PROP_BLOCK_KIND) == BLOCK_KIND_CODE
                    and block.previous().text() == ""
                ):
                    cursor.beginEditBlock()
                    self._reset_cursor_block_to_body(cursor)
                    cursor.endEditBlock()
                    self._finish_cursor_update(cursor)
                    return
                # Otherwise keep codeblock format on next line
                super().keyPressEvent(event)
                return

            if mods == Qt.KeyboardModifier.NoModifier:
                if self._auto_markdown and self._try_auto_markdown_on_enter():
                    return

                # Empty list item -> exit list
                tlist = block.textList()
                if tlist is not None and block.text().strip() == "" and not cursor.hasSelection():
                    cursor.beginEditBlock()
                    self._reset_cursor_block_to_body(cursor)
                    cursor.endEditBlock()
                    self._finish_cursor_update(cursor)
                    return

                # Checked task item -> next item starts Unchecked!
                if tlist is not None and bf.marker() == QTextBlockFormat.MarkerType.Checked:
                    super().keyPressEvent(event)
                    new_cur = self.textCursor()
                    new_cur.beginEditBlock()
                    new_bf = new_cur.blockFormat()
                    new_bf.setMarker(QTextBlockFormat.MarkerType.Unchecked)
                    new_cur.setBlockFormat(new_bf)
                    new_cur.endEditBlock()
                    self._finish_cursor_update(new_cur)
                    return

                # Empty blockquote line -> exit blockquote
                if kind == BLOCK_KIND_QUOTE and block.text().strip() == "" and not cursor.hasSelection():
                    cursor.beginEditBlock()
                    self._reset_cursor_block_to_body(cursor)
                    cursor.endEditBlock()
                    self._finish_cursor_update(cursor)
                    return

                # Heading -> new normal body paragraph if cursor is at end of heading
                if bf.headingLevel() > 0 and cursor.atBlockEnd() and not cursor.hasSelection():
                    cursor.beginEditBlock()
                    cursor.insertBlock(
                        make_body_block_format(self._typo),
                        make_body_char_format(self._palette, self._typo),
                    )
                    cursor.endEditBlock()
                    self._finish_cursor_update(cursor)
                    return

        # Backspace at start of special block
        if key == Qt.Key.Key_Backspace and not cursor.hasSelection() and cursor.positionInBlock() == 0:
            tlist = block.textList()
            if tlist is not None:
                cursor.beginEditBlock()
                lfmt = tlist.format()
                if lfmt.indent() > 1:
                    new_lf = QTextListFormat(lfmt)
                    new_lf.setIndent(lfmt.indent() - 1)
                    cursor.createList(new_lf)
                else:
                    self._reset_cursor_block_to_body(cursor)
                cursor.endEditBlock()
                self._finish_cursor_update(cursor)
                return

            if kind == BLOCK_KIND_QUOTE:
                cursor.beginEditBlock()
                self._reset_cursor_block_to_body(cursor)
                cursor.endEditBlock()
                self._finish_cursor_update(cursor)
                return

            if kind == BLOCK_KIND_CODE and block.text() == "":
                cursor.beginEditBlock()
                self._reset_cursor_block_to_body(cursor)
                cursor.endEditBlock()
                self._finish_cursor_update(cursor)
                return

            if bf.headingLevel() > 0 and block.text() == "":
                cursor.beginEditBlock()
                self._reset_cursor_block_to_body(cursor)
                cursor.endEditBlock()
                self._finish_cursor_update(cursor)
                return

        # Tab / Shift+Tab for lists, code blocks, tables
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            is_back = key == Qt.Key.Key_Backtab or bool(mods & Qt.KeyboardModifier.ShiftModifier)
            table = cursor.currentTable()
            if table is not None:
                cell = table.cellAt(cursor)
                r, c = cell.row(), cell.column()
                if not is_back:
                    if c + 1 < table.columns():
                        target = table.cellAt(r, c + 1)
                    elif r + 1 < table.rows():
                        target = table.cellAt(r + 1, 0)
                    else:
                        return
                else:
                    if c - 1 >= 0:
                        target = table.cellAt(r, c - 1)
                    elif r - 1 >= 0:
                        target = table.cellAt(r - 1, table.columns() - 1)
                    else:
                        return
                self._finish_cursor_update(target.firstCursorPosition())
                return

            tlist = block.textList()
            if tlist is not None:
                cursor.beginEditBlock()
                lfmt = QTextListFormat(tlist.format())
                cur_indent = lfmt.indent()
                if not is_back:
                    if cur_indent < 4:
                        lfmt.setIndent(cur_indent + 1)
                        cursor.createList(lfmt)
                else:
                    if cur_indent > 1:
                        lfmt.setIndent(cur_indent - 1)
                        cursor.createList(lfmt)
                    else:
                        self._reset_cursor_block_to_body(cursor)
                cursor.endEditBlock()
                self._finish_cursor_update(cursor)
                return

            if kind == BLOCK_KIND_CODE:
                cursor.beginEditBlock()
                if not is_back:
                    cursor.insertText("    ")
                else:
                    txt = block.text()
                    remove_n = min(4, len(txt) - len(txt.lstrip(" ")))
                    if remove_n > 0:
                        c = QTextCursor(block)
                        c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, remove_n)
                        c.removeSelectedText()
                cursor.endEditBlock()
                return

        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Formatting Commands (for Toolbar & Menu Shortcuts)
    # ------------------------------------------------------------------

    def set_heading_level(self, level: int) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        self._apply_heading_on_cursor(cursor, level)
        cursor.endEditBlock()
        self._finish_cursor_update(cursor)
        self.format_state_changed.emit()

    def _selection_has_format(self, cursor: QTextCursor, pred) -> bool:
        if not cursor.hasSelection():
            return bool(pred(cursor.charFormat()))
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        doc = self.document()
        blk = doc.findBlock(start)
        end_blk = doc.findBlock(end)
        saw_non_ws = False
        while blk.isValid():
            it = blk.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    frag_start = frag.position()
                    frag_end = frag_start + frag.length()
                    ov_start = max(start, frag_start)
                    ov_end = min(end, frag_end)
                    if ov_end > ov_start:
                        ov_text = frag.text()[ov_start - frag_start : ov_end - frag_start]
                        if ov_text.strip():
                            saw_non_ws = True
                            if not pred(frag.charFormat()):
                                return False
                it += 1
            if blk == end_blk:
                break
            blk = blk.next()
        if saw_non_ws:
            return True
        probe = QTextCursor(doc)
        probe.setPosition(min(start + 1, end))
        return bool(pred(probe.charFormat()))

    def toggle_bold(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cur_bold = self._selection_has_format(
            cursor, lambda f: f.fontWeight() >= int(QFont.Weight.Bold)
        )
        cf = QTextCharFormat()
        cf.setFontWeight(int(QFont.Weight.Normal if cur_bold else QFont.Weight.Bold))
        self.mergeCurrentCharFormat(cf)
        self.format_state_changed.emit()

    def toggle_italic(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cur_italic = self._selection_has_format(cursor, lambda f: f.fontItalic())
        cf = QTextCharFormat()
        cf.setFontItalic(not cur_italic)
        self.mergeCurrentCharFormat(cf)
        self.format_state_changed.emit()

    def toggle_underline(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        new_val = not self._selection_has_format(
            cursor, lambda f: bool(f.property(PROP_UNDERLINE))
        )
        cf = QTextCharFormat()
        cf.setProperty(PROP_UNDERLINE, new_val)
        cf.setFontUnderline(new_val)
        self.mergeCurrentCharFormat(cf)
        self.format_state_changed.emit()

    def toggle_strikethrough(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cur_strike = self._selection_has_format(cursor, lambda f: f.fontStrikeOut())
        cf = QTextCharFormat()
        cf.setFontStrikeOut(not cur_strike)
        self.mergeCurrentCharFormat(cf)
        self.format_state_changed.emit()

    def toggle_highlight(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        is_hl = self._selection_has_format(cursor, lambda f: bool(f.property(PROP_HIGHLIGHT)))
        if is_hl:
            cf = QTextCharFormat()
            cf.setProperty(PROP_HIGHLIGHT, False)
            cf.setBackground(QColor(Qt.GlobalColor.transparent))
            cf.setForeground(QColor(self._palette.text))
        else:
            cf = make_highlight_char_format(QTextCharFormat(), self._palette)
        self.mergeCurrentCharFormat(cf)
        self.format_state_changed.emit()

    def toggle_inline_code(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        is_code = self._selection_has_format(cursor, lambda f: bool(f.property(PROP_INLINE_CODE)))
        if is_code:
            cf = make_body_char_format(self._palette, self._typo)
            cf.setProperty(PROP_INLINE_CODE, False)
            cf.setBackground(QColor(Qt.GlobalColor.transparent))
        else:
            cf = make_inline_code_char_format(cursor.charFormat(), self._palette, self._typo)
        self.mergeCurrentCharFormat(cf)
        self.format_state_changed.emit()

    def clear_formatting(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        doc = self.document()
        clean_cf = make_body_char_format(self._palette, self._typo)
        clean_cf.setProperty(PROP_HIGHLIGHT, False)
        clean_cf.setProperty(PROP_UNDERLINE, False)
        clean_cf.setProperty(PROP_INLINE_CODE, False)
        clean_cf.setAnchor(False)
        clean_cf.setAnchorHref("")
        clean_cf.setBackground(QColor(Qt.GlobalColor.transparent))
        clean_cf.setForeground(QColor(self._palette.text))
        clean_bf = make_body_block_format(self._typo)

        cursor.beginEditBlock()
        if cursor.hasSelection():
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            first_blk = doc.findBlock(start)
            last_blk = doc.findBlock(end)
            clear_blocks = (first_blk != last_blk) or (
                cursor.selectedText().strip() == first_blk.text().strip()
            )
            cursor.setCharFormat(clean_cf)
            if clear_blocks:
                blk = first_blk
                while blk.isValid():
                    tlist = blk.textList()
                    if tlist is not None:
                        tlist.remove(blk)
                    blk_cur = QTextCursor(blk)
                    blk_cur.setBlockFormat(clean_bf)
                    if blk == last_blk:
                        break
                    blk = blk.next()
        else:
            blk = cursor.block()
            tlist = blk.textList()
            if tlist is not None:
                tlist.remove(blk)
            blk_cur = QTextCursor(blk)
            blk_cur.setBlockFormat(clean_bf)
            blk_cur.movePosition(
                QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
            )
            blk_cur.setCharFormat(clean_cf)
            self.setCurrentCharFormat(clean_cf)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.format_state_changed.emit()

    def _apply_list_style(
        self,
        style: QTextListFormat.Style,
        checked_marker: Optional[QTextBlockFormat.MarkerType] = None,
    ) -> None:
        cursor = self.textCursor()
        cursor.beginEditBlock()
        self._apply_list_on_cursor(cursor, style, checked_marker)
        cursor.endEditBlock()
        self._finish_cursor_update(cursor)
        self.format_state_changed.emit()

    def toggle_bullet_list(self) -> None:
        if not self.isReadOnly():
            self._apply_list_style(QTextListFormat.Style.ListDisc)

    def toggle_numbered_list(self) -> None:
        if not self.isReadOnly():
            self._apply_list_style(QTextListFormat.Style.ListDecimal)

    def toggle_checklist(self) -> None:
        if not self.isReadOnly():
            self._apply_list_style(
                QTextListFormat.Style.ListDisc,
                checked_marker=QTextBlockFormat.MarkerType.Unchecked,
            )

    def toggle_blockquote(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        self._apply_blockquote_on_cursor(cursor)
        cursor.endEditBlock()
        self._finish_cursor_update(cursor)
        self.viewport().update()
        self.format_state_changed.emit()

    def insert_code_block(self, lang: str = "") -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        if cursor.block().textList() is not None:
            cursor.block().textList().remove(cursor.block())
        bf, cf = make_codeblock_formats(self._palette, self._typo, lang=lang)
        if cursor.block().text().strip() != "":
            cursor.insertBlock(bf, cf)
        else:
            cursor.setBlockFormat(bf)
            cursor.setCharFormat(cf)
            cursor.setBlockCharFormat(cf)
        cursor.endEditBlock()
        self._finish_cursor_update(cursor)
        self.viewport().update()
        self.format_state_changed.emit()

    def insert_horizontal_rule(self) -> None:
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        if cursor.block().text().strip() != "":
            cursor.insertBlock(make_hr_block_format(), make_body_char_format(self._palette, self._typo))
        else:
            cursor.setBlockFormat(make_hr_block_format())
        cursor.insertText("\u200b", make_body_char_format(self._palette, self._typo))
        cursor.insertBlock(
            make_body_block_format(self._typo),
            make_body_char_format(self._palette, self._typo),
        )
        cursor.endEditBlock()
        self._finish_cursor_update(cursor)
        self.viewport().update()

    def insert_table(self, rows: int = 3, cols: int = 3) -> None:
        if self.isReadOnly():
            return
        rows = max(2, rows)
        cols = max(1, cols)
        cursor = self.textCursor()
        cursor.beginEditBlock()

        if cursor.block().text().strip() != "":
            cursor.insertBlock(
                make_body_block_format(self._typo),
                make_body_char_format(self._palette, self._typo),
            )

        t_fmt = QTextTableFormat()
        t_fmt.setBorder(1.0)
        t_fmt.setBorderBrush(QColor(self._palette.table_border))
        t_fmt.setBorderStyle(QTextTableFormat.BorderStyle.BorderStyle_Solid)
        t_fmt.setCellPadding(8)
        t_fmt.setCellSpacing(0)
        t_fmt.setTopMargin(8)
        t_fmt.setBottomMargin(10)
        t_fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))

        table = cursor.insertTable(rows, cols, t_fmt)
        header_cell_fmt = QTextTableCellFormat()
        header_cell_fmt.setBackground(QColor(self._palette.table_header_bg))
        body_cell_fmt = QTextTableCellFormat()
        body_cell_fmt.setBackground(QColor(self._palette.canvas))

        for r in range(rows):
            for c in range(cols):
                cell = table.cellAt(r, c)
                cell.setFormat(header_cell_fmt if r == 0 else body_cell_fmt)
                cc = cell.firstCursorPosition()
                cf = make_body_char_format(self._palette, self._typo)
                if r == 0:
                    cf.setFontWeight(int(QFont.Weight.Bold))
                    cc.insertText(f"제목 {c + 1}", cf)
                else:
                    cc.setCharFormat(cf)

        target_cursor = table.cellAt(1, 0).firstCursorPosition()
        cursor.endEditBlock()
        self._finish_cursor_update(target_cursor)
        self.format_state_changed.emit()

    def insert_link(self, text: str, url: str) -> None:
        if self.isReadOnly() or not url.strip():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        display = text.strip() or url.strip()
        cf = QTextCharFormat(cursor.charFormat())
        cf.setAnchor(True)
        cf.setAnchorHref(url.strip())
        cf.setForeground(QColor(self._palette.accent))
        cf.setFontUnderline(True)
        cursor.insertText(display, cf)
        # Insert trailing normal space format so subsequent typing isn't underlined link
        normal_cf = make_body_char_format(self._palette, self._typo)
        cursor.setCharFormat(normal_cf)
        cursor.endEditBlock()
        self._finish_cursor_update(cursor)

    def _insert_qimage(self, img: QImage, alt: str, src: str) -> None:
        if img.width() > MAX_INLINE_IMAGE_WIDTH:
            img = img.scaledToWidth(
                MAX_INLINE_IMAGE_WIDTH, Qt.TransformationMode.SmoothTransformation
            )
        key = src or f"pasted_{id(img)}.png"
        self.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(key), img)
        img_fmt = QTextImageFormat()
        img_fmt.setName(key)
        img_fmt.setWidth(img.width())
        img_fmt.setHeight(img.height())
        img_fmt.setProperty(PROP_IMAGE_ALT, alt)
        img_fmt.setProperty(PROP_IMAGE_ORIG_SRC, src)
        self.textCursor().insertImage(img_fmt)

    def insert_image(self, file_path: str, alt: str = "") -> None:
        if self.isReadOnly():
            return
        p = Path(file_path)
        if not p.exists():
            return
        img = QImage(str(p))
        if img.isNull():
            return
        src = str(p)
        if self._base_dir:
            try:
                src = str(p.relative_to(Path(self._base_dir)))
            except ValueError:
                src = str(p)
        self._insert_qimage(img, alt=alt or p.stem, src=src)

    def get_active_format_state(self) -> dict:
        cursor = self.textCursor()
        block = cursor.block()
        bf = block.blockFormat()
        cf = cursor.charFormat()
        tlist = block.textList()
        marker = bf.marker()

        is_checklist = tlist is not None and marker in (
            QTextBlockFormat.MarkerType.Checked,
            QTextBlockFormat.MarkerType.Unchecked,
        )
        is_bullet = (
            tlist is not None
            and not is_checklist
            and tlist.format().style() == QTextListFormat.Style.ListDisc
        )
        is_numbered = (
            tlist is not None
            and not is_checklist
            and tlist.format().style() == QTextListFormat.Style.ListDecimal
        )

        return {
            "heading_level": bf.headingLevel(),
            "bold": (
                bf.headingLevel() == 0
                and self._selection_has_format(
                    cursor, lambda f: f.fontWeight() >= int(QFont.Weight.Bold)
                )
            ),
            "italic": self._selection_has_format(cursor, lambda f: f.fontItalic()),
            "underline": self._selection_has_format(
                cursor, lambda f: bool(f.property(PROP_UNDERLINE))
            ),
            "strike": self._selection_has_format(cursor, lambda f: f.fontStrikeOut()),
            "highlight": self._selection_has_format(
                cursor, lambda f: bool(f.property(PROP_HIGHLIGHT))
            ),
            "inline_code": self._selection_has_format(
                cursor, lambda f: bool(f.property(PROP_INLINE_CODE))
            ),
            "bullet_list": is_bullet,
            "numbered_list": is_numbered,
            "checklist": is_checklist,
            "blockquote": bf.property(PROP_BLOCK_KIND) == BLOCK_KIND_QUOTE,
            "codeblock": bf.property(PROP_BLOCK_KIND) == BLOCK_KIND_CODE,
            "block_number": block.blockNumber(),
        }

    def jump_to_block(self, block_number: int) -> None:
        block = self.document().findBlockByNumber(block_number)
        if not block.isValid():
            return
        cur = QTextCursor(block)
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        # Scroll so the heading lands near the top third of the viewport
        c_rect = self.cursorRect(cur)
        sb = self.verticalScrollBar()
        sb.setValue(max(0, sb.value() + c_rect.top() - 40))
        self.setFocus()
