"""Direct PDF viewer, annotation editor, page organizer, and atomic PDF saver via PyMuPDF."""

from __future__ import annotations

import html
import os
import re
import uuid
from pathlib import Path
from typing import Callable, Optional

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
    QWheelEvent,
)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from md_editor.icons import make_icon
from md_editor.md_codec import DocumentStats, TocEntry, TypographyConfig
from md_editor.themes import LIGHT_PALETTE, ThemePalette

_PAGE_TOKEN_RE = re.compile(r"^(\d+)(?:\s*-\s*(\d+))?$")


def parse_page_range(spec: str, total_pages: int) -> list[int]:
    """Parse 1-based page range spec like '1-3, 5' into sorted unique 0-based indices."""
    if total_pages <= 0:
        raise ValueError("문서에 페이지가 없습니다.")
    raw = (spec or "").strip()
    if not raw:
        raise ValueError("페이지 범위를 입력해 주세요. (예: 1-3, 5)")

    indices: set[int] = set()
    for chunk in [p.strip() for p in raw.split(",") if p.strip()]:
        m = _PAGE_TOKEN_RE.match(chunk)
        if not m:
            raise ValueError(f"올바르지 않은 페이지 형식입니다: '{chunk}' (예: 1-3, 5)")
        start_p = int(m.group(1))
        end_p = int(m.group(2)) if m.group(2) is not None else start_p
        if start_p <= 0 or end_p <= 0 or start_p > end_p:
            raise ValueError(f"올바르지 않은 페이지 범위입니다: '{chunk}'")
        if end_p > total_pages:
            raise ValueError(f"총 {total_pages}페이지 범위를 벗어났습니다: '{chunk}'")
        for pno in range(start_p - 1, end_p):
            indices.add(pno)

    if not indices:
        raise ValueError("추출할 페이지를 지정해 주세요.")
    return sorted(indices)


def save_pdf_atomic(doc: pymupdf.Document, target_path: Path) -> None:
    """Save a PyMuPDF document safely via a sibling temporary file and atomic replace."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.stem}.{uuid.uuid4().hex[:8]}.tmp.pdf")
    try:
        doc.save(str(tmp_path), garbage=3, deflate=True)
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    c = QColor(hex_color)
    if not c.isValid():
        return (0.11, 0.25, 0.68)
    return (c.redF(), c.greenF(), c.blueF())


class _PdfFreeTextDialog(QDialog):
    """Lightweight dialog for inserting or editing a PDF FreeText text box."""

    COLOR_CHOICES: tuple[tuple[str, str], ...] = (
        ("검정", "#111827"),
        ("파랑", "#1D4ED8"),
        ("빨강", "#DC2626"),
        ("초록", "#15803D"),
    )

    def __init__(
        self,
        initial_text: str = "",
        title: str = "PDF 텍스트 상자",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        root.addWidget(QLabel("PDF 페이지에 넣을 내용을 입력하세요:"))
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("여기에 텍스트를 입력하세요 (한글/영문 지원)")
        self.text_edit.setPlainText(initial_text)
        self.text_edit.setMinimumHeight(96)
        root.addWidget(self.text_edit)

        form = QFormLayout()
        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 36)
        self.size_spin.setValue(12)
        self.size_spin.setSuffix(" pt")
        form.addRow("글자 크기:", self.size_spin)

        self.color_combo = QComboBox()
        for label, hex_val in self.COLOR_CHOICES:
            self.color_combo.addItem(label, hex_val)
        self.color_combo.setCurrentIndex(1)  # default 파랑 for clear visual contrast
        form.addRow("글자 색상:", self.color_combo)
        root.addLayout(form)

        self.chk_bg = QCheckBox("연노랑 배경 상자 및 테두리 표시")
        self.chk_bg.setChecked(True)
        root.addWidget(self.chk_bg)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("적용")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

        self.text_edit.setFocus()

    def values(self) -> tuple[str, int, str, bool]:
        return (
            self.text_edit.toPlainText().strip(),
            int(self.size_spin.value()),
            str(self.color_combo.currentData() or "#1D4ED8"),
            bool(self.chk_bg.isChecked()),
        )


class _PdfPageWidget(QWidget):
    """Interactive canvas displaying one PDF page and emitting annotation gestures."""

    markup_requested = Signal(int, str, object)  # page_index, tool, list[tuple[float,float,float,float]]
    note_requested = Signal(int, float, float)  # page_index, x_pt, y_pt
    freetext_requested = Signal(int, float, float, float, float)  # page_index, x0, y0, x1, y1
    delete_annot_requested = Signal(int, float, float)  # page_index, x_pt, y_pt
    annot_edit_requested = Signal(int, int)  # page_index, annot_xref
    page_rotate_requested = Signal(int, int)  # page_index, delta_deg
    page_delete_requested = Signal(int)  # page_index
    selection_changed = Signal()
    zoom_delta_requested = Signal(int)

    def __init__(
        self,
        page_index: int,
        page_w_pt: float,
        page_h_pt: float,
        scale: float,
        tool_getter: Callable[[], str],
        page_getter: Callable[[int], Optional[pymupdf.Page]],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.page_index = page_index
        self.page_w_pt = max(10.0, float(page_w_pt))
        self.page_h_pt = max(10.0, float(page_h_pt))
        self._scale = max(0.25, float(scale))
        self._tool_getter = tool_getter
        self._page_getter = page_getter

        self._pixmap: Optional[QPixmap] = None
        self._rendered_scale: float = 0.0
        self._rendered_dpr: float = 0.0

        self._dragging: bool = False
        self._drag_start_pt: Optional[tuple[float, float]] = None
        self._drag_end_pt: Optional[tuple[float, float]] = None

        self._selected_word_rects: list[tuple[float, float, float, float]] = []
        self._selected_text: str = ""
        self.search_rects: list[tuple[float, float, float, float]] = []
        self.active_search_rect: Optional[tuple[float, float, float, float]] = None

        self.setMouseTracking(True)
        self._sync_size()

    def _sync_size(self) -> None:
        w_px = max(120, round(self.page_w_pt * self._scale))
        h_px = max(120, round(self.page_h_pt * self._scale))
        self.setFixedSize(w_px, h_px)

    def update_geometry_spec(self, page_w_pt: float, page_h_pt: float, scale: float) -> None:
        new_w = max(10.0, float(page_w_pt))
        new_h = max(10.0, float(page_h_pt))
        new_s = max(0.25, float(scale))
        if (
            abs(new_w - self.page_w_pt) > 0.1
            or abs(new_h - self.page_h_pt) > 0.1
            or abs(new_s - self._scale) > 0.005
        ):
            self.page_w_pt = new_w
            self.page_h_pt = new_h
            self._scale = new_s
            self.invalidate_pixmap()
            self._sync_size()
            self.update()

    def invalidate_pixmap(self) -> None:
        self._pixmap = None
        self._rendered_scale = 0.0
        self._rendered_dpr = 0.0

    def selected_text(self) -> str:
        return self._selected_text

    def selected_rects(self) -> list[tuple[float, float, float, float]]:
        return list(self._selected_word_rects)

    def clear_selection(self) -> None:
        if self._selected_word_rects or self._selected_text:
            self._selected_word_rects = []
            self._selected_text = ""
            self.update()

    def ensure_rendered(self) -> None:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        if (
            self._pixmap is not None
            and abs(self._rendered_scale - self._scale) <= 0.005
            and abs(self._rendered_dpr - dpr) <= 0.05
        ):
            return
        page = self._page_getter(self.page_index)
        if page is None:
            return
        render_scale = self._scale * dpr
        pix = page.get_pixmap(matrix=pymupdf.Matrix(render_scale, render_scale), alpha=False)
        qimg = QImage(
            pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888
        ).copy()
        pm = QPixmap.fromImage(qimg)
        pm.setDevicePixelRatio(dpr)
        self._pixmap = pm
        self._rendered_scale = self._scale
        self._rendered_dpr = dpr

    def _to_pdf_pt(self, pos: QPointF) -> tuple[float, float]:
        x = max(0.0, min(self.page_w_pt, float(pos.x()) / self._scale))
        y = max(0.0, min(self.page_h_pt, float(pos.y()) / self._scale))
        return x, y

    def _find_annot_at(self, pt_x: float, pt_y: float) -> Optional[pymupdf.Annot]:
        page = self._page_getter(self.page_index)
        if page is None:
            return None
        pt = pymupdf.Point(pt_x, pt_y)
        matched: Optional[pymupdf.Annot] = None
        for annot in page.annots():
            r = annot.rect
            inflated = pymupdf.Rect(r.x0 - 4, r.y0 - 4, r.x1 + 4, r.y1 + 4)
            if inflated.contains(pt):
                matched = annot
        return matched

    @staticmethod
    def _annot_label(annot: pymupdf.Annot) -> str:
        tname = annot.type[1] if isinstance(annot.type, (tuple, list)) and len(annot.type) > 1 else ""
        names = {
            "Highlight": "형광펜",
            "Underline": "밑줄",
            "StrikeOut": "취소선",
            "Text": "메모",
            "FreeText": "텍스트 상자",
        }
        kind = names.get(tname, tname or "주석")
        content = str((annot.info or {}).get("content") or "").strip()
        if content:
            preview = content if len(content) <= 120 else content[:117] + "..."
            return f"[{kind}] {preview}"
        return f"[{kind}] (우클릭/지우개로 삭제 가능)"

    def _collect_words_in_rect(
        self, rect_pt: tuple[float, float, float, float]
    ) -> tuple[list[tuple[float, float, float, float]], str]:
        page = self._page_getter(self.page_index)
        if page is None:
            return [], ""
        rx0, ry0, rx1, ry1 = rect_pt
        try:
            words = page.get_text("words")
        except Exception:
            words = []

        line_groups: dict[tuple[int, int], list[tuple[float, float, float, float, str]]] = {}
        ordered: list[tuple[float, float, float, float, int, int, int, str]] = []
        for w in words:
            wx0, wy0, wx1, wy1, txt, blk_no, line_no, word_no = w[:8]
            if wx1 < rx0 or wx0 > rx1 or wy1 < ry0 or wy0 > ry1:
                continue
            ordered.append((float(wx0), float(wy0), float(wx1), float(wy1), int(blk_no), int(line_no), int(word_no), str(txt)))

        ordered.sort(key=lambda item: (item[4], item[5], item[6]))
        for wx0, wy0, wx1, wy1, blk_no, line_no, _word_no, txt in ordered:
            line_groups.setdefault((blk_no, line_no), []).append((wx0, wy0, wx1, wy1, txt))

        merged_rects: list[tuple[float, float, float, float]] = []
        line_texts: list[str] = []
        for key in sorted(line_groups.keys()):
            grp = line_groups[key]
            lx0 = min(item[0] for item in grp)
            ly0 = min(item[1] for item in grp)
            lx1 = max(item[2] for item in grp)
            ly1 = max(item[3] for item in grp)
            merged_rects.append((lx0, ly0, lx1, ly1))
            line_texts.append(" ".join(item[4] for item in grp))

        return merged_rects, "\n".join(line_texts)

    def _update_cursor_for_tool(self, tool: str) -> None:
        if tool == "select":
            self.setCursor(Qt.CursorShape.IBeamCursor)
        elif tool in ("highlight", "underline", "strikeout", "note", "freetext", "delete"):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            tool = self._tool_getter()
            self._update_cursor_for_tool(tool)
            pt = self._to_pdf_pt(event.position())
            self._dragging = True
            self._drag_start_pt = pt
            self._drag_end_pt = pt
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        tool = self._tool_getter()
        self._update_cursor_for_tool(tool)
        if self._dragging:
            self._drag_end_pt = self._to_pdf_pt(event.position())
            self.update()
            event.accept()
            return
        pt = self._to_pdf_pt(event.position())
        annot = self._find_annot_at(pt[0], pt[1])
        self.setToolTip(self._annot_label(annot) if annot is not None else "")
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pt = self._to_pdf_pt(event.position())
            annot = self._find_annot_at(pt[0], pt[1])
            if annot is not None:
                tname = annot.type[1] if isinstance(annot.type, (tuple, list)) and len(annot.type) > 1 else ""
                if tname in ("Text", "FreeText"):
                    self._dragging = False
                    self._drag_start_pt = None
                    self._drag_end_pt = None
                    self.annot_edit_requested.emit(self.page_index, int(annot.xref))
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            start_pt = self._drag_start_pt or self._to_pdf_pt(event.position())
            end_pt = self._to_pdf_pt(event.position())
            self._drag_start_pt = None
            self._drag_end_pt = None

            rx0, rx1 = min(start_pt[0], end_pt[0]), max(start_pt[0], end_pt[0])
            ry0, ry1 = min(start_pt[1], end_pt[1]), max(start_pt[1], end_pt[1])
            w_pt = rx1 - rx0
            h_pt = ry1 - ry0
            tool = self._tool_getter()

            if tool == "select":
                if w_pt < 3.0 and h_pt < 3.0:
                    self.clear_selection()
                else:
                    rects, txt = self._collect_words_in_rect((rx0, ry0, rx1, ry1))
                    self._selected_word_rects = rects
                    self._selected_text = txt
                self.selection_changed.emit()
                self.update()
            elif tool in ("highlight", "underline", "strikeout"):
                if w_pt >= 4.0 or h_pt >= 4.0:
                    rects, _txt = self._collect_words_in_rect((rx0, ry0, rx1, ry1))
                    if not rects and w_pt >= 6.0 and h_pt >= 6.0:
                        rects = [(rx0, ry0, rx1, ry1)]
                    if rects:
                        self.markup_requested.emit(self.page_index, tool, rects)
                self.update()
            elif tool == "note":
                self.note_requested.emit(self.page_index, end_pt[0], end_pt[1])
                self.update()
            elif tool == "freetext":
                if w_pt >= 40.0 and h_pt >= 20.0:
                    rect = (rx0, ry0, rx1, ry1)
                else:
                    box_w = min(220.0, max(100.0, self.page_w_pt - 16.0))
                    box_h = min(54.0, max(32.0, self.page_h_pt - 16.0))
                    bx0 = max(8.0, min(end_pt[0], self.page_w_pt - box_w - 8.0))
                    by0 = max(8.0, min(end_pt[1], self.page_h_pt - box_h - 8.0))
                    rect = (bx0, by0, bx0 + box_w, by0 + box_h)
                self.freetext_requested.emit(self.page_index, *rect)
                self.update()
            elif tool == "delete":
                self.delete_annot_requested.emit(self.page_index, end_pt[0], end_pt[1])
                self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta_y = event.angleDelta().y()
            if delta_y > 0:
                self.zoom_delta_requested.emit(10)
            elif delta_y < 0:
                self.zoom_delta_requested.emit(-10)
            event.accept()
            return
        super().wheelEvent(event)

    def contextMenuEvent(self, event) -> None:
        pt = self._to_pdf_pt(QPointF(event.pos()))
        annot = self._find_annot_at(pt[0], pt[1])
        menu = QMenu(self)

        if self._selected_text:
            menu.addAction("선택 텍스트 복사", self._copy_selected)
        if self._selected_word_rects:
            sel_rects = list(self._selected_word_rects)
            menu.addAction(
                "선택 영역 형광펜 강조",
                lambda r=sel_rects: self.markup_requested.emit(self.page_index, "highlight", r),
            )
            menu.addAction(
                "선택 영역 밑줄",
                lambda r=sel_rects: self.markup_requested.emit(self.page_index, "underline", r),
            )
            menu.addAction(
                "선택 영역 취소선",
                lambda r=sel_rects: self.markup_requested.emit(self.page_index, "strikeout", r),
            )
            menu.addSeparator()

        if annot is not None:
            tname = annot.type[1] if isinstance(annot.type, (tuple, list)) and len(annot.type) > 1 else ""
            xref = int(annot.xref)
            if tname in ("Text", "FreeText"):
                menu.addAction(
                    "메모/텍스트 편집...",
                    lambda p=self.page_index, x=xref: self.annot_edit_requested.emit(p, x),
                )
            menu.addAction(
                "이 주석 삭제",
                lambda p=self.page_index, x=pt[0], y=pt[1]: self.delete_annot_requested.emit(p, x, y),
            )
            menu.addSeparator()

        menu.addAction(
            "여기에 메모 추가...",
            lambda p=self.page_index, x=pt[0], y=pt[1]: self.note_requested.emit(p, x, y),
        )
        box_w = min(220.0, max(100.0, self.page_w_pt - 16.0))
        box_h = min(54.0, max(32.0, self.page_h_pt - 16.0))
        bx0 = max(8.0, min(pt[0], self.page_w_pt - box_w - 8.0))
        by0 = max(8.0, min(pt[1], self.page_h_pt - box_h - 8.0))
        menu.addAction(
            "여기에 텍스트 상자 추가...",
            lambda p=self.page_index, r=(bx0, by0, bx0 + box_w, by0 + box_h): self.freetext_requested.emit(p, *r),
        )
        menu.addSeparator()
        menu.addAction(
            "이 페이지 오른쪽 90° 회전",
            lambda p=self.page_index: self.page_rotate_requested.emit(p, 90),
        )
        menu.addAction(
            "이 페이지 삭제",
            lambda p=self.page_index: self.page_delete_requested.emit(p),
        )
        menu.exec(event.globalPos())

    def _copy_selected(self) -> None:
        if not self._selected_text:
            return
        cb = QApplication.clipboard()
        if cb:
            cb.setText(self._selected_text)

    def paintEvent(self, event) -> None:
        self.ensure_rendered()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._pixmap is not None:
            painter.drawPixmap(self.rect(), self._pixmap)
        else:
            painter.fillRect(self.rect(), QColor("#FFFFFF"))

        s = self._scale
        # Search highlights
        if self.search_rects:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(250, 204, 21, 95))
            for x0, y0, x1, y1 in self.search_rects:
                painter.drawRect(QRectF(x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s))
        if self.active_search_rect is not None:
            x0, y0, x1, y1 = self.active_search_rect
            painter.setPen(QPen(QColor("#EA580C"), 1.6))
            painter.setBrush(QColor(249, 115, 22, 115))
            painter.drawRect(QRectF(x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s))

        # Word selection overlay
        if self._selected_word_rects:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(37, 99, 235, 65))
            for x0, y0, x1, y1 in self._selected_word_rects:
                painter.drawRect(QRectF(x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s))

        # Active drag rubber band
        if self._dragging and self._drag_start_pt and self._drag_end_pt:
            x0, y0 = self._drag_start_pt
            x1, y1 = self._drag_end_pt
            rx0, rx1 = min(x0, x1) * s, max(x0, x1) * s
            ry0, ry1 = min(y0, y1) * s, max(y0, y1) * s
            tool = self._tool_getter()
            if tool == "highlight":
                border, fill = QColor("#CA8A04"), QColor(250, 204, 21, 90)
            elif tool == "strikeout":
                border, fill = QColor("#DC2626"), QColor(239, 68, 68, 55)
            else:
                border, fill = QColor("#2563EB"), QColor(59, 130, 246, 55)
            painter.setPen(QPen(border, 1.4, Qt.PenStyle.DashLine))
            painter.setBrush(fill)
            painter.drawRect(QRectF(rx0, ry0, max(2.0, rx1 - rx0), max(2.0, ry1 - ry0)))

        # Crisp paper border
        painter.setPen(QPen(QColor(0, 0, 0, 38), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()


class PdfTab(QWidget):
    """Per-tab direct PDF viewer, annotation & page editor, search, print, and atomic save."""

    is_compare_tab: bool = False
    is_pdf_tab: bool = True

    dirty_changed = Signal(bool)
    content_changed = Signal()
    zoom_step_requested = Signal(int)
    file_dropped = Signal(str)
    status_message = Signal(str)
    convert_to_markdown_requested = Signal()
    file_saved = Signal(str)

    _MAX_UNDO = 15

    def __init__(
        self,
        palette: ThemePalette = LIGHT_PALETTE,
        typo: Optional[TypographyConfig] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._palette: ThemePalette = palette
        self._typo: TypographyConfig = typo or TypographyConfig()
        self._scale: float = max(0.5, min(2.5, self._typo.scale))

        self.file_path: Optional[Path] = None
        self.display_name_override: Optional[str] = None
        self.suggested_save_path: Optional[Path] = None
        self.is_dirty: bool = False
        self.is_sample: bool = False
        self.mode: str = "pdf"
        self.code_language: str = ""
        self.file_encoding: str = "binary"
        self.file_line_ending: str = ""

        self._doc: Optional[pymupdf.Document] = None
        self._undo_stack: list[bytes] = []
        self._redo_stack: list[bytes] = []
        self._disk_signature: Optional[tuple[int, int]] = None
        self._current_tool: str = "select"
        self._current_page: int = 0
        self._page_widgets: list[_PdfPageWidget] = []

        self._search_matches: list[tuple[int, tuple[float, float, float, float]]] = []
        self._search_index: int = -1

        self.setAcceptDrops(True)
        self._build_ui()
        self._bind_shortcuts()
        self.destroyed.connect(self._cleanup_doc)
        self.apply_theme_and_typography(self._palette, self._typo, rerender=False)

    def _cleanup_doc(self) -> None:
        doc = getattr(self, "_doc", None)
        if doc is not None:
            self._doc = None
            try:
                doc.close()
            except Exception:
                pass

    def _bind_shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        sc_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        sc_undo.setContext(ctx)
        sc_undo.activated.connect(self._handle_shortcut_undo)

        for seq in ("Ctrl+Y", "Ctrl+Shift+Z"):
            sc_redo = QShortcut(QKeySequence(seq), self)
            sc_redo.setContext(ctx)
            sc_redo.activated.connect(self._handle_shortcut_redo)

        sc_copy = QShortcut(QKeySequence("Ctrl+C"), self)
        sc_copy.setContext(ctx)
        sc_copy.activated.connect(self._handle_shortcut_copy)

    def _handle_shortcut_undo(self) -> None:
        fw = QApplication.focusWidget()
        if fw is self.find_input:
            self.find_input.undo()
            return
        if fw is self.page_spin:
            return
        self.undo()

    def _handle_shortcut_redo(self) -> None:
        fw = QApplication.focusWidget()
        if fw is self.find_input:
            self.find_input.redo()
            return
        if fw is self.page_spin:
            return
        self.redo()

    def _handle_shortcut_copy(self) -> None:
        fw = QApplication.focusWidget()
        if fw is self.find_input:
            self.find_input.copy()
            return
        if self.page_spin.hasFocus():
            return
        self.copy()

    # ------------------------------------------------------------------
    # Tab Protocol Compatibility Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def is_markdown_file() -> bool:
        return False

    @staticmethod
    def is_non_markdown() -> bool:
        return True

    @staticmethod
    def is_code_file() -> bool:
        return False

    @staticmethod
    def is_reusable_blank() -> bool:
        return False

    def display_title(self) -> str:
        if self.display_name_override:
            return self.display_name_override
        if self.file_path is not None:
            return self.file_path.name
        return "제목 없음.pdf"

    def tab_label(self) -> str:
        prefix = "*" if self.is_dirty else ""
        return f"{prefix}{self.display_title()}"

    def tooltip_text(self) -> str:
        loc = str(self.file_path) if self.file_path else "저장되지 않은 PDF"
        return (
            f"{loc}\n"
            f"PDF 페이지: {self.page_count()}페이지 · 주석: {self.total_annotation_count()}개"
        )

    def effective_base_dir(self) -> Optional[str]:
        return str(self.file_path.parent) if self.file_path is not None else None

    def set_dirty(self, dirty: bool) -> None:
        val = bool(dirty)
        if val != self.is_dirty:
            self.is_dirty = val
            self.dirty_changed.emit(val)

    def active_editor(self) -> "PdfTab":
        return self

    def current_markdown(self) -> str:
        return ""

    def exportable_markdown(self) -> str:
        return ""

    def current_plain_text(self) -> str:
        if self._doc is None:
            return ""
        return "\n\n".join(page.get_text("text") for page in self._doc)

    @staticmethod
    def _read_disk_signature(path: Optional[Path]) -> Optional[tuple[int, int]]:
        if path is None:
            return None
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def refresh_disk_signature(self) -> None:
        self._disk_signature = self._read_disk_signature(self.file_path)

    def check_external_change(self) -> str:
        if self.file_path is None or self._disk_signature is None:
            return "ok"
        if not self.file_path.exists():
            return "missing"
        cur = self._read_disk_signature(self.file_path)
        if cur is not None and cur != self._disk_signature:
            return "modified"
        return "ok"

    def dismiss_external_change(self) -> None:
        self.refresh_disk_signature()

    def serialize_session_entry(self) -> Optional[dict]:
        if self.file_path is None:
            return None
        return {
            "kind": "pdf",
            "file_path": str(self.file_path),
            "current_page": self._current_page,
        }

    # ------------------------------------------------------------------
    # Editor-Like Interface Methods (Menu / Shortcuts Dispatch)
    # ------------------------------------------------------------------

    def copy(self) -> None:
        parts = [w.selected_text() for w in self._page_widgets if w.selected_text()]
        if parts:
            cb = QApplication.clipboard()
            if cb:
                cb.setText("\n".join(parts))
                self.status_message.emit("선택한 PDF 텍스트를 복사했습니다.")

    @staticmethod
    def cut() -> None:
        return

    @staticmethod
    def paste() -> None:
        return

    @staticmethod
    def paste_plain_text() -> None:
        return

    def jump_to_block(self, block_number: int) -> None:
        self.jump_to_page(block_number)

    # ------------------------------------------------------------------
    # UI Setup & Theme
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Toolbar
        self.toolbar = QFrame()
        self.toolbar.setObjectName("PdfToolbar")
        tb = QHBoxLayout(self.toolbar)
        tb.setContentsMargins(8, 4, 8, 4)
        tb.setSpacing(4)

        self.btn_prev_page = QToolButton()
        self.btn_prev_page.setObjectName("PdfActionBtn")
        self.btn_prev_page.setToolTip("이전 페이지")
        self.btn_prev_page.setIconSize(QSize(14, 14))
        self.btn_prev_page.clicked.connect(lambda: self.jump_to_page(self._current_page - 1))

        self.page_spin = QSpinBox()
        self.page_spin.setObjectName("PdfPageSpin")
        self.page_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.page_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_spin.setMinimum(1)
        self.page_spin.setMaximum(1)
        self.page_spin.setFixedWidth(44)
        self.page_spin.valueChanged.connect(lambda v: self.jump_to_page(v - 1))

        self.page_total_label = QLabel("/ 0")
        self.page_total_label.setObjectName("DocStatsLabel")

        self.btn_next_page = QToolButton()
        self.btn_next_page.setObjectName("PdfActionBtn")
        self.btn_next_page.setToolTip("다음 페이지")
        self.btn_next_page.setIconSize(QSize(14, 14))
        self.btn_next_page.clicked.connect(lambda: self.jump_to_page(self._current_page + 1))

        tb.addWidget(self.btn_prev_page)
        tb.addWidget(self.page_spin)
        tb.addWidget(self.page_total_label)
        tb.addWidget(self.btn_next_page)
        tb.addWidget(self._make_vsep())

        # Exclusive interactive tool buttons
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_buttons: dict[str, tuple[QToolButton, str]] = {}

        tool_defs = [
            ("select", "선택", "pointer", "텍스트 선택 및 주석 더블클릭 편집"),
            ("highlight", "형광펜", "highlighter", "드래그한 영역에 형광펜 주석 추가"),
            ("underline", "밑줄", "underline", "드래그한 영역에 밑줄 주석 추가"),
            ("strikeout", "취소선", "strikethrough", "드래그한 영역에 취소선 주석 추가"),
            ("note", "메모", "sticky_note", "클릭한 위치에 메모(스티키 노트) 추가"),
            ("freetext", "텍스트", "text_box", "클릭/드래그 영역에 자유 텍스트 상자 추가"),
            ("delete", "지우개", "eraser", "클릭한 주석 삭제"),
        ]
        for key, text, icon_name, tip in tool_defs:
            btn = QToolButton()
            btn.setObjectName("PdfToolBtn")
            btn.setCheckable(True)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda _chk=False, k=key: self.set_active_tool(k))
            self.tool_group.addButton(btn)
            self._tool_buttons[key] = (btn, icon_name)
            tb.addWidget(btn)
        self._tool_buttons["select"][0].setChecked(True)

        tb.addWidget(self._make_vsep())

        self.btn_undo = QToolButton()
        self.btn_undo.setObjectName("PdfActionBtn")
        self.btn_undo.setToolTip("PDF 편집 실행 취소 (Ctrl+Z)")
        self.btn_undo.setIconSize(QSize(15, 15))
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self.undo)

        self.btn_redo = QToolButton()
        self.btn_redo.setObjectName("PdfActionBtn")
        self.btn_redo.setToolTip("PDF 편집 다시 실행 (Ctrl+Y)")
        self.btn_redo.setIconSize(QSize(15, 15))
        self.btn_redo.setEnabled(False)
        self.btn_redo.clicked.connect(self.redo)

        tb.addWidget(self.btn_undo)
        tb.addWidget(self.btn_redo)
        tb.addWidget(self._make_vsep())

        # Page Operations Menu Button
        self.btn_pages_menu = QToolButton()
        self.btn_pages_menu.setObjectName("PdfActionBtn")
        self.btn_pages_menu.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_pages_menu.setText("페이지")
        self.btn_pages_menu.setToolTip("페이지 회전 · 순서 이동 · 삭제 · 추출 · PDF 병합")
        self.btn_pages_menu.setIconSize(QSize(14, 14))
        self.btn_pages_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        pages_menu = QMenu(self.btn_pages_menu)
        pages_menu.addAction("현재 페이지 오른쪽 90° 회전", lambda: self.rotate_current_page(90))
        pages_menu.addAction("현재 페이지 왼쪽 90° 회전", lambda: self.rotate_current_page(-90))
        pages_menu.addSeparator()
        pages_menu.addAction("현재 페이지 위로 이동", lambda: self.move_current_page(-1))
        pages_menu.addAction("현재 페이지 아래로 이동", lambda: self.move_current_page(1))
        pages_menu.addAction("현재 페이지 삭제", self.delete_current_page)
        pages_menu.addSeparator()
        pages_menu.addAction("다른 PDF 파일 병합...", self.prompt_merge_pdf)
        pages_menu.addAction("선택 페이지 추출 저장...", self.prompt_extract_pages)
        self.btn_pages_menu.setMenu(pages_menu)
        tb.addWidget(self.btn_pages_menu)

        tb.addStretch(1)

        self.btn_convert_md = QToolButton()
        self.btn_convert_md.setObjectName("PdfConvertBtn")
        self.btn_convert_md.setText("MD로 변환")
        self.btn_convert_md.setToolTip("현재 PDF 내용을 마크다운(.md) 문서로 변환하여 새 탭에서 편집")
        self.btn_convert_md.clicked.connect(self.convert_to_markdown_requested)
        tb.addWidget(self.btn_convert_md)

        root.addWidget(self.toolbar)

        # Inline PDF Find Bar (Ctrl+F)
        self.find_bar = QFrame()
        self.find_bar.setObjectName("PdfFindBar")
        fb = QHBoxLayout(self.find_bar)
        fb.setContentsMargins(10, 4, 10, 4)
        fb.setSpacing(6)
        fb.addWidget(QLabel("PDF 찾기:"))

        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("PDF 문서 내 텍스트 검색...")
        self.find_input.setClearButtonEnabled(True)
        self.find_input.setMinimumWidth(220)
        self.find_input.textChanged.connect(self._on_find_text_changed)
        self.find_input.returnPressed.connect(self.next_match)
        fb.addWidget(self.find_input, 1)

        self.find_count_label = QLabel("")
        self.find_count_label.setObjectName("DocStatsLabel")
        fb.addWidget(self.find_count_label)

        self.btn_find_prev = QToolButton()
        self.btn_find_prev.setObjectName("PdfActionBtn")
        self.btn_find_prev.setText("이전")
        self.btn_find_prev.clicked.connect(self.prev_match)

        self.btn_find_next = QToolButton()
        self.btn_find_next.setObjectName("PdfActionBtn")
        self.btn_find_next.setText("다음")
        self.btn_find_next.clicked.connect(self.next_match)

        self.btn_find_close = QToolButton()
        self.btn_find_close.setObjectName("PdfActionBtn")
        self.btn_find_close.setText("닫기")
        self.btn_find_close.clicked.connect(self.close_pdf_find_bar)

        fb.addWidget(self.btn_find_prev)
        fb.addWidget(self.btn_find_next)
        fb.addWidget(self.btn_find_close)
        self.find_bar.hide()
        root.addWidget(self.find_bar)

        # Scrollable Page Stack
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("PdfScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

        self.pages_container = QWidget()
        self.pages_layout = QVBoxLayout(self.pages_container)
        self.pages_layout.setContentsMargins(20, 16, 20, 24)
        self.pages_layout.setSpacing(16)
        self.pages_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll_area.setWidget(self.pages_container)
        root.addWidget(self.scroll_area, 1)

    @staticmethod
    def _make_vsep() -> QFrame:
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFixedWidth(1)
        sep.setFixedHeight(18)
        return sep

    def apply_theme_and_typography(
        self,
        palette: ThemePalette,
        typo: TypographyConfig,
        width_mode: str = "comfortable",
        auto_markdown: bool = True,
        rerender: bool = True,
    ) -> None:
        self._palette = palette
        self._typo = typo
        new_scale = max(0.5, min(2.5, typo.scale))
        scale_changed = abs(new_scale - self._scale) > 0.005
        self._scale = new_scale

        p = palette
        self.btn_prev_page.setIcon(make_icon("arrow_up", p.text, size=14))
        self.btn_next_page.setIcon(make_icon("arrow_down", p.text, size=14))
        for _k, (btn, icon_name) in self._tool_buttons.items():
            btn.setIcon(make_icon(icon_name, p.text, active_color=p.accent, size=14))
        self.btn_undo.setIcon(make_icon("undo", p.text, size=15))
        self.btn_redo.setIcon(make_icon("redo", p.text, size=15))
        self.btn_pages_menu.setIcon(make_icon("pages", p.text, size=14))

        if (scale_changed or rerender) and self._doc is not None:
            for pw in self._page_widgets:
                page = self._get_page(pw.page_index)
                if page is not None:
                    pw.update_geometry_spec(page.rect.width, page.rect.height, self._scale)

    def set_active_tool(self, tool: str) -> None:
        if tool not in self._tool_buttons:
            return
        self._current_tool = tool
        btn = self._tool_buttons[tool][0]
        if not btn.isChecked():
            btn.setChecked(True)
        for pw in self._page_widgets:
            pw._update_cursor_for_tool(tool)
        labels = {
            "select": "텍스트 선택 모드 (주석 더블클릭으로 편집)",
            "highlight": "형광펜 모드 (드래그하여 강조)",
            "underline": "밑줄 모드 (드래그하여 밑줄)",
            "strikeout": "취소선 모드 (드래그하여 취소선)",
            "note": "메모 모드 (원하는 위치를 클릭하여 메모 추가)",
            "freetext": "텍스트 상자 모드 (클릭 또는 드래그하여 글자 입력)",
            "delete": "주석 지우개 모드 (삭제할 주석을 클릭)",
        }
        self.status_message.emit(f"PDF 도구: {labels.get(tool, tool)}")

    def active_tool(self) -> str:
        return self._current_tool

    # ------------------------------------------------------------------
    # Loading, Reloading & Saving
    # ------------------------------------------------------------------

    def load_pdf(self, file_path: str | Path) -> None:
        p = Path(file_path).resolve()
        raw = p.read_bytes()
        doc = pymupdf.open(stream=raw, filetype="pdf")
        if doc.needs_pass and not doc.authenticate(""):
            doc.close()
            raise RuntimeError("암호로 보호된 PDF 파일은 직접 열 수 없습니다.")
        if len(doc) == 0:
            doc.close()
            raise RuntimeError("페이지가 없는 빈 PDF 파일입니다.")

        if self._doc is not None:
            self._doc.close()
        self._doc = doc
        self.file_path = p
        self.suggested_save_path = p
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._search_matches.clear()
        self._search_index = -1
        self._current_page = 0
        self.set_dirty(False)
        self.refresh_disk_signature()
        self._rebuild_page_widgets()
        self._sync_nav_and_undo_controls()

    def reload_from_disk(self) -> bool:
        if self.file_path is None or not self.file_path.exists():
            return False
        prev_page = self._current_page
        self.load_pdf(self.file_path)
        self.jump_to_page(min(prev_page, max(0, self.page_count() - 1)))
        self.status_message.emit(f"PDF 다시 불러옴: {self.file_path.name}")
        return True

    def save_pdf(self, target_path: Optional[Path] = None) -> bool:
        if self._doc is None:
            return False
        if target_path is None:
            if self.file_path is None:
                return self.save_pdf_as()
            target_path = self.file_path
        resolved = Path(target_path).resolve()
        try:
            save_pdf_atomic(self._doc, resolved)
        except Exception as exc:
            QMessageBox.critical(self, "PDF 저장 오류", f"PDF 저장에 실패했습니다:\n{exc}")
            return False
        self.file_path = resolved
        self.suggested_save_path = resolved
        self.refresh_disk_signature()
        self.set_dirty(False)
        self.file_saved.emit(str(resolved))
        self.status_message.emit(f"PDF 저장 완료: {resolved}")
        return True

    def save_pdf_as(self) -> bool:
        if self._doc is None:
            return False
        default_path = str(self.file_path or self.suggested_save_path or (Path.home() / self.display_title()))
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "PDF 다른 이름으로 저장",
            default_path,
            "PDF 문서 (*.pdf);;모든 파일 (*.*)",
        )
        if not path_str:
            return False
        target = Path(path_str)
        if not target.suffix:
            target = target.with_suffix(".pdf")
        return self.save_pdf(target)

    def export_current_bytes(self) -> bytes:
        if self._doc is None:
            return b""
        return bytes(self._doc.tobytes(deflate=True))

    def print_pdf(self, parent=None) -> bool:
        if self._doc is None or len(self._doc) == 0:
            return False
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(self.display_title())
        dlg = QPrintDialog(printer, parent or self)
        if dlg.exec() != QPrintDialog.DialogCode.Accepted:
            return False
        painter = QPainter()
        if not painter.begin(printer):
            return False
        try:
            for idx, page in enumerate(self._doc):
                if idx > 0:
                    printer.newPage()
                pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                qimg = QImage(
                    pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888
                ).copy()
                vp = painter.viewport()
                scaled = qimg.scaled(
                    vp.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = (vp.width() - scaled.width()) // 2
                y = (vp.height() - scaled.height()) // 2
                painter.drawImage(x, y, scaled)
        finally:
            painter.end()
        return True

    # ------------------------------------------------------------------
    # Undo / Redo Snapshot Engine
    # ------------------------------------------------------------------

    def _push_undo_snapshot(self) -> None:
        if self._doc is None:
            return
        self._undo_stack.append(bytes(self._doc.tobytes(deflate=True)))
        if len(self._undo_stack) > self._MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore_bytes(self, snapshot: bytes) -> None:
        prev_len = self.page_count()
        new_doc = pymupdf.open(stream=snapshot, filetype="pdf")
        if self._doc is not None:
            self._doc.close()
        self._doc = new_doc
        new_len = len(new_doc)
        if new_len != prev_len:
            self._rebuild_page_widgets()
        else:
            for pw in self._page_widgets:
                page = self._get_page(pw.page_index)
                if page is not None:
                    pw.update_geometry_spec(page.rect.width, page.rect.height, self._scale)
                    pw.invalidate_pixmap()
                    pw.update()
        self.set_dirty(True)
        self._sync_nav_and_undo_controls()
        self.content_changed.emit()

    def undo(self) -> None:
        if not self._undo_stack or self._doc is None:
            return
        self._redo_stack.append(bytes(self._doc.tobytes(deflate=True)))
        snap = self._undo_stack.pop()
        self._restore_bytes(snap)
        self.status_message.emit("PDF 변경사항을 실행 취소했습니다.")

    def redo(self) -> None:
        if not self._redo_stack or self._doc is None:
            return
        self._undo_stack.append(bytes(self._doc.tobytes(deflate=True)))
        if len(self._undo_stack) > self._MAX_UNDO:
            self._undo_stack.pop(0)
        snap = self._redo_stack.pop()
        self._restore_bytes(snap)
        self.status_message.emit("PDF 변경사항을 다시 실행했습니다.")

    # ------------------------------------------------------------------
    # Page & Widget Synchronization
    # ------------------------------------------------------------------

    def _get_page(self, page_index: int) -> Optional[pymupdf.Page]:
        if self._doc is None or not (0 <= page_index < len(self._doc)):
            return None
        return self._doc[page_index]

    def page_count(self) -> int:
        return len(self._doc) if self._doc is not None else 0

    def current_page_index(self) -> int:
        return self._current_page

    def total_annotation_count(self) -> int:
        if self._doc is None:
            return 0
        total = 0
        for page in self._doc:
            for _ in page.annots():
                total += 1
        return total

    def status_summary_text(self) -> str:
        n_pages = self.page_count()
        cur = min(n_pages, self._current_page + 1) if n_pages else 0
        annots = self.total_annotation_count()
        return f"페이지: {cur} / {n_pages}  |  주석: {annots}개"

    def get_toc_and_stats(self) -> tuple[list[TocEntry], int, DocumentStats]:
        n_pages = self.page_count()
        entries: list[TocEntry] = []
        if self._doc is not None:
            try:
                raw_toc = self._doc.get_toc(simple=True) or []
            except Exception:
                raw_toc = []
            for item in raw_toc:
                if len(item) >= 3:
                    lvl = max(1, min(4, int(item[0])))
                    title = str(item[1]).strip() or "(제목 없음)"
                    pno = max(0, min(max(0, n_pages - 1), int(item[2]) - 1))
                    entries.append(TocEntry(level=lvl, title=title, block_number=pno))
            if not entries:
                for pno in range(n_pages):
                    entries.append(TocEntry(level=1, title=f"페이지 {pno + 1}", block_number=pno))

        stats = DocumentStats(
            chars_with_spaces=n_pages,
            chars_without_spaces=self.total_annotation_count(),
            words=n_pages,
            lines=n_pages,
            reading_minutes_label=f"{n_pages}p",
        )
        return entries, self._current_page, stats

    def _rebuild_page_widgets(self) -> None:
        while self.pages_layout.count():
            item = self.pages_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._page_widgets.clear()

        if self._doc is None:
            return
        for idx, page in enumerate(self._doc):
            pw = _PdfPageWidget(
                page_index=idx,
                page_w_pt=page.rect.width,
                page_h_pt=page.rect.height,
                scale=self._scale,
                tool_getter=lambda: self._current_tool,
                page_getter=self._get_page,
            )
            pw.markup_requested.connect(self._on_markup_requested)
            pw.note_requested.connect(self._on_note_requested)
            pw.freetext_requested.connect(self._on_freetext_requested)
            pw.delete_annot_requested.connect(self.delete_annot_at)
            pw.annot_edit_requested.connect(self._on_annot_edit_requested)
            pw.page_rotate_requested.connect(self.rotate_page)
            pw.page_delete_requested.connect(self.delete_page)
            pw.zoom_delta_requested.connect(self.zoom_step_requested)
            self._page_widgets.append(pw)
            self.pages_layout.addWidget(pw)

        self._current_page = min(self._current_page, max(0, len(self._page_widgets) - 1))
        self._sync_nav_and_undo_controls()

    def _sync_nav_and_undo_controls(self) -> None:
        total = self.page_count()
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(max(1, total))
        self.page_spin.setValue(min(max(1, total), self._current_page + 1))
        self.page_spin.blockSignals(False)
        self.page_total_label.setText(f"/ {total}")
        self.btn_prev_page.setEnabled(self._current_page > 0)
        self.btn_next_page.setEnabled(self._current_page < total - 1)
        self.btn_undo.setEnabled(bool(self._undo_stack))
        self.btn_redo.setEnabled(bool(self._redo_stack))

    def _refresh_single_page(self, page_index: int) -> None:
        if 0 <= page_index < len(self._page_widgets):
            pw = self._page_widgets[page_index]
            page = self._get_page(page_index)
            if page is not None:
                pw.update_geometry_spec(page.rect.width, page.rect.height, self._scale)
            pw.invalidate_pixmap()
            pw.update()
        self._sync_nav_and_undo_controls()
        self.content_changed.emit()

    def jump_to_page(self, page_index: int) -> None:
        total = self.page_count()
        if total <= 0:
            return
        target = max(0, min(total - 1, int(page_index)))
        self._current_page = target
        self._sync_nav_and_undo_controls()
        if 0 <= target < len(self._page_widgets):
            pw = self._page_widgets[target]
            sb = self.scroll_area.verticalScrollBar()
            sb.blockSignals(True)
            sb.setValue(max(0, pw.y() - 12))
            sb.blockSignals(False)
        self.content_changed.emit()

    def _on_scroll_changed(self, value: int) -> None:
        if not self._page_widgets:
            return
        mid_y = value + max(40, self.scroll_area.viewport().height() // 3)
        chosen = 0
        for idx, pw in enumerate(self._page_widgets):
            if pw.y() <= mid_y:
                chosen = idx
            else:
                break
        if chosen != self._current_page:
            self._current_page = chosen
            self._sync_nav_and_undo_controls()

    # ------------------------------------------------------------------
    # Annotations (Highlight, Underline, Strikeout, Sticky Note, FreeText, Delete)
    # ------------------------------------------------------------------

    def _apply_markup(
        self,
        page_index: int,
        kind: str,
        rects: list[tuple[float, float, float, float] | pymupdf.Rect],
    ) -> int:
        page = self._get_page(page_index)
        if page is None or not rects:
            return 0
        pdf_rects = [
            r if isinstance(r, pymupdf.Rect) else pymupdf.Rect(*r)
            for r in rects
        ]
        self._push_undo_snapshot()
        page = self._get_page(page_index)
        assert page is not None

        if kind == "highlight":
            annot = page.add_highlight_annot(pdf_rects)
            annot.set_colors(stroke=(1.0, 0.92, 0.25))
            annot.set_opacity(0.45)
        elif kind == "underline":
            annot = page.add_underline_annot(pdf_rects)
            annot.set_colors(stroke=(0.15, 0.39, 0.92))
        else:
            annot = page.add_strikeout_annot(pdf_rects)
            annot.set_colors(stroke=(0.86, 0.15, 0.15))
        annot.update()

        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return int(annot.xref)

    def add_highlight_on_page(self, page_index: int, rects: list) -> int:
        return self._apply_markup(page_index, "highlight", rects)

    def add_underline_on_page(self, page_index: int, rects: list) -> int:
        return self._apply_markup(page_index, "underline", rects)

    def add_strikeout_on_page(self, page_index: int, rects: list) -> int:
        return self._apply_markup(page_index, "strikeout", rects)

    def _on_markup_requested(self, page_index: int, kind: str, rects: list) -> None:
        self._apply_markup(page_index, kind, rects)
        if 0 <= page_index < len(self._page_widgets):
            self._page_widgets[page_index].clear_selection()
        self.status_message.emit("PDF 주석을 추가했습니다. (저장 시 원본 PDF에 반영)")

    def add_note_on_page(
        self, page_index: int, x_pt: float, y_pt: float, text: str
    ) -> int:
        page = self._get_page(page_index)
        clean = (text or "").strip()
        if page is None or not clean:
            return 0
        self._push_undo_snapshot()
        page = self._get_page(page_index)
        assert page is not None
        annot = page.add_text_annot(pymupdf.Point(x_pt, y_pt), clean, icon="Note")
        annot.set_colors(stroke=(0.98, 0.75, 0.14))
        annot.set_info(content=clean)
        annot.update()
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return int(annot.xref)

    def _on_note_requested(self, page_index: int, x_pt: float, y_pt: float) -> None:
        text, ok = QInputDialog.getMultiLineText(
            self, "PDF 메모 추가", "메모(스티키 노트) 내용을 입력하세요:"
        )
        if not ok or not text.strip():
            return
        self.add_note_on_page(page_index, x_pt, y_pt, text)
        self.status_message.emit("PDF 메모를 추가했습니다.")

    def add_freetext_on_page(
        self,
        page_index: int,
        rect: tuple[float, float, float, float] | pymupdf.Rect,
        text: str,
        fontsize: int = 12,
        text_color_hex: str = "#1D4ED8",
        fill_bg: bool = True,
    ) -> int:
        page = self._get_page(page_index)
        clean = (text or "").strip()
        if page is None or not clean:
            return 0
        pdf_rect = rect if isinstance(rect, pymupdf.Rect) else pymupdf.Rect(*rect)
        self._push_undo_snapshot()
        page = self._get_page(page_index)
        assert page is not None

        rgb = _hex_to_rgb01(text_color_hex)
        fill_col = (1.0, 0.99, 0.88) if fill_bg else None
        border_col = (0.82, 0.72, 0.30) if fill_bg else None
        escaped_html = html.escape(clean).replace("\n", "<br>")
        style = (
            f"font-family: sans-serif; font-size: {fontsize}pt; "
            f"color: {text_color_hex}; text-align: left;"
        )
        try:
            annot = page.add_freetext_annot(
                pdf_rect,
                escaped_html,
                fontsize=float(fontsize),
                text_color=rgb,
                fill_color=fill_col,
                border_color=border_col,
                border_width=1.0 if fill_bg else 0.0,
                richtext=True,
                style=style,
            )
        except Exception:
            annot = page.add_freetext_annot(
                pdf_rect,
                clean,
                fontsize=float(fontsize),
                fontname="korea",
                text_color=rgb,
                fill_color=fill_col,
            )
        annot.set_info(content=clean)
        annot.update()
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return int(annot.xref)

    def _on_freetext_requested(
        self, page_index: int, x0: float, y0: float, x1: float, y1: float
    ) -> None:
        dlg = _PdfFreeTextDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        text, fsize, color_hex, fill_bg = dlg.values()
        if not text:
            return
        self.add_freetext_on_page(
            page_index, (x0, y0, x1, y1), text, fontsize=fsize, text_color_hex=color_hex, fill_bg=fill_bg
        )
        self.status_message.emit("PDF 텍스트 상자를 추가했습니다.")

    def _on_annot_edit_requested(self, page_index: int, xref: int) -> None:
        page = self._get_page(page_index)
        if page is None:
            return
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None:
            return
        tname = target.type[1] if isinstance(target.type, (tuple, list)) and len(target.type) > 1 else ""
        cur_txt = str((target.info or {}).get("content") or "")
        if tname == "Text":
            new_txt, ok = QInputDialog.getMultiLineText(
                self, "PDF 메모 수정", "메모 내용:", text=cur_txt
            )
            if not ok or not new_txt.strip() or new_txt.strip() == cur_txt.strip():
                return
            self._push_undo_snapshot()
            p2 = self._get_page(page_index)
            t2 = next((a for a in p2.annots() if int(a.xref) == int(xref)), None) if p2 else None
            if t2 is not None:
                t2.set_info(content=new_txt.strip())
                t2.update()
                self.set_dirty(True)
                self._refresh_single_page(page_index)
                self.status_message.emit("PDF 메모를 수정했습니다.")
        elif tname == "FreeText":
            rect = pymupdf.Rect(target.rect)
            dlg = _PdfFreeTextDialog(initial_text=cur_txt, title="PDF 텍스트 상자 수정", parent=self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            new_txt, fsize, color_hex, fill_bg = dlg.values()
            if not new_txt:
                return
            self._push_undo_snapshot()
            p2 = self._get_page(page_index)
            t2 = next((a for a in p2.annots() if int(a.xref) == int(xref)), None) if p2 else None
            if p2 is not None and t2 is not None:
                p2.delete_annot(t2)
                # Direct insert without extra undo entry (already pushed above)
                rgb = _hex_to_rgb01(color_hex)
                fill_col = (1.0, 0.99, 0.88) if fill_bg else None
                border_col = (0.82, 0.72, 0.30) if fill_bg else None
                escaped_html = html.escape(new_txt).replace("\n", "<br>")
                style = (
                    f"font-family: sans-serif; font-size: {fsize}pt; "
                    f"color: {color_hex}; text-align: left;"
                )
                try:
                    na = p2.add_freetext_annot(
                        rect,
                        escaped_html,
                        fontsize=float(fsize),
                        text_color=rgb,
                        fill_color=fill_col,
                        border_color=border_col,
                        border_width=1.0 if fill_bg else 0.0,
                        richtext=True,
                        style=style,
                    )
                except Exception:
                    na = p2.add_freetext_annot(
                        rect,
                        new_txt,
                        fontsize=float(fsize),
                        fontname="korea",
                        text_color=rgb,
                        fill_color=fill_col,
                    )
                na.set_info(content=new_txt)
                na.update()
                self.set_dirty(True)
                self._refresh_single_page(page_index)
                self.status_message.emit("PDF 텍스트 상자를 수정했습니다.")

    def delete_annot_at(self, page_index: int, x_pt: float, y_pt: float) -> bool:
        page = self._get_page(page_index)
        if page is None:
            return False
        pt = pymupdf.Point(x_pt, y_pt)
        hit = None
        for annot in page.annots():
            r = annot.rect
            if pymupdf.Rect(r.x0 - 4, r.y0 - 4, r.x1 + 4, r.y1 + 4).contains(pt):
                hit = annot
        if hit is None:
            return False
        return self.delete_annot_by_xref(page_index, int(hit.xref))

    def delete_annot_by_xref(self, page_index: int, xref: int) -> bool:
        page = self._get_page(page_index)
        if page is None:
            return False
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None:
            return False
        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        t2 = next((a for a in p2.annots() if int(a.xref) == int(xref)), None) if p2 else None
        if p2 is not None and t2 is not None:
            p2.delete_annot(t2)
            self.set_dirty(True)
            self._refresh_single_page(page_index)
            self.status_message.emit("PDF 주석을 삭제했습니다.")
            return True
        return False

    # ------------------------------------------------------------------
    # Page Organization (Rotate, Move, Delete, Merge, Extract)
    # ------------------------------------------------------------------

    def rotate_page(self, page_index: int, delta_deg: int) -> bool:
        page = self._get_page(page_index)
        if page is None:
            return False
        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        assert p2 is not None
        new_rot = (int(p2.rotation) + int(delta_deg)) % 360
        p2.set_rotation(new_rot)
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        self.status_message.emit(f"{page_index + 1}페이지를 회전했습니다 ({new_rot}°).")
        return True

    def rotate_current_page(self, delta_deg: int) -> bool:
        return self.rotate_page(self._current_page, delta_deg)

    def delete_page(self, page_index: int) -> bool:
        if self._doc is None or not (0 <= page_index < len(self._doc)):
            return False
        if len(self._doc) <= 1:
            self.status_message.emit("마지막 1페이지는 삭제할 수 없습니다.")
            return False
        self._push_undo_snapshot()
        self._doc.delete_page(page_index)
        self._current_page = min(page_index, len(self._doc) - 1)
        self.set_dirty(True)
        self._rebuild_page_widgets()
        self.content_changed.emit()
        self.status_message.emit(f"{page_index + 1}페이지를 삭제했습니다.")
        return True

    def delete_current_page(self) -> bool:
        return self.delete_page(self._current_page)

    def move_page(self, page_index: int, delta: int) -> bool:
        if self._doc is None:
            return False
        n = len(self._doc)
        new_idx = page_index + delta
        if not (0 <= page_index < n) or not (0 <= new_idx < n) or new_idx == page_index:
            return False
        self._push_undo_snapshot()
        order = list(range(n))
        order[page_index], order[new_idx] = order[new_idx], order[page_index]
        self._doc.select(order)
        self._current_page = new_idx
        self.set_dirty(True)
        self._rebuild_page_widgets()
        self.jump_to_page(new_idx)
        self.status_message.emit(f"{page_index + 1}페이지를 {new_idx + 1}페이지 위치로 이동했습니다.")
        return True

    def move_current_page(self, delta: int) -> bool:
        return self.move_page(self._current_page, delta)

    def merge_pdf_file(self, other_path: str | Path) -> int:
        if self._doc is None:
            return 0
        src_path = Path(other_path).resolve()
        if not src_path.is_file():
            raise RuntimeError(f"병합할 PDF 파일을 찾을 수 없습니다: {src_path}")
        other = pymupdf.open(str(src_path))
        try:
            if other.needs_pass and not other.authenticate(""):
                raise RuntimeError("암호로 보호된 PDF 파일은 병합할 수 없습니다.")
            added = len(other)
            if added == 0:
                raise RuntimeError("병합할 PDF에 페이지가 없습니다.")
            self._push_undo_snapshot()
            self._doc.insert_pdf(other)
        finally:
            other.close()
        self.set_dirty(True)
        self._rebuild_page_widgets()
        self.content_changed.emit()
        self.status_message.emit(f"'{src_path.name}' ({added}페이지)를 현재 PDF 뒤에 병합했습니다.")
        return added

    def prompt_merge_pdf(self) -> None:
        if self._doc is None:
            return
        start_dir = self.effective_base_dir() or str(Path.home())
        path_str, _ = QFileDialog.getOpenFileName(
            self, "병합할 PDF 파일 선택", start_dir, "PDF 문서 (*.pdf)"
        )
        if not path_str:
            return
        try:
            self.merge_pdf_file(path_str)
        except Exception as exc:
            QMessageBox.warning(self, "PDF 병합 오류", str(exc))

    def extract_pages_to_pdf(self, range_spec: str, out_path: str | Path) -> int:
        if self._doc is None:
            return 0
        indices = parse_page_range(range_spec, len(self._doc))
        out_doc = pymupdf.open()
        try:
            for idx in indices:
                out_doc.insert_pdf(self._doc, from_page=idx, to_page=idx)
            save_pdf_atomic(out_doc, Path(out_path))
        finally:
            out_doc.close()
        self.status_message.emit(f"{len(indices)}페이지를 추출하여 저장했습니다: {out_path}")
        return len(indices)

    def prompt_extract_pages(self) -> None:
        if self._doc is None:
            return
        total = len(self._doc)
        default_spec = f"{self._current_page + 1}"
        spec, ok = QInputDialog.getText(
            self,
            "페이지 추출",
            f"추출할 페이지 번호 또는 범위를 입력하세요 (총 {total}페이지, 예: 1-3, 5):",
            text=default_spec,
        )
        if not ok or not spec.strip():
            return
        try:
            parse_page_range(spec, total)
        except ValueError as exc:
            QMessageBox.warning(self, "페이지 범위 오류", str(exc))
            return

        base_dir = Path(self.effective_base_dir() or Path.home())
        stem = self.file_path.stem if self.file_path else "extracted"
        target_str, _ = QFileDialog.getSaveFileName(
            self,
            "추출한 PDF 저장",
            str(base_dir / f"{stem}_pages.pdf"),
            "PDF 문서 (*.pdf)",
        )
        if not target_str:
            return
        target = Path(target_str)
        if not target.suffix:
            target = target.with_suffix(".pdf")
        try:
            self.extract_pages_to_pdf(spec, target)
        except Exception as exc:
            QMessageBox.critical(self, "PDF 추출 오류", f"페이지 추출 저장에 실패했습니다:\n{exc}")

    # ------------------------------------------------------------------
    # Search (Ctrl+F)
    # ------------------------------------------------------------------

    def open_pdf_find_bar(self, prefill: str = "") -> None:
        self.find_bar.show()
        if prefill:
            self.find_input.setText(prefill)
        self.find_input.setFocus()
        self.find_input.selectAll()

    def close_pdf_find_bar(self) -> None:
        self.find_bar.hide()
        self._clear_search_highlights()

    def _clear_search_highlights(self) -> None:
        self._search_matches.clear()
        self._search_index = -1
        self.find_count_label.setText("")
        for pw in self._page_widgets:
            if pw.search_rects or pw.active_search_rect is not None:
                pw.search_rects = []
                pw.active_search_rect = None
                pw.update()

    def _on_find_text_changed(self, text: str) -> None:
        self.search_text(text)

    def search_text(self, query: str) -> int:
        q = (query or "").strip()
        self._clear_search_highlights()
        if not q or self._doc is None:
            return 0

        for idx, page in enumerate(self._doc):
            hits = page.search_for(q)
            rects = [(float(r.x0), float(r.y0), float(r.x1), float(r.y1)) for r in hits]
            if idx < len(self._page_widgets):
                self._page_widgets[idx].search_rects = rects
                self._page_widgets[idx].update()
            for rect_tuple in rects:
                self._search_matches.append((idx, rect_tuple))

        if self._search_matches:
            self._search_index = 0
            self._focus_active_search_match()
        else:
            self.find_count_label.setText("0개")
        return len(self._search_matches)

    def _focus_active_search_match(self) -> None:
        total = len(self._search_matches)
        if total == 0 or not (0 <= self._search_index < total):
            return
        pno, active_rect = self._search_matches[self._search_index]
        for pw in self._page_widgets:
            pw.active_search_rect = active_rect if pw.page_index == pno else None
            pw.update()
        self.find_count_label.setText(f"{self._search_index + 1} / {total}")
        self.jump_to_page(pno)
        if 0 <= pno < len(self._page_widgets):
            pw = self._page_widgets[pno]
            sb = self.scroll_area.verticalScrollBar()
            target_y = pw.y() + int(active_rect[1] * self._scale) - 80
            sb.setValue(max(0, target_y))

    def next_match(self) -> None:
        if not self._search_matches:
            return
        self._search_index = (self._search_index + 1) % len(self._search_matches)
        self._focus_active_search_match()

    def prev_match(self) -> None:
        if not self._search_matches:
            return
        self._search_index = (self._search_index - 1) % len(self._search_matches)
        self._focus_active_search_match()

    # ------------------------------------------------------------------
    # Drag-and-Drop Forwarding
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    self.file_dropped.emit(url.toLocalFile())
            event.acceptProposedAction()
            return
        super().dropEvent(event)
