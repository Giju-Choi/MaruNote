"""Direct PDF viewer, annotation editor, page organizer, and atomic PDF saver via PyMuPDF."""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import pymupdf
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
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
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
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
    QPushButton,
    QScrollArea,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from md_editor.icons import make_icon
from md_editor.md_codec import DocumentStats, TocEntry, TypographyConfig
from md_editor.office_viewer import OFFICE_PPT_EXTENSIONS, open_in_default_app
from md_editor.pdf_fonts import (
    FontMatchResult,
    PdfTextStyle,
    annot_visual_rect,
    attach_visual_doc_as_annot_ap,
    build_freetext_ap_doc,
    build_image_stamp_ap_doc,
    extract_span_style_near_point,
    extract_text_target_at,
    hex_to_rgb01,
    list_available_font_families,
    resolve_font_for_style,
    sample_page_bg_color,
    visual_to_unrot_rect,
)
from md_editor.themes import LIGHT_PALETTE, ThemePalette

_PAGE_TOKEN_RE = re.compile(r"^(\d+)(?:\s*-\s*(\d+))?$")
_MOVABLE_ANNOT_TYPES = frozenset({"FreeText", "Stamp", "Text"})
_RESIZABLE_ANNOT_TYPES = frozenset({"FreeText", "Stamp"})


@dataclass(frozen=True)
class _AnnotHit:
    xref: int
    type_name: str
    rect_vis: tuple[float, float, float, float]
    label: str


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


_hex_to_rgb01 = hex_to_rgb01


def _annot_type_name(annot: pymupdf.Annot) -> str:
    if isinstance(annot.type, (tuple, list)) and len(annot.type) > 1:
        return str(annot.type[1])
    return ""


class _PdfFreeTextDialog(QDialog):
    """Dialog for inserting/editing a PDF FreeText box with document font matching & styling."""

    COLOR_CHOICES: tuple[tuple[str, str], ...] = (
        ("검정", "#111827"),
        ("파랑", "#1D4ED8"),
        ("빨강", "#DC2626"),
        ("초록", "#15803D"),
        ("회색", "#4B5563"),
        ("흰색", "#FFFFFF"),
    )
    BG_MODES: tuple[tuple[str, str], ...] = (
        ("투명 (배경 없음)", "transparent"),
        ("흰색 덮기", "white"),
        ("연노랑 메모 상자", "note"),
        ("사용자 색상", "custom"),
    )

    def __init__(
        self,
        initial_text: str = "",
        initial_style: Optional[PdfTextStyle] = None,
        font_match: Optional[FontMatchResult] = None,
        show_redact_option: bool = False,
        title: str = "PDF 텍스트 상자",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self._show_redact_option = bool(show_redact_option)
        self._base_style = (initial_style or PdfTextStyle(fontsize=12.0, text_color_hex="#1D4ED8", bg_mode="note", border=True)).normalized()
        self._custom_text_color = self._base_style.text_color_hex
        self._custom_bg_color = self._base_style.bg_color_hex

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Detected font status banner
        info_parts: list[str] = []
        if self._base_style.source_note:
            info_parts.append(self._base_style.source_note)
        elif self._base_style.font_family:
            info_parts.append(f"폰트: {self._base_style.font_family} {self._base_style.fontsize:g}pt")
        if font_match is not None and font_match.note:
            info_parts.append(font_match.note)
        self.font_info_label = QLabel(" · ".join(info_parts) if info_parts else "문서 폰트 자동 감지 대기 (직접 선택 가능)")
        self.font_info_label.setWordWrap(True)
        self.font_info_label.setStyleSheet(
            "QLabel { background: #EFF6FF; color: #1E3A8A; border: 1px solid #BFDBFE; "
            "border-radius: 6px; padding: 6px 8px; font-size: 11px; }"
        )
        root.addWidget(self.font_info_label)

        root.addWidget(QLabel("PDF 페이지에 넣을 내용을 입력하세요:"))
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("여기에 텍스트를 입력하세요 (한글/영문 지원)")
        self.text_edit.setPlainText(initial_text)
        self.text_edit.setMinimumHeight(88)
        root.addWidget(self.text_edit)

        form = QFormLayout()
        form.setSpacing(8)

        # Font selector
        self.font_combo = QComboBox()
        self.font_combo.setEditable(False)
        detected_name = self._base_style.font_family or self._base_style.raw_pdf_font
        auto_label = f"문서 폰트 자동 ({detected_name})" if detected_name else "시스템 기본 폰트 (고딕)"
        self.font_combo.addItem(auto_label, "")
        available_fams = list_available_font_families()
        for fam in available_fams:
            self.font_combo.addItem(fam, fam)
        # If editing an existing box with a specific chosen family, select it cleanly
        if self._base_style.font_family and not self._base_style.raw_pdf_font:
            idx = self.font_combo.findData(self._base_style.font_family)
            if idx >= 0:
                self.font_combo.setCurrentIndex(idx)
        form.addRow("글꼴:", self.font_combo)

        # Size + B/I + Align row
        typo_row = QHBoxLayout()
        typo_row.setSpacing(6)
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(6.0, 72.0)
        self.size_spin.setSingleStep(0.5)
        self.size_spin.setDecimals(1)
        self.size_spin.setValue(self._base_style.fontsize)
        self.size_spin.setSuffix(" pt")
        typo_row.addWidget(self.size_spin)

        self.btn_bold = QToolButton()
        self.btn_bold.setText("B")
        self.btn_bold.setToolTip("굵게")
        self.btn_bold.setCheckable(True)
        self.btn_bold.setChecked(self._base_style.bold)
        self.btn_bold.setFixedWidth(28)
        bf = QFont()
        bf.setBold(True)
        self.btn_bold.setFont(bf)
        typo_row.addWidget(self.btn_bold)

        self.btn_italic = QToolButton()
        self.btn_italic.setText("I")
        self.btn_italic.setToolTip("기울임")
        self.btn_italic.setCheckable(True)
        self.btn_italic.setChecked(self._base_style.italic)
        self.btn_italic.setFixedWidth(28)
        itf = QFont()
        itf.setItalic(True)
        self.btn_italic.setFont(itf)
        typo_row.addWidget(self.btn_italic)

        self.align_combo = QComboBox()
        self.align_combo.addItem("왼쪽", "left")
        self.align_combo.addItem("가운데", "center")
        self.align_combo.addItem("오른쪽", "right")
        aidx = self.align_combo.findData(self._base_style.align)
        self.align_combo.setCurrentIndex(max(0, aidx))
        typo_row.addWidget(self.align_combo)
        typo_row.addStretch(1)
        form.addRow("크기/서식:", typo_row)

        # Text color row
        color_row = QHBoxLayout()
        color_row.setSpacing(6)
        self.color_combo = QComboBox()
        matched_color_idx = -1
        for i, (label, hex_val) in enumerate(self.COLOR_CHOICES):
            self.color_combo.addItem(f"{label} ({hex_val})", hex_val)
            if hex_val.upper() == self._base_style.text_color_hex.upper():
                matched_color_idx = i
        if matched_color_idx < 0:
            self.color_combo.addItem(f"감지/사용자 ({self._base_style.text_color_hex})", self._base_style.text_color_hex)
            matched_color_idx = self.color_combo.count() - 1
        self.color_combo.setCurrentIndex(matched_color_idx)
        self.color_combo.currentIndexChanged.connect(self._on_color_combo_changed)
        color_row.addWidget(self.color_combo, 1)

        self.btn_color_pick = QPushButton("색상...")
        self.btn_color_pick.clicked.connect(self._pick_text_color)
        color_row.addWidget(self.btn_color_pick)
        form.addRow("글자 색상:", color_row)

        # Background style row
        bg_row = QHBoxLayout()
        bg_row.setSpacing(6)
        self.bg_combo = QComboBox()
        for label, mode in self.BG_MODES:
            self.bg_combo.addItem(label, mode)
        bidx = self.bg_combo.findData(self._base_style.bg_mode)
        self.bg_combo.setCurrentIndex(max(0, bidx))
        self.bg_combo.currentIndexChanged.connect(self._sync_bg_controls)
        bg_row.addWidget(self.bg_combo, 1)

        self.btn_bg_pick = QPushButton("배경색...")
        self.btn_bg_pick.clicked.connect(self._pick_bg_color)
        bg_row.addWidget(self.btn_bg_pick)
        form.addRow("배경 스타일:", bg_row)

        root.addLayout(form)

        opts_row = QHBoxLayout()
        self.chk_border = QCheckBox("테두리 표시")
        self.chk_border.setChecked(self._base_style.border)
        opts_row.addWidget(self.chk_border)
        opts_row.addStretch(1)
        root.addLayout(opts_row)

        self.chk_redact = QCheckBox("원본 PDF 글자 지우고 교체 (표 선·이미지 유지)")
        self.chk_redact.setChecked(show_redact_option)
        self.chk_redact.setVisible(show_redact_option)
        root.addWidget(self.chk_redact)

        self._sync_bg_controls()

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("적용")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

        self.text_edit.setFocus()

    def _on_color_combo_changed(self, _idx: int) -> None:
        val = self.color_combo.currentData()
        if isinstance(val, str) and QColor(val).isValid():
            self._custom_text_color = val.upper()

    def _pick_text_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._custom_text_color), self, "글자 색상 선택")
        if not chosen.isValid():
            return
        hx = chosen.name().upper()
        self._custom_text_color = hx
        idx = self.color_combo.findData(hx)
        if idx < 0:
            self.color_combo.addItem(f"사용자 ({hx})", hx)
            idx = self.color_combo.count() - 1
        self.color_combo.setCurrentIndex(idx)

    def _pick_bg_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._custom_bg_color), self, "배경 색상 선택")
        if not chosen.isValid():
            return
        self._custom_bg_color = chosen.name().upper()
        self.btn_bg_pick.setText(f"배경 ({self._custom_bg_color})")

    def _sync_bg_controls(self) -> None:
        is_custom = self.bg_combo.currentData() == "custom"
        self.btn_bg_pick.setEnabled(is_custom)
        if is_custom:
            self.btn_bg_pick.setText(f"배경 ({self._custom_bg_color})")
        else:
            self.btn_bg_pick.setText("배경색...")

    def values(self) -> tuple[str, PdfTextStyle, bool]:
        chosen_fam = str(self.font_combo.currentData() or "").strip()
        if chosen_fam:
            raw_font = ""
            family = chosen_fam
        else:
            raw_font = self._base_style.raw_pdf_font
            family = self._base_style.font_family
        bg_mode = str(self.bg_combo.currentData() or "transparent")
        border_col = "#D1B84D" if bg_mode == "note" else "#64748B"
        style = PdfTextStyle(
            raw_pdf_font=raw_font,
            font_family=family,
            fontsize=float(self.size_spin.value()),
            bold=bool(self.btn_bold.isChecked()),
            italic=bool(self.btn_italic.isChecked()),
            text_color_hex=self._custom_text_color,
            bg_mode=bg_mode,
            bg_color_hex=self._custom_bg_color if bg_mode == "custom" else ("#FFFFFF" if bg_mode == "white" else "#FFFCE0"),
            border=bool(self.chk_border.isChecked()),
            border_color_hex=border_col,
            align=str(self.align_combo.currentData() or "left"),
            source_note=self._base_style.source_note,
        ).normalized()
        return (
            self.text_edit.toPlainText().strip(),
            style,
            bool(self._show_redact_option and self.chk_redact.isChecked()),
        )


class _PdfPageWidget(QWidget):
    """Interactive canvas displaying one PDF page and emitting annotation/edit gestures."""

    markup_requested = Signal(int, str, object)  # page_index, tool, list[tuple[float,float,float,float]]
    note_requested = Signal(int, float, float)  # page_index, x_pt, y_pt
    freetext_requested = Signal(int, float, float, float, float)  # page_index, x0, y0, x1, y1
    delete_annot_requested = Signal(int, float, float)  # page_index, x_pt, y_pt
    annot_edit_requested = Signal(int, int)  # page_index, annot_xref
    annot_rect_changed = Signal(int, int, float, float, float, float)  # page_index, xref, x0, y0, x1, y1 (vis pt)
    annot_selected = Signal(int, int)  # page_index, xref (-1 when cleared)
    eyedropper_requested = Signal(int, float, float)  # page_index, x_pt, y_pt
    text_replace_requested = Signal(int, float, float, float, float)  # page_index, x0, y0, x1, y1 (vis pt)
    image_place_requested = Signal(int, float, float, float, float)  # page_index, x0, y0, x1, y1 (vis pt)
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
        read_only_getter: Callable[[], bool] = lambda: False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.page_index = page_index
        self.page_w_pt = max(10.0, float(page_w_pt))
        self.page_h_pt = max(10.0, float(page_h_pt))
        self._scale = max(0.25, float(scale))
        self._tool_getter = tool_getter
        self._page_getter = page_getter
        self._read_only_getter = read_only_getter

        self._pixmap: Optional[QPixmap] = None
        self._rendered_scale: float = 0.0
        self._rendered_dpr: float = 0.0

        self._dragging: bool = False
        self._interaction_mode: str = ""  # "" | "select_text" | "rubber" | "move_annot" | "resize_annot"
        self._drag_start_pt: Optional[tuple[float, float]] = None
        self._drag_end_pt: Optional[tuple[float, float]] = None
        self._resize_handle: str = ""
        self._interaction_orig_rect: Optional[tuple[float, float, float, float]] = None
        self._preview_rect_pt: Optional[tuple[float, float, float, float]] = None

        self._selected_annot_xref: int = -1
        self._selected_annot_rect_pt: Optional[tuple[float, float, float, float]] = None
        self._selected_annot_type: str = ""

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

    def set_selected_annot(
        self,
        xref: int,
        rect_pt: Optional[tuple[float, float, float, float]],
        annot_type: str = "",
    ) -> None:
        self._selected_annot_xref = int(xref)
        self._selected_annot_rect_pt = tuple(float(v) for v in rect_pt) if rect_pt is not None else None
        self._selected_annot_type = str(annot_type or "")
        self.update()

    def clear_annot_selection(self) -> None:
        if self._selected_annot_xref != -1 or self._selected_annot_rect_pt is not None:
            self._selected_annot_xref = -1
            self._selected_annot_rect_pt = None
            self._selected_annot_type = ""
            self._preview_rect_pt = None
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

    @staticmethod
    def _handle_centers(rect_pt: tuple[float, float, float, float]) -> dict[str, tuple[float, float]]:
        x0, y0, x1, y1 = rect_pt
        mx = (x0 + x1) / 2.0
        my = (y0 + y1) / 2.0
        return {
            "nw": (x0, y0),
            "n": (mx, y0),
            "ne": (x1, y0),
            "e": (x1, my),
            "se": (x1, y1),
            "s": (mx, y1),
            "sw": (x0, y1),
            "w": (x0, my),
        }

    def _hit_resize_handle(self, pt_x: float, pt_y: float) -> str:
        if (
            self._selected_annot_xref < 0
            or self._selected_annot_rect_pt is None
            or self._selected_annot_type not in _RESIZABLE_ANNOT_TYPES
        ):
            return ""
        x0, y0, x1, y1 = self._selected_annot_rect_pt
        w = max(1.0, x1 - x0)
        h = max(1.0, y1 - y0)
        tol = min(max(4.0, 6.0 / self._scale), max(3.5, min(w, h) * 0.24))
        best_name = ""
        best_dist = tol + 1.0
        for name, (hx, hy) in self._handle_centers(self._selected_annot_rect_pt).items():
            dx = abs(pt_x - hx)
            dy = abs(pt_y - hy)
            if dx <= tol and dy <= tol:
                dist = (dx * dx + dy * dy) ** 0.5
                if dist < best_dist:
                    best_dist = dist
                    best_name = name
        return best_name

    def _find_annot_info_at(self, pt_x: float, pt_y: float) -> Optional[_AnnotHit]:
        page = self._page_getter(self.page_index)
        if page is None:
            return None
        pt = pymupdf.Point(pt_x, pt_y)
        matched_movable: Optional[_AnnotHit] = None
        matched_other: Optional[_AnnotHit] = None
        for annot in page.annots():
            r = annot_visual_rect(page, annot)
            inflated = pymupdf.Rect(r.x0 - 4.0, r.y0 - 4.0, r.x1 + 4.0, r.y1 + 4.0)
            if inflated.contains(pt):
                tname = _annot_type_name(annot)
                hit = _AnnotHit(
                    xref=int(annot.xref),
                    type_name=tname,
                    rect_vis=(float(r.x0), float(r.y0), float(r.x1), float(r.y1)),
                    label=self._annot_label(annot),
                )
                if tname in _MOVABLE_ANNOT_TYPES:
                    matched_movable = hit
                else:
                    matched_other = hit
        return matched_movable if matched_movable is not None else matched_other

    @staticmethod
    def _annot_label(annot: pymupdf.Annot) -> str:
        tname = _annot_type_name(annot)
        names = {
            "Highlight": "형광펜",
            "Underline": "밑줄",
            "StrikeOut": "취소선",
            "Text": "메모",
            "FreeText": "텍스트 상자",
            "Stamp": "이미지/서명",
        }
        kind = names.get(tname, tname or "주석")
        content = str((annot.info or {}).get("content") or "").strip()
        if tname == "Stamp":
            hint = f"[{kind}] {content}" if content else f"[{kind}]"
            return f"{hint} (드래그: 이동 · 모서리: 크기 조절 · Delete: 삭제)"
        if tname == "FreeText":
            preview = content if len(content) <= 80 else content[:77] + "..."
            base = f"[{kind}] {preview}" if preview else f"[{kind}]"
            return f"{base} (드래그: 이동 · 더블클릭: 수정 · Delete: 삭제)"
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
        rot = int(page.rotation) % 360
        rot_mat = page.rotation_matrix if rot else None
        try:
            words = page.get_text("words")
        except Exception:
            words = []

        line_groups: dict[tuple[int, int], list[tuple[float, float, float, float, str]]] = {}
        ordered: list[tuple[float, float, float, float, int, int, int, str]] = []
        for w in words:
            wx0, wy0, wx1, wy1, txt, blk_no, line_no, word_no = w[:8]
            wr = pymupdf.Rect(float(wx0), float(wy0), float(wx1), float(wy1))
            if rot_mat is not None:
                wr = wr * rot_mat
            if wr.x1 < rx0 or wr.x0 > rx1 or wr.y1 < ry0 or wr.y0 > ry1:
                continue
            ordered.append((float(wr.x0), float(wr.y0), float(wr.x1), float(wr.y1), int(blk_no), int(line_no), int(word_no), str(txt)))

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

    def _cursor_for_handle(self, handle: str) -> Qt.CursorShape:
        if handle in ("nw", "se"):
            return Qt.CursorShape.SizeFDiagCursor
        if handle in ("ne", "sw"):
            return Qt.CursorShape.SizeBDiagCursor
        if handle in ("n", "s"):
            return Qt.CursorShape.SizeVerCursor
        if handle in ("e", "w"):
            return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.ArrowCursor

    def _update_cursor_for_tool(self, tool: str) -> None:
        if tool == "select":
            self.setCursor(Qt.CursorShape.IBeamCursor)
        elif tool in (
            "highlight",
            "underline",
            "strikeout",
            "note",
            "freetext",
            "delete",
            "eyedropper",
            "text_replace",
            "image_stamp",
        ):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def _compute_resized_rect(
        self,
        orig: tuple[float, float, float, float],
        handle: str,
        cur_pt: tuple[float, float],
        keep_aspect: bool,
    ) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = orig
        cx, cy = cur_pt
        min_w = 16.0 if self._selected_annot_type == "Stamp" else 24.0
        min_h = 16.0 if self._selected_annot_type == "Stamp" else 16.0

        if "w" in handle:
            x0 = max(0.0, min(cx, x1 - min_w))
        if "e" in handle:
            x1 = min(self.page_w_pt, max(cx, x0 + min_w))
        if "n" in handle:
            y0 = max(0.0, min(cy, y1 - min_h))
        if "s" in handle:
            y1 = min(self.page_h_pt, max(cy, y0 + min_h))

        if keep_aspect and handle in ("nw", "ne", "se", "sw"):
            ow = max(1.0, orig[2] - orig[0])
            oh = max(1.0, orig[3] - orig[1])
            aspect = ow / oh
            nw = max(min_w, x1 - x0)
            nh = max(min_h, y1 - y0)
            if (nw / nh) > aspect:
                nw = max(min_w, nh * aspect)
            else:
                nh = max(min_h, nw / aspect)
            if "w" in handle:
                x0 = max(0.0, orig[2] - nw)
                nw = orig[2] - x0
                nh = min(nh, orig[3] if "n" in handle else (self.page_h_pt - orig[1]))
            else:
                x1 = min(self.page_w_pt, orig[0] + nw)
                nw = x1 - orig[0]
            if "n" in handle:
                y0 = max(0.0, orig[3] - nh)
                x_lim = nw
                if "w" in handle:
                    x0 = max(0.0, orig[2] - x_lim)
                else:
                    x1 = min(self.page_w_pt, orig[0] + x_lim)
            else:
                y1 = min(self.page_h_pt, orig[1] + nh)

        return (x0, y0, max(x0 + min_w, x1), max(y0 + min_h, y1))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            read_only = bool(self._read_only_getter())
            tool = "select" if read_only else self._tool_getter()
            pt = self._to_pdf_pt(event.position())
            self._drag_start_pt = pt
            self._drag_end_pt = pt
            self._dragging = True

            if tool == "select":
                if not read_only:
                    # 1. Check 8 resize handles of currently selected annotation
                    handle = self._hit_resize_handle(pt[0], pt[1])
                    if handle and self._selected_annot_rect_pt is not None:
                        self._interaction_mode = "resize_annot"
                        self._resize_handle = handle
                        self._interaction_orig_rect = self._selected_annot_rect_pt
                        self._preview_rect_pt = self._selected_annot_rect_pt
                        self.setCursor(self._cursor_for_handle(handle))
                        self.update()
                        event.accept()
                        return

                    # 2. Check movable annotations (FreeText, Stamp, Text)
                    hit = self._find_annot_info_at(pt[0], pt[1])
                    if hit is not None and hit.type_name in _MOVABLE_ANNOT_TYPES:
                        self.clear_selection()
                        self.set_selected_annot(hit.xref, hit.rect_vis, hit.type_name)
                        self.annot_selected.emit(self.page_index, hit.xref)
                        self._interaction_mode = "move_annot"
                        self._interaction_orig_rect = hit.rect_vis
                        self._preview_rect_pt = hit.rect_vis
                        self.setCursor(Qt.CursorShape.SizeAllCursor)
                        self.update()
                        event.accept()
                        return

                # 3. Clicking empty area clears annotation selection and starts text selection
                if self._selected_annot_xref >= 0:
                    self.clear_annot_selection()
                    self.annot_selected.emit(self.page_index, -1)
                self._interaction_mode = "select_text"
                self._update_cursor_for_tool("select")
                self.update()
                event.accept()
                return

            self._interaction_mode = "rubber"
            self._update_cursor_for_tool(tool)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        read_only = bool(self._read_only_getter())
        tool = "select" if read_only else self._tool_getter()
        pt = self._to_pdf_pt(event.position())
        if self._dragging:
            self._drag_end_pt = pt
            if not read_only and self._interaction_mode == "move_annot" and self._interaction_orig_rect and self._drag_start_pt:
                dx = pt[0] - self._drag_start_pt[0]
                dy = pt[1] - self._drag_start_pt[1]
                ox0, oy0, ox1, oy1 = self._interaction_orig_rect
                w = ox1 - ox0
                h = oy1 - oy0
                nx0 = max(0.0, min(self.page_w_pt - w, ox0 + dx))
                ny0 = max(0.0, min(self.page_h_pt - h, oy0 + dy))
                self._preview_rect_pt = (nx0, ny0, nx0 + w, ny0 + h)
                self.update()
                event.accept()
                return
            if not read_only and self._interaction_mode == "resize_annot" and self._interaction_orig_rect:
                keep_aspect = (
                    self._selected_annot_type == "Stamp"
                    and not (event.modifiers() & Qt.KeyboardModifier.AltModifier)
                )
                self._preview_rect_pt = self._compute_resized_rect(
                    self._interaction_orig_rect, self._resize_handle, pt, keep_aspect
                )
                self.update()
                event.accept()
                return
            self.update()
            event.accept()
            return

        # Hover cursor & tooltip
        if read_only:
            self.setCursor(Qt.CursorShape.IBeamCursor)
            self.setToolTip("")
            super().mouseMoveEvent(event)
            return

        if tool == "select":
            handle = self._hit_resize_handle(pt[0], pt[1])
            if handle:
                self.setCursor(self._cursor_for_handle(handle))
                self.setToolTip("드래그하여 크기 조절")
                return
            hit = self._find_annot_info_at(pt[0], pt[1])
            if hit is not None and hit.type_name in _MOVABLE_ANNOT_TYPES:
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.setCursor(Qt.CursorShape.IBeamCursor)
            self.setToolTip(hit.label if hit is not None else "")
            super().mouseMoveEvent(event)
            return

        self._update_cursor_for_tool(tool)
        hit = self._find_annot_info_at(pt[0], pt[1])
        self.setToolTip(hit.label if hit is not None else "")
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if bool(self._read_only_getter()):
            super().mouseDoubleClickEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pt = self._to_pdf_pt(event.position())
            hit = self._find_annot_info_at(pt[0], pt[1])
            if hit is not None and hit.type_name in ("Text", "FreeText"):
                self._dragging = False
                self._interaction_mode = ""
                self._drag_start_pt = None
                self._drag_end_pt = None
                self._preview_rect_pt = None
                self._interaction_orig_rect = None
                self.annot_edit_requested.emit(self.page_index, hit.xref)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            mode = self._interaction_mode
            self._interaction_mode = ""
            start_pt = self._drag_start_pt or self._to_pdf_pt(event.position())
            end_pt = self._to_pdf_pt(event.position())
            orig_rect = self._interaction_orig_rect
            preview_rect = self._preview_rect_pt
            self._drag_start_pt = None
            self._drag_end_pt = None
            self._resize_handle = ""
            self._interaction_orig_rect = None
            self._preview_rect_pt = None

            if mode in ("move_annot", "resize_annot") and orig_rect and preview_rect:
                moved = any(abs(preview_rect[i] - orig_rect[i]) >= 1.5 for i in range(4))
                if moved and self._selected_annot_xref >= 0:
                    self.annot_rect_changed.emit(
                        self.page_index,
                        self._selected_annot_xref,
                        *preview_rect,
                    )
                self.update()
                event.accept()
                return

            rx0, rx1 = min(start_pt[0], end_pt[0]), max(start_pt[0], end_pt[0])
            ry0, ry1 = min(start_pt[1], end_pt[1]), max(start_pt[1], end_pt[1])
            w_pt = rx1 - rx0
            h_pt = ry1 - ry0
            tool = "select" if bool(self._read_only_getter()) else self._tool_getter()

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
                if w_pt >= 36.0 and h_pt >= 16.0:
                    rect = (rx0, ry0, rx1, ry1)
                else:
                    box_w = min(200.0, max(96.0, self.page_w_pt - 16.0))
                    box_h = min(36.0, max(24.0, self.page_h_pt - 16.0))
                    bx0 = max(6.0, min(end_pt[0], self.page_w_pt - box_w - 6.0))
                    by0 = max(6.0, min(end_pt[1] - 6.0, self.page_h_pt - box_h - 6.0))
                    rect = (bx0, by0, bx0 + box_w, by0 + box_h)
                self.freetext_requested.emit(self.page_index, *rect)
                self.update()
            elif tool == "eyedropper":
                self.eyedropper_requested.emit(self.page_index, end_pt[0], end_pt[1])
                self.update()
            elif tool == "text_replace":
                if w_pt >= 4.0 or h_pt >= 4.0:
                    self.text_replace_requested.emit(self.page_index, rx0, ry0, rx1, ry1)
                else:
                    self.text_replace_requested.emit(self.page_index, end_pt[0], end_pt[1], end_pt[0], end_pt[1])
                self.update()
            elif tool == "image_stamp":
                if w_pt >= 16.0 and h_pt >= 16.0:
                    self.image_place_requested.emit(self.page_index, rx0, ry0, rx1, ry1)
                else:
                    self.image_place_requested.emit(self.page_index, end_pt[0], end_pt[1], end_pt[0], end_pt[1])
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
        if bool(self._read_only_getter()):
            if not self._selected_text:
                return
            menu = QMenu(self)
            menu.addAction("선택 텍스트 복사", self._copy_selected)
            menu.exec(event.globalPos())
            return

        pt = self._to_pdf_pt(QPointF(event.pos()))
        hit = self._find_annot_info_at(pt[0], pt[1])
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

        if hit is not None:
            tname = hit.type_name
            xref = hit.xref
            if tname in ("Text", "FreeText"):
                menu.addAction(
                    "메모/텍스트 편집...",
                    lambda p=self.page_index, x=xref: self.annot_edit_requested.emit(p, x),
                )
            del_label = "이 이미지 삭제" if tname == "Stamp" else "이 주석 삭제"
            menu.addAction(
                del_label,
                lambda p=self.page_index, x=pt[0], y=pt[1]: self.delete_annot_requested.emit(p, x, y),
            )
            menu.addSeparator()

        menu.addAction(
            "이 글자의 폰트 복사 (스포이드)",
            lambda p=self.page_index, x=pt[0], y=pt[1]: self.eyedropper_requested.emit(p, x, y),
        )
        menu.addAction(
            "이 글자 바로 수정...",
            lambda p=self.page_index, x=pt[0], y=pt[1]: self.text_replace_requested.emit(p, x, y, x, y),
        )
        menu.addSeparator()

        menu.addAction(
            "여기에 메모 추가...",
            lambda p=self.page_index, x=pt[0], y=pt[1]: self.note_requested.emit(p, x, y),
        )
        box_w = min(200.0, max(96.0, self.page_w_pt - 16.0))
        box_h = min(36.0, max(24.0, self.page_h_pt - 16.0))
        bx0 = max(6.0, min(pt[0], self.page_w_pt - box_w - 6.0))
        by0 = max(6.0, min(pt[1], self.page_h_pt - box_h - 6.0))
        menu.addAction(
            "여기에 텍스트 상자 추가...",
            lambda p=self.page_index, r=(bx0, by0, bx0 + box_w, by0 + box_h): self.freetext_requested.emit(p, *r),
        )
        menu.addAction(
            "여기에 이미지/서명 추가...",
            lambda p=self.page_index, x=pt[0], y=pt[1]: self.image_place_requested.emit(p, x, y, x, y),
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

        # Active rubber band for markup/insert tools
        if (
            self._dragging
            and self._interaction_mode in ("select_text", "rubber")
            and self._drag_start_pt
            and self._drag_end_pt
        ):
            x0, y0 = self._drag_start_pt
            x1, y1 = self._drag_end_pt
            rx0, rx1 = min(x0, x1) * s, max(x0, x1) * s
            ry0, ry1 = min(y0, y1) * s, max(y0, y1) * s
            tool = self._tool_getter()
            if tool == "highlight":
                border, fill = QColor("#CA8A04"), QColor(250, 204, 21, 90)
            elif tool == "strikeout":
                border, fill = QColor("#DC2626"), QColor(239, 68, 68, 55)
            elif tool == "text_replace":
                border, fill = QColor("#0D9488"), QColor(20, 184, 166, 45)
            elif tool == "image_stamp":
                border, fill = QColor("#7C3AED"), QColor(139, 92, 246, 40)
            else:
                border, fill = QColor("#2563EB"), QColor(59, 130, 246, 55)
            painter.setPen(QPen(border, 1.4, Qt.PenStyle.DashLine))
            painter.setBrush(fill)
            painter.drawRect(QRectF(rx0, ry0, max(2.0, rx1 - rx0), max(2.0, ry1 - ry0)))

        # Selected movable annotation outline + 8 resize handles
        if self._selected_annot_xref >= 0 and self._selected_annot_rect_pt is not None:
            sx0, sy0, sx1, sy1 = self._selected_annot_rect_pt
            sel_rect = QRectF(sx0 * s, sy0 * s, (sx1 - sx0) * s, (sy1 - sy0) * s)
            painter.setPen(QPen(QColor("#2563EB"), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel_rect)
            if self._selected_annot_type in _RESIZABLE_ANNOT_TYPES:
                painter.setPen(QPen(QColor("#2563EB"), 1.2))
                painter.setBrush(QColor("#FFFFFF"))
                hs = 3.5
                for hx, hy in self._handle_centers(self._selected_annot_rect_pt).values():
                    painter.drawRect(QRectF(hx * s - hs, hy * s - hs, hs * 2.0, hs * 2.0))

        # Dashed live preview during move/resize
        if self._dragging and self._interaction_mode in ("move_annot", "resize_annot") and self._preview_rect_pt is not None:
            px0, py0, px1, py1 = self._preview_rect_pt
            painter.setPen(QPen(QColor("#2563EB"), 1.5, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(59, 130, 246, 35))
            painter.drawRect(QRectF(px0 * s, py0 * s, (px1 - px0) * s, (py1 - py0) * s))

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
    pdf_copy_saved = Signal(str)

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
        self.is_preview: bool = False
        self.is_sample: bool = False
        self.is_read_only_viewer: bool = False
        self.source_office_path: Optional[Path] = None
        self.rendered_pdf_path: Optional[Path] = None
        self.office_engine_label: str = ""
        self.office_reload_callback: Optional[Callable[[Path], tuple[Path, str]]] = None
        self.default_save_dir_getter: Optional[Callable[[], Optional[Path]]] = None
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
        self._picked_style: Optional[PdfTextStyle] = None
        self._selected_annot: Optional[tuple[int, int]] = None  # (page_index, xref)
        self._pending_image: Optional[tuple[bytes, int, int, str]] = None  # (bytes, px_w, px_h, filename)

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

        for seq in ("Delete", "Backspace"):
            sc_del = QShortcut(QKeySequence(seq), self)
            sc_del.setContext(ctx)
            sc_del.activated.connect(self._handle_shortcut_delete)

        for seq, dx, dy in (
            ("Left", -1.0, 0.0),
            ("Right", 1.0, 0.0),
            ("Up", 0.0, -1.0),
            ("Down", 0.0, 1.0),
            ("Shift+Left", -10.0, 0.0),
            ("Shift+Right", 10.0, 0.0),
            ("Shift+Up", 0.0, -10.0),
            ("Shift+Down", 0.0, 10.0),
        ):
            sc_arr = QShortcut(QKeySequence(seq), self)
            sc_arr.setContext(ctx)
            sc_arr.activated.connect(lambda _dx=dx, _dy=dy: self._handle_shortcut_nudge(_dx, _dy))

        sc_esc = QShortcut(QKeySequence("Escape"), self)
        sc_esc.setContext(ctx)
        sc_esc.activated.connect(self._handle_shortcut_escape)

    def _is_text_input_focused(self) -> bool:
        fw = QApplication.focusWidget()
        return fw is self.find_input or fw is self.page_spin or isinstance(fw, (QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox))

    def _handle_shortcut_undo(self) -> None:
        fw = QApplication.focusWidget()
        if fw is self.find_input:
            self.find_input.undo()
            return
        if fw is self.page_spin or self.is_read_only_viewer:
            return
        self.undo()

    def _handle_shortcut_redo(self) -> None:
        fw = QApplication.focusWidget()
        if fw is self.find_input:
            self.find_input.redo()
            return
        if fw is self.page_spin or self.is_read_only_viewer:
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

    def _handle_shortcut_delete(self) -> None:
        if self._is_text_input_focused() or self.is_read_only_viewer:
            return
        self.delete_selected_annot()

    def _handle_shortcut_nudge(self, dx: float, dy: float) -> None:
        if self._is_text_input_focused() or self.is_read_only_viewer:
            return
        self.nudge_selected_annot(dx, dy)

    def _handle_shortcut_escape(self) -> None:
        if self._is_text_input_focused():
            return
        self._pending_image = None
        self._clear_selected_annot()
        if self._current_tool != "select":
            self.set_active_tool("select")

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
        if self.is_dirty:
            prefix = "*"
        elif self.is_preview:
            prefix = "[미리보기] "
        else:
            prefix = ""
        return f"{prefix}{self.display_title()}"

    def tooltip_text(self) -> str:
        loc = str(self.file_path) if self.file_path else "저장되지 않은 PDF"
        if self.is_read_only_viewer:
            eng = f" · 변환: {self.office_engine_label}" if self.office_engine_label else ""
            header = f"[미리보기] {loc}" if self.is_preview else loc
            hint = (
                "\n더블클릭하거나 '열기'·'탭에 고정' 시 탭에 고정됩니다"
                if self.is_preview
                else ""
            )
            return f"{header}\n읽기 전용 뷰어 · {self.page_count()}페이지{eng}{hint}"
        if self.is_preview:
            return (
                f"[미리보기] {loc}\n"
                f"PDF 페이지: {self.page_count()}페이지 · 주석: {self.total_annotation_count()}개\n"
                "더블클릭하거나 '열기'·'탭에 고정'·편집 시 탭에 고정됩니다"
            )
        return (
            f"{loc}\n"
            f"PDF 페이지: {self.page_count()}페이지 · 주석: {self.total_annotation_count()}개"
        )

    def effective_base_dir(self) -> Optional[str]:
        return str(self.file_path.parent) if self.file_path is not None else None

    def set_dirty(self, dirty: bool) -> None:
        val = False if self.is_read_only_viewer else bool(dirty)
        was_preview = self.is_preview
        if val and self.is_preview:
            self.is_preview = False
        if val != self.is_dirty:
            self.is_dirty = val
            self.dirty_changed.emit(val)
        elif was_preview and not self.is_preview:
            self.dirty_changed.emit(self.is_dirty)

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
        if self.is_read_only_viewer:
            if self.source_office_path is None:
                return None
            return {
                "kind": "office_pdf",
                "file_path": str(self.source_office_path),
                "current_page": self._current_page,
                "is_preview": bool(self.is_preview),
            }
        if self.file_path is None:
            return None
        return {
            "kind": "pdf",
            "file_path": str(self.file_path),
            "current_page": self._current_page,
            "is_preview": bool(self.is_preview and not self.is_dirty),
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
        tb.setContentsMargins(6, 4, 6, 4)
        tb.setSpacing(2)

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
        self.page_spin.setFixedWidth(40)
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
        self._edit_sep_1 = self._make_vsep()
        tb.addWidget(self._edit_sep_1)

        # Read-only Office Viewer Controls (shown only when is_read_only_viewer=True)
        self.viewer_badge_label = QLabel("")
        self.viewer_badge_label.setObjectName("DocStatsLabel")
        self.viewer_badge_label.setStyleSheet("font-weight: 600; padding: 0 6px;")
        self.viewer_badge_label.hide()
        tb.addWidget(self.viewer_badge_label)

        # Exclusive interactive tool buttons
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_buttons: dict[str, tuple[QToolButton, str]] = {}

        tool_defs = [
            ("select", "선택", "pointer", "텍스트 선택, 텍스트 상자/이미지 이동·크기 조절 (더블클릭 편집, Delete 삭제)"),
            ("highlight", "형광펜", "highlighter", "드래그한 영역에 형광펜 주석 추가"),
            ("underline", "밑줄", "underline", "드래그한 영역에 밑줄 주석 추가"),
            ("strikeout", "취소선", "strikethrough", "드래그한 영역에 취소선 주석 추가"),
            ("note", "메모", "sticky_note", "클릭한 위치에 메모(스티키 노트) 추가"),
            ("freetext", "텍스트", "text_box", "클릭/드래그 영역에 문서 폰트 자동 맞춤 텍스트 상자 추가"),
            ("text_replace", "글자수정", "text_replace", "기존 PDF 글자를 클릭/드래그하여 동일 폰트로 바로 교체"),
            ("eyedropper", "스포이드", "eyedropper", "PDF 글자를 클릭하여 폰트·크기·색상 복사"),
            ("image_stamp", "이미지", "stamp", "서명/도장/이미지(PNG·JPG)를 PDF에 삽입 (이동·크기 조절 가능)"),
            ("delete", "지우개", "eraser", "클릭한 주석 또는 이미지 삭제"),
        ]
        for key, text, icon_name, tip in tool_defs:
            btn = QToolButton()
            btn.setObjectName("PdfToolBtn")
            btn.setCheckable(True)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setIconSize(QSize(13, 13))
            if key == "image_stamp":
                btn.clicked.connect(self._on_image_tool_clicked)
            else:
                btn.clicked.connect(lambda _chk=False, k=key: self.set_active_tool(k))
            self.tool_group.addButton(btn)
            self._tool_buttons[key] = (btn, icon_name)
            tb.addWidget(btn)
        self._tool_buttons["select"][0].setChecked(True)

        self._edit_sep_2 = self._make_vsep()
        tb.addWidget(self._edit_sep_2)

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
        self._edit_sep_3 = self._make_vsep()
        tb.addWidget(self._edit_sep_3)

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

        self.btn_open_external = QToolButton()
        self.btn_open_external.setObjectName("PdfActionBtn")
        self.btn_open_external.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_open_external.setText("원본 앱으로 열기")
        self.btn_open_external.setToolTip("기본 연결 프로그램(Word/PowerPoint 등)에서 원본 문서 열기")
        self.btn_open_external.setIconSize(QSize(13, 13))
        self.btn_open_external.clicked.connect(self._on_open_external_clicked)
        self.btn_open_external.hide()
        tb.addWidget(self.btn_open_external)

        self.btn_save_pdf_copy = QToolButton()
        self.btn_save_pdf_copy.setObjectName("PdfActionBtn")
        self.btn_save_pdf_copy.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_save_pdf_copy.setText("PDF로 저장")
        self.btn_save_pdf_copy.setToolTip("현재 렌더링된 문서를 새 PDF 파일로 저장 (원본 Office 파일 보존)")
        self.btn_save_pdf_copy.setIconSize(QSize(13, 13))
        self.btn_save_pdf_copy.clicked.connect(lambda: self.save_pdf_copy())
        self.btn_save_pdf_copy.hide()
        tb.addWidget(self.btn_save_pdf_copy)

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
        self.btn_open_external.setIcon(make_icon("external_link", p.text, size=13))
        self.btn_save_pdf_copy.setIcon(make_icon("save", p.text, size=13))

        if (scale_changed or rerender) and self._doc is not None:
            for pw in self._page_widgets:
                page = self._get_page(pw.page_index)
                if page is not None:
                    pw.update_geometry_spec(page.rect.width, page.rect.height, self._scale)

    def _apply_read_only_mode(self, read_only: bool) -> None:
        ro = bool(read_only)
        self.is_read_only_viewer = ro
        for _k, (btn, _icon_name) in self._tool_buttons.items():
            btn.setVisible(not ro)
        self._edit_sep_1.setVisible(not ro)
        self._edit_sep_2.setVisible(not ro)
        self._edit_sep_3.setVisible(not ro)
        self.btn_undo.setVisible(not ro)
        self.btn_redo.setVisible(not ro)
        self.btn_pages_menu.setVisible(not ro)

        self.viewer_badge_label.setVisible(ro)
        self.btn_open_external.setVisible(ro)
        self.btn_save_pdf_copy.setVisible(ro)
        if ro:
            src = self.source_office_path or self.file_path
            is_ppt = bool(src is not None and src.suffix.lower() in OFFICE_PPT_EXTENSIONS)
            badge = "PowerPoint 뷰어 (읽기 전용)" if is_ppt else "Word 뷰어 (읽기 전용)"
            if self.office_engine_label:
                badge = f"{badge} · {self.office_engine_label}"
            self.viewer_badge_label.setText(badge)
            self._current_tool = "select"
            self._pending_image = None
            self._clear_selected_annot()
            self._tool_buttons["select"][0].setChecked(True)
            self.btn_convert_md.setToolTip("문서 내용을 마크다운(.md)으로 변환하여 새 탭에서 편집")
        else:
            self.viewer_badge_label.setText("")
            self.btn_convert_md.setToolTip("현재 PDF 내용을 마크다운(.md) 문서로 변환하여 새 탭에서 편집")

    def _on_open_external_clicked(self) -> None:
        target = self.source_office_path or self.file_path
        if target is None or not target.exists():
            QMessageBox.warning(self, "열기 오류", "원본 파일을 찾을 수 없습니다.")
            return
        if not open_in_default_app(target):
            QMessageBox.warning(self, "열기 오류", f"기본 프로그램으로 파일을 열지 못했습니다:\n{target}")
        else:
            self.status_message.emit(f"원본 앱으로 열었습니다: {target.name}")

    def set_active_tool(self, tool: str) -> None:
        if self.is_read_only_viewer and tool != "select":
            return
        if tool not in self._tool_buttons:
            return
        self._current_tool = tool
        btn = self._tool_buttons[tool][0]
        if not btn.isChecked():
            btn.setChecked(True)
        if tool != "select":
            self._clear_selected_annot()
        for pw in self._page_widgets:
            pw._update_cursor_for_tool(tool)
        labels = {
            "select": "선택 모드 (상자·이미지 클릭 후 드래그 이동 · 모서리 크기 조절 · 방향키 미세 이동 · Delete 삭제)",
            "highlight": "형광펜 모드 (드래그하여 강조)",
            "underline": "밑줄 모드 (드래그하여 밑줄)",
            "strikeout": "취소선 모드 (드래그하여 취소선)",
            "note": "메모 모드 (원하는 위치를 클릭하여 메모 추가)",
            "freetext": "텍스트 상자 모드 (클릭/드래그 시 주변 문서 폰트를 자동으로 맞춤)",
            "text_replace": "기존 글자 수정 모드 (바꿀 PDF 글자를 클릭하거나 드래그하세요)",
            "eyedropper": "폰트 스포이드 모드 (복사할 PDF 글자를 클릭하세요)",
            "image_stamp": "이미지/서명 배치 모드 (원하는 위치를 클릭하거나 드래그하여 삽입, Esc 취소)",
            "delete": "주석 지우개 모드 (삭제할 주석 또는 이미지를 클릭)",
        }
        self.status_message.emit(f"PDF 도구: {labels.get(tool, tool)}")

    def _on_image_tool_clicked(self) -> None:
        prev_tool = self._current_tool if self._current_tool != "image_stamp" else "select"
        if not self._prompt_pick_pending_image():
            self.set_active_tool(prev_tool)
            return
        self.set_active_tool("image_stamp")

    def _prompt_pick_pending_image(self) -> bool:
        start_dir = self.effective_base_dir() or str(Path.home())
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "삽입할 이미지 / 서명 / 도장 파일 선택",
            start_dir,
            "이미지 파일 (*.png *.jpg *.jpeg *.bmp *.webp);;모든 파일 (*.*)",
        )
        if not path_str:
            return False
        try:
            raw_bytes, px_w, px_h, label = self._load_image_bytes(path_str)
        except Exception as exc:
            QMessageBox.warning(self, "이미지 열기 오류", str(exc))
            return False
        self._pending_image = (raw_bytes, px_w, px_h, label)
        self.status_message.emit(
            f"이미지 준비 완료: '{label}' ({px_w}×{px_h}px) — PDF에서 삽입할 위치를 클릭하거나 드래그하세요."
        )
        return True

    @staticmethod
    def _load_image_bytes(image_source: str | Path | bytes, label: str = "image.png") -> tuple[bytes, int, int, str]:
        if isinstance(image_source, (str, Path)):
            p = Path(image_source).resolve()
            if not p.is_file():
                raise RuntimeError(f"이미지 파일을 찾을 수 없습니다: {p}")
            raw = p.read_bytes()
            label = p.name
        else:
            raw = bytes(image_source)
        img = QImage.fromData(raw)
        if img.isNull() or img.width() <= 0 or img.height() <= 0:
            raise RuntimeError("유효하지 않은 이미지 데이터입니다.")
        # Preserve PNG bytes directly; convert other formats (BMP/WebP/etc.) to PNG preserving alpha
        if not raw.startswith(b"\x89PNG\r\n\x1a\n") and not raw.startswith(b"\xff\xd8\xff"):
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if not img.save(buf, "PNG"):
                raise RuntimeError("이미지를 PNG 형식으로 변환하지 못했습니다.")
            raw = bytes(buf.data())
        return raw, int(img.width()), int(img.height()), label

    def active_tool(self) -> str:
        return self._current_tool

    # ------------------------------------------------------------------
    # Loading, Reloading & Saving
    # ------------------------------------------------------------------

    def load_pdf(self, file_path: str | Path, is_preview: bool = False) -> None:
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
        self.source_office_path = None
        self.rendered_pdf_path = None
        self.office_engine_label = ""
        self.suggested_save_path = p
        self._apply_read_only_mode(False)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._search_matches.clear()
        self._search_index = -1
        self._picked_style = None
        self._selected_annot = None
        self._pending_image = None
        self._current_page = 0
        self.set_dirty(False)
        self.is_preview = bool(is_preview)
        self.refresh_disk_signature()
        self._rebuild_page_widgets()
        self._sync_nav_and_undo_controls()

    def load_office_pdf(
        self,
        source_path: str | Path,
        pdf_path: str | Path,
        *,
        engine_label: str = "",
        is_preview: bool = False,
    ) -> None:
        src = Path(source_path).resolve()
        rendered = Path(pdf_path).resolve()
        raw = rendered.read_bytes()
        doc = pymupdf.open(stream=raw, filetype="pdf")
        if doc.needs_pass and not doc.authenticate(""):
            doc.close()
            raise RuntimeError("변환된 PDF가 암호로 보호되어 열 수 없습니다.")
        if len(doc) == 0:
            doc.close()
            raise RuntimeError("페이지가 없는 빈 문서입니다.")

        if self._doc is not None:
            self._doc.close()
        self._doc = doc
        self.file_path = src
        self.source_office_path = src
        self.rendered_pdf_path = rendered
        self.office_engine_label = engine_label
        self.suggested_save_path = src.with_suffix(".pdf")
        self._apply_read_only_mode(True)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._search_matches.clear()
        self._search_index = -1
        self._picked_style = None
        self._selected_annot = None
        self._pending_image = None
        self._current_page = 0
        self.is_dirty = False
        self.is_preview = bool(is_preview)
        self.dirty_changed.emit(False)
        self.refresh_disk_signature()
        self._rebuild_page_widgets()
        self._sync_nav_and_undo_controls()

    def reload_from_disk(self) -> bool:
        if self.is_read_only_viewer:
            if self.source_office_path is None or not self.source_office_path.exists():
                return False
            if self.office_reload_callback is None:
                return False
            prev_page = self._current_page
            new_pdf_path, new_engine = self.office_reload_callback(self.source_office_path)
            self.load_office_pdf(
                self.source_office_path,
                new_pdf_path,
                engine_label=new_engine or self.office_engine_label,
                is_preview=self.is_preview,
            )
            self.jump_to_page(min(prev_page, max(0, self.page_count() - 1)))
            self.status_message.emit(f"문서 다시 불러옴: {self.source_office_path.name}")
            return True
        if self.file_path is None or not self.file_path.exists():
            return False
        prev_page = self._current_page
        self.load_pdf(self.file_path, is_preview=self.is_preview)
        self.jump_to_page(min(prev_page, max(0, self.page_count() - 1)))
        self.status_message.emit(f"PDF 다시 불러옴: {self.file_path.name}")
        return True

    def save_pdf_copy(
        self,
        default_dir: Optional[Path] = None,
        target_path: Optional[Path] = None,
    ) -> bool:
        """Save rendered PDF pages to a separate .pdf file without modifying the Office source."""
        if self._doc is None:
            return False
        if target_path is None:
            src = self.source_office_path or self.file_path
            stem = src.stem if src is not None else Path(self.display_title()).stem
            save_dir = default_dir or (self.default_save_dir_getter() if self.default_save_dir_getter else None)
            if save_dir is not None and save_dir.exists() and save_dir.is_dir():
                base_dir = save_dir
            elif src is not None:
                base_dir = src.parent
            else:
                base_dir = Path.home()
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "PDF로 저장",
                str(base_dir / f"{stem}.pdf"),
                "PDF 문서 (*.pdf);;모든 파일 (*.*)",
            )
            if not path_str:
                return False
            target = Path(path_str)
        else:
            target = Path(target_path)
        if not target.suffix:
            target = target.with_suffix(".pdf")
        resolved = target.resolve()
        try:
            save_pdf_atomic(self._doc, resolved)
        except Exception as exc:
            QMessageBox.critical(self, "PDF 저장 오류", f"PDF 저장에 실패했습니다:\n{exc}")
            return False
        self.pdf_copy_saved.emit(str(resolved))
        self.status_message.emit(f"PDF 사본 저장 완료: {resolved}")
        return True

    def save_pdf(self, target_path: Optional[Path] = None) -> bool:
        if self._doc is None:
            return False
        if self.is_read_only_viewer:
            return self.save_pdf_copy(target_path=target_path)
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
        self.is_preview = False
        self.refresh_disk_signature()
        self.set_dirty(False)
        self.file_saved.emit(str(resolved))
        self.status_message.emit(f"PDF 저장 완료: {resolved}")
        return True

    def save_pdf_as(self, default_dir: Optional[Path] = None) -> bool:
        if self._doc is None:
            return False
        if self.is_read_only_viewer:
            return self.save_pdf_copy(default_dir=default_dir)
        save_dir = default_dir or (self.default_save_dir_getter() if self.default_save_dir_getter else None)
        if save_dir is not None and save_dir.exists() and save_dir.is_dir():
            default_name = self.file_path.name if self.file_path is not None else self.display_title()
            default_path = str(save_dir / default_name)
        else:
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
        if self._doc is None or self.is_read_only_viewer:
            return
        self._undo_stack.append(bytes(self._doc.tobytes(deflate=True)))
        if len(self._undo_stack) > self._MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore_bytes(self, snapshot: bytes) -> None:
        if self.is_read_only_viewer:
            return
        prev_len = self.page_count()
        new_doc = pymupdf.open(stream=snapshot, filetype="pdf")
        if self._doc is not None:
            self._doc.close()
        self._doc = new_doc
        self._clear_selected_annot()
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
        if self.is_read_only_viewer or not self._undo_stack or self._doc is None:
            return
        self._redo_stack.append(bytes(self._doc.tobytes(deflate=True)))
        snap = self._undo_stack.pop()
        self._restore_bytes(snap)
        self.status_message.emit("PDF 변경사항을 실행 취소했습니다.")

    def redo(self) -> None:
        if self.is_read_only_viewer or not self._redo_stack or self._doc is None:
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

    def _clear_selected_annot(self) -> None:
        self._selected_annot = None
        for pw in self._page_widgets:
            pw.clear_annot_selection()

    def _set_selected_annot(self, page_index: int, xref: int) -> None:
        if xref < 0:
            self._clear_selected_annot()
            return
        page = self._get_page(page_index)
        if page is None:
            self._clear_selected_annot()
            return
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None:
            self._clear_selected_annot()
            return
        vr = annot_visual_rect(page, target)
        r_tuple = (float(vr.x0), float(vr.y0), float(vr.x1), float(vr.y1))
        tname = _annot_type_name(target)
        self._selected_annot = (int(page_index), int(xref))
        for pw in self._page_widgets:
            if pw.page_index == page_index:
                pw.set_selected_annot(int(xref), r_tuple, tname)
            else:
                pw.clear_annot_selection()

    def _on_canvas_annot_selected(self, page_index: int, xref: int) -> None:
        if xref < 0:
            self._clear_selected_annot()
            return
        self._set_selected_annot(page_index, xref)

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
        if self.is_read_only_viewer:
            eng = f" ({self.office_engine_label})" if self.office_engine_label else ""
            return f"페이지: {cur} / {n_pages}  |  읽기 전용 뷰어{eng}"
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
                read_only_getter=lambda: self.is_read_only_viewer,
            )
            pw.markup_requested.connect(self._on_markup_requested)
            pw.note_requested.connect(self._on_note_requested)
            pw.freetext_requested.connect(self._on_freetext_requested)
            pw.delete_annot_requested.connect(self.delete_annot_at)
            pw.annot_edit_requested.connect(self._on_annot_edit_requested)
            pw.annot_rect_changed.connect(self._on_annot_rect_changed)
            pw.annot_selected.connect(self._on_canvas_annot_selected)
            pw.eyedropper_requested.connect(self._on_eyedropper_requested)
            pw.text_replace_requested.connect(self._on_text_replace_requested)
            pw.image_place_requested.connect(self._on_image_place_requested)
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
        if self.is_read_only_viewer:
            return 0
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
        if self.is_read_only_viewer:
            return
        self._apply_markup(page_index, kind, rects)
        if 0 <= page_index < len(self._page_widgets):
            self._page_widgets[page_index].clear_selection()
        self.status_message.emit("PDF 주석을 추가했습니다. (저장 시 원본 PDF에 반영)")

    def add_note_on_page(
        self, page_index: int, x_pt: float, y_pt: float, text: str
    ) -> int:
        if self.is_read_only_viewer:
            return 0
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
        if self.is_read_only_viewer:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "PDF 메모 추가", "메모(스티키 노트) 내용을 입력하세요:"
        )
        if not ok or not text.strip():
            return
        self.add_note_on_page(page_index, x_pt, y_pt, text)
        self.status_message.emit("PDF 메모를 추가했습니다.")

    def _create_freetext_internal(
        self,
        page_index: int,
        rect_vis: tuple[float, float, float, float] | pymupdf.Rect,
        text: str,
        style: PdfTextStyle,
    ) -> tuple[int, FontMatchResult]:
        """Insert a FreeText annotation with custom-font /AP/N without pushing undo."""
        assert self._doc is not None
        page = self._get_page(page_index)
        assert page is not None
        st = style.normalized()
        vr = pymupdf.Rect(rect_vis)
        pw, ph = float(page.rect.width), float(page.rect.height)
        x0 = max(0.0, min(vr.x0, pw - 16.0))
        y0 = max(0.0, min(vr.y0, ph - 12.0))
        x1 = max(x0 + 24.0, min(vr.x1, pw))
        y1 = max(y0 + 16.0, min(vr.y1, ph))
        r_vis = pymupdf.Rect(x0, y0, x1, y1)

        font_match = resolve_font_for_style(st, doc=self._doc, page=page, sample_text=text)
        r_unrot = visual_to_unrot_rect(page, r_vis)
        rgb = hex_to_rgb01(st.text_color_hex)
        fill_col = (
            (1.0, 1.0, 1.0)
            if st.bg_mode == "white"
            else (hex_to_rgb01("#FFFCE0") if st.bg_mode == "note" else (hex_to_rgb01(st.bg_color_hex) if st.bg_mode == "custom" else None))
        )
        border_col = hex_to_rgb01(st.border_color_hex) if st.border else None
        align_idx = {"left": 0, "center": 1, "right": 2}.get(st.align, 0)

        try:
            annot = page.add_freetext_annot(
                r_unrot,
                text,
                fontsize=float(st.fontsize),
                text_color=rgb,
                fill_color=fill_col,
                border_color=border_col,
                border_width=1.0 if st.border else 0.0,
                align=align_idx,
            )
        except Exception:
            annot = page.add_freetext_annot(
                r_unrot,
                text,
                fontsize=float(st.fontsize),
                fontname="korea",
                text_color=rgb,
                fill_color=fill_col,
                align=align_idx,
            )
        annot.set_info(content=text, subject=st.to_subject(kind="freetext"))
        annot.update()
        axref = int(annot.xref)

        ap_doc = build_freetext_ap_doc(r_vis.width, r_vis.height, text, st, font_match)
        try:
            attach_visual_doc_as_annot_ap(self._doc, page_index, axref, ap_doc)
        finally:
            ap_doc.close()

        return axref, font_match

    @staticmethod
    def _estimate_freetext_height(rect_h: float, text: str, fontsize: float, pad_bg: bool) -> float:
        lines = max(1, len(text.splitlines()))
        min_h = lines * float(fontsize) * 1.45 + (10.0 if pad_bg else 6.0)
        return max(float(rect_h), min_h)

    def pick_style_at(self, page_index: int, x_pt: float, y_pt: float) -> Optional[PdfTextStyle]:
        """Sample font family, size, bold, italic, and color from PDF text near (x_pt, y_pt)."""
        page = self._get_page(page_index)
        if page is None:
            return None
        style = extract_span_style_near_point(page, (x_pt, y_pt), max_dist=180.0)
        if style is not None:
            self._picked_style = style
        return style

    def _on_eyedropper_requested(self, page_index: int, x_pt: float, y_pt: float) -> None:
        if self.is_read_only_viewer:
            return
        style = self.pick_style_at(page_index, x_pt, y_pt)
        if style is None:
            self.status_message.emit("클릭한 위치 주변에서 복사할 PDF 텍스트를 찾지 못했습니다.")
            return
        page = self._get_page(page_index)
        match = resolve_font_for_style(style, doc=self._doc, page=page)
        flags_txt = "".join(
            [(" 굵게" if style.bold else ""), (" 기울임" if style.italic else "")]
        )
        self.set_active_tool("freetext")
        self.status_message.emit(
            f"폰트 복사됨: {style.font_family} {style.fontsize:g}pt{flags_txt} {style.text_color_hex} · {match.note}"
        )

    def add_freetext_on_page(
        self,
        page_index: int,
        rect: tuple[float, float, float, float] | pymupdf.Rect,
        text: str,
        fontsize: float = 12,
        text_color_hex: str = "#1D4ED8",
        fill_bg: bool = True,
        *,
        style: Optional[PdfTextStyle] = None,
        auto_match_font: bool = False,
    ) -> int:
        if self.is_read_only_viewer:
            return 0
        page = self._get_page(page_index)
        clean = (text or "").strip()
        if page is None or not clean:
            return 0
        pdf_rect = pymupdf.Rect(rect)

        if style is not None:
            use_style = style.normalized()
        elif auto_match_font:
            detected = extract_span_style_near_point(page, (pdf_rect.x0, pdf_rect.y0), max_dist=160.0)
            if detected is not None:
                use_style = detected
            else:
                use_style = PdfTextStyle(
                    fontsize=float(fontsize),
                    text_color_hex=text_color_hex,
                    bg_mode="note" if fill_bg else "transparent",
                    border=fill_bg,
                ).normalized()
        else:
            use_style = PdfTextStyle(
                fontsize=float(fontsize),
                text_color_hex=text_color_hex,
                bg_mode="note" if fill_bg else "transparent",
                border=fill_bg,
            ).normalized()

        self._push_undo_snapshot()
        pad_bg = use_style.bg_mode != "transparent" or use_style.border
        target_h = self._estimate_freetext_height(pdf_rect.height, clean, use_style.fontsize, pad_bg)
        r_vis = (pdf_rect.x0, pdf_rect.y0, pdf_rect.x1, pdf_rect.y0 + target_h)
        axref, _match = self._create_freetext_internal(page_index, r_vis, clean, use_style)
        self._set_selected_annot(page_index, axref)
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return axref

    def _on_freetext_requested(
        self, page_index: int, x0: float, y0: float, x1: float, y1: float
    ) -> None:
        if self.is_read_only_viewer:
            return
        page = self._get_page(page_index)
        if page is None:
            return
        if self._picked_style is not None:
            init_style = self._picked_style
        else:
            detected = extract_span_style_near_point(page, (x0, y0), max_dist=160.0)
            init_style = detected if detected is not None else PdfTextStyle(
                fontsize=12.0, text_color_hex="#1D4ED8", bg_mode="note", border=True
            )
        fmatch = resolve_font_for_style(init_style, doc=self._doc, page=page)
        dlg = _PdfFreeTextDialog(
            initial_style=init_style,
            font_match=fmatch,
            title="PDF 텍스트 상자 추가",
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        text, style, _redact = dlg.values()
        if not text:
            return
        self.add_freetext_on_page(page_index, (x0, y0, x1, y1), text, style=style)
        self.set_active_tool("select")
        self.status_message.emit("PDF 텍스트 상자를 추가했습니다. (드래그로 이동 · 모서리로 크기 조절 가능)")

    def edit_freetext_annot(
        self,
        page_index: int,
        xref: int,
        new_text: str,
        style: PdfTextStyle,
    ) -> int:
        """Replace text and styling of an existing FreeText annotation as a single undo step."""
        if self.is_read_only_viewer:
            return 0
        page = self._get_page(page_index)
        clean = (new_text or "").strip()
        if page is None or not clean:
            return 0
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None or _annot_type_name(target) != "FreeText":
            return 0
        old_vis = annot_visual_rect(page, target)
        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        t2 = next((a for a in p2.annots() if int(a.xref) == int(xref)), None) if p2 else None
        if p2 is None or t2 is None:
            return 0
        p2.delete_annot(t2)
        st = style.normalized()
        pad_bg = st.bg_mode != "transparent" or st.border
        target_h = self._estimate_freetext_height(old_vis.height, clean, st.fontsize, pad_bg)
        new_vis = (old_vis.x0, old_vis.y0, max(old_vis.x1, old_vis.x0 + 48.0), old_vis.y0 + target_h)
        new_xref, _match = self._create_freetext_internal(page_index, new_vis, clean, st)
        self._set_selected_annot(page_index, new_xref)
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return new_xref

    def _on_annot_edit_requested(self, page_index: int, xref: int) -> None:
        if self.is_read_only_viewer:
            return
        page = self._get_page(page_index)
        if page is None:
            return
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None:
            return
        tname = _annot_type_name(target)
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
            subj = str((target.info or {}).get("subject") or "")
            init_style = PdfTextStyle.from_subject(subj) or PdfTextStyle(
                fontsize=12.0, text_color_hex="#1D4ED8", bg_mode="note", border=True
            )
            fmatch = resolve_font_for_style(init_style, doc=self._doc, page=page, sample_text=cur_txt)
            dlg = _PdfFreeTextDialog(
                initial_text=cur_txt,
                initial_style=init_style,
                font_match=fmatch,
                title="PDF 텍스트 상자 수정",
                parent=self,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            new_txt, new_style, _redact = dlg.values()
            if not new_txt:
                return
            self.edit_freetext_annot(page_index, xref, new_txt, new_style)
            self.status_message.emit("PDF 텍스트 상자를 수정했습니다.")

    def move_or_resize_annot(
        self,
        page_index: int,
        xref: int,
        new_rect_vis: tuple[float, float, float, float] | pymupdf.Rect,
    ) -> bool:
        """Move or resize a FreeText, Stamp, or Text annotation using visual coordinates."""
        if self.is_read_only_viewer:
            return False
        page = self._get_page(page_index)
        if page is None:
            return False
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None:
            return False
        tname = _annot_type_name(target)
        if tname not in _MOVABLE_ANNOT_TYPES:
            return False

        old_vis = annot_visual_rect(page, target)
        nr = pymupdf.Rect(new_rect_vis)
        pw, ph = float(page.rect.width), float(page.rect.height)
        nw = max(12.0, min(pw, float(nr.width)))
        nh = max(12.0, min(ph, float(nr.height)))
        nx0 = max(0.0, min(pw - nw, float(nr.x0)))
        ny0 = max(0.0, min(ph - nh, float(nr.y0)))
        clamped_vis = pymupdf.Rect(nx0, ny0, nx0 + nw, ny0 + nh)

        size_changed = abs(clamped_vis.width - old_vis.width) > 0.5 or abs(clamped_vis.height - old_vis.height) > 0.5
        subj = str((target.info or {}).get("subject") or "")
        content = str((target.info or {}).get("content") or "").strip()

        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        t2 = next((a for a in p2.annots() if int(a.xref) == int(xref)), None) if p2 else None
        if p2 is None or t2 is None:
            return False

        t2.set_rect(visual_to_unrot_rect(p2, clamped_vis))
        if tname == "Text":
            t2.update()
        elif tname == "FreeText" and size_changed and content:
            style = PdfTextStyle.from_subject(subj)
            if style is not None:
                fmatch = resolve_font_for_style(style, doc=self._doc, page=p2, sample_text=content)
                ap_doc = build_freetext_ap_doc(clamped_vis.width, clamped_vis.height, content, style, fmatch)
                try:
                    attach_visual_doc_as_annot_ap(self._doc, page_index, int(t2.xref), ap_doc)
                finally:
                    ap_doc.close()
        # Note: for Stamp and move-only FreeText, omitting t2.update() preserves the custom /AP/N Form XObject!

        self._set_selected_annot(page_index, int(xref))
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return True

    def _on_annot_rect_changed(
        self, page_index: int, xref: int, x0: float, y0: float, x1: float, y1: float
    ) -> None:
        if self.move_or_resize_annot(page_index, xref, (x0, y0, x1, y1)):
            self.status_message.emit("위치/크기를 변경했습니다. (Ctrl+Z로 실행 취소 가능)")

    def nudge_selected_annot(self, dx_pt: float, dy_pt: float) -> bool:
        if self.is_read_only_viewer or self._selected_annot is None:
            return False
        page_index, xref = self._selected_annot
        page = self._get_page(page_index)
        if page is None:
            return False
        target = next((a for a in page.annots() if int(a.xref) == int(xref)), None)
        if target is None:
            self._clear_selected_annot()
            return False
        vr = annot_visual_rect(page, target)
        return self.move_or_resize_annot(
            page_index, xref, (vr.x0 + dx_pt, vr.y0 + dy_pt, vr.x1 + dx_pt, vr.y1 + dy_pt)
        )

    def delete_selected_annot(self) -> bool:
        if self.is_read_only_viewer or self._selected_annot is None:
            return False
        page_index, xref = self._selected_annot
        return self.delete_annot_by_xref(page_index, xref)

    def replace_pdf_text_in_rect(
        self,
        page_index: int,
        target_rect_vis: tuple[float, float, float, float] | pymupdf.Rect,
        new_text: str,
        style: PdfTextStyle,
        *,
        redact_original: bool = True,
        redact_bg_hex: Optional[str] = None,
    ) -> int:
        """Erase existing PDF text via text-only redaction (keeping borders/images) and insert matched FreeText."""
        if self.is_read_only_viewer:
            return 0
        page = self._get_page(page_index)
        clean = (new_text or "").strip()
        if page is None or not clean:
            return 0
        tr = pymupdf.Rect(target_rect_vis)
        bg_hex = redact_bg_hex or sample_page_bg_color(page, (tr.x0, tr.y0, tr.x1, tr.y1))

        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        assert p2 is not None

        if redact_original:
            pad_y = 0.25 if tr.height > 8.0 else 0.0
            redact_vis = pymupdf.Rect(tr.x0, tr.y0 + pad_y, tr.x1, max(tr.y0 + pad_y + 1.0, tr.y1 - pad_y))
            p2.add_redact_annot(visual_to_unrot_rect(p2, redact_vis), fill=hex_to_rgb01(bg_hex))
            p2.apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_NONE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
            )
            try:
                rot_mat = p2.rotation_matrix
                for w in list(p2.widgets() or []):
                    w_vis = pymupdf.Rect(w.rect) * rot_mat
                    if w_vis.intersects(redact_vis):
                        p2.delete_widget(w)
            except Exception:
                pass

        st = style.normalized()
        longest_line = max((len(line) for line in clean.splitlines()), default=1)
        est_w = max(tr.width + 6.0, longest_line * st.fontsize * 0.65 + 12.0)
        pad_bg = st.bg_mode != "transparent" or st.border
        est_h = self._estimate_freetext_height(tr.height + 2.0, clean, st.fontsize, pad_bg)
        pw = float(p2.rect.width)
        new_x0 = max(0.0, tr.x0 - 1.0)
        new_x1 = min(pw, new_x0 + est_w)
        new_y0 = max(0.0, tr.y0 - 1.0)
        new_vis = (new_x0, new_y0, max(new_x0 + 24.0, new_x1), new_y0 + est_h)

        axref, _match = self._create_freetext_internal(page_index, new_vis, clean, st)
        self._set_selected_annot(page_index, axref)
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return axref

    def _on_text_replace_requested(
        self, page_index: int, x0: float, y0: float, x1: float, y1: float
    ) -> None:
        if self.is_read_only_viewer:
            return
        page = self._get_page(page_index)
        if page is None:
            return
        query = (x0, y0) if (abs(x1 - x0) < 4.0 and abs(y1 - y0) < 4.0) else (x0, y0, x1, y1)
        found = extract_text_target_at(page, query)
        if found is None:
            self.status_message.emit("선택한 영역에서 수정할 PDF 텍스트를 찾지 못했습니다.")
            return
        bbox_vis, orig_text, style = found
        bg_hex = sample_page_bg_color(page, bbox_vis)
        fmatch = resolve_font_for_style(style, doc=self._doc, page=page, sample_text=orig_text)
        dlg = _PdfFreeTextDialog(
            initial_text=orig_text,
            initial_style=style,
            font_match=fmatch,
            show_redact_option=True,
            title="기존 PDF 글자 수정",
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_txt, new_style, redact_orig = dlg.values()
        if not new_txt:
            return
        self.replace_pdf_text_in_rect(
            page_index,
            bbox_vis,
            new_txt,
            new_style,
            redact_original=redact_orig,
            redact_bg_hex=bg_hex,
        )
        self.set_active_tool("select")
        self.status_message.emit("기존 PDF 글자를 교체했습니다. (위치 이동·크기 조절 및 Ctrl+Z 가능)")

    def add_image_stamp_on_page(
        self,
        page_index: int,
        rect_vis: tuple[float, float, float, float] | pymupdf.Rect,
        image_source: str | Path | bytes,
        label: str = "image.png",
    ) -> int:
        """Insert a PNG/JPG/BMP/WebP image (preserving alpha) as a movable/resizable Stamp annotation."""
        if self.is_read_only_viewer:
            return 0
        page = self._get_page(page_index)
        if page is None:
            return 0
        raw_bytes, _px_w, _px_h, resolved_label = self._load_image_bytes(image_source, label=label)
        vr = pymupdf.Rect(rect_vis)
        pw, ph = float(page.rect.width), float(page.rect.height)
        w = max(16.0, min(pw, float(vr.width)))
        h = max(16.0, min(ph, float(vr.height)))
        x0 = max(0.0, min(pw - w, float(vr.x0)))
        y0 = max(0.0, min(ph - h, float(vr.y0)))
        clamped_vis = pymupdf.Rect(x0, y0, x0 + w, y0 + h)

        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        assert p2 is not None
        stamp = p2.add_stamp_annot(visual_to_unrot_rect(p2, clamped_vis), stamp=0)
        stamp.set_info(
            content=resolved_label,
            subject=json.dumps({"maru_kind": "image_stamp", "label": resolved_label}, ensure_ascii=False),
        )
        stamp.update()
        # PyMuPDF's add_stamp_annot/update forces the built-in "Approved" aspect ratio (~3.8:1);
        # restore the exact requested rect before attaching the custom image Form XObject.
        stamp.set_rect(visual_to_unrot_rect(p2, clamped_vis))
        sxref = int(stamp.xref)

        ap_doc = build_image_stamp_ap_doc(clamped_vis.width, clamped_vis.height, raw_bytes)
        try:
            attach_visual_doc_as_annot_ap(self._doc, page_index, sxref, ap_doc)
        finally:
            ap_doc.close()

        self._set_selected_annot(page_index, sxref)
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        return sxref

    def _on_image_place_requested(
        self, page_index: int, x0: float, y0: float, x1: float, y1: float
    ) -> None:
        if self.is_read_only_viewer:
            return
        page = self._get_page(page_index)
        if page is None:
            return
        if self._pending_image is None:
            if not self._prompt_pick_pending_image():
                return
        assert self._pending_image is not None
        raw_bytes, px_w, px_h, label = self._pending_image
        pw, ph = float(page.rect.width), float(page.rect.height)
        if abs(x1 - x0) >= 16.0 and abs(y1 - y0) >= 16.0:
            rect = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        else:
            aspect = px_w / max(1.0, float(px_h))
            max_side = min(140.0, pw * 0.35, ph * 0.35)
            if aspect >= 1.0:
                w = max_side
                h = max(20.0, w / aspect)
            else:
                h = max_side
                w = max(20.0, h * aspect)
            bx0 = max(4.0, min(x0, pw - w - 4.0))
            by0 = max(4.0, min(y0, ph - h - 4.0))
            rect = (bx0, by0, bx0 + w, by0 + h)

        self.add_image_stamp_on_page(page_index, rect, raw_bytes, label=label)
        self._pending_image = None
        self.set_active_tool("select")
        self.status_message.emit(f"'{label}' 이미지를 삽입했습니다. (드래그 이동 · 모서리 크기 조절 · Delete 삭제)")

    def delete_annot_at(self, page_index: int, x_pt: float, y_pt: float) -> bool:
        if self.is_read_only_viewer:
            return False
        page = self._get_page(page_index)
        if page is None:
            return False
        pt = pymupdf.Point(x_pt, y_pt)
        hit = None
        for annot in page.annots():
            r = annot_visual_rect(page, annot)
            if pymupdf.Rect(r.x0 - 4.0, r.y0 - 4.0, r.x1 + 4.0, r.y1 + 4.0).contains(pt):
                hit = annot
        if hit is None:
            return False
        return self.delete_annot_by_xref(page_index, int(hit.xref))

    def delete_annot_by_xref(self, page_index: int, xref: int) -> bool:
        if self.is_read_only_viewer:
            return False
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
            if self._selected_annot == (int(page_index), int(xref)):
                self._clear_selected_annot()
            self.set_dirty(True)
            self._refresh_single_page(page_index)
            self.status_message.emit("PDF 주석을 삭제했습니다.")
            return True
        return False

    # ------------------------------------------------------------------
    # Page Organization (Rotate, Move, Delete, Merge, Extract)
    # ------------------------------------------------------------------

    def rotate_page(self, page_index: int, delta_deg: int) -> bool:
        if self.is_read_only_viewer:
            return False
        page = self._get_page(page_index)
        if page is None:
            return False
        self._push_undo_snapshot()
        p2 = self._get_page(page_index)
        assert p2 is not None
        new_rot = (int(p2.rotation) + int(delta_deg)) % 360
        p2.set_rotation(new_rot)
        self._clear_selected_annot()
        self.set_dirty(True)
        self._refresh_single_page(page_index)
        self.status_message.emit(f"{page_index + 1}페이지를 회전했습니다 ({new_rot}°).")
        return True

    def rotate_current_page(self, delta_deg: int) -> bool:
        return self.rotate_page(self._current_page, delta_deg)

    def delete_page(self, page_index: int) -> bool:
        if self.is_read_only_viewer or self._doc is None or not (0 <= page_index < len(self._doc)):
            return False
        if len(self._doc) <= 1:
            self.status_message.emit("마지막 1페이지는 삭제할 수 없습니다.")
            return False
        self._push_undo_snapshot()
        self._doc.delete_page(page_index)
        self._clear_selected_annot()
        self._current_page = min(page_index, len(self._doc) - 1)
        self.set_dirty(True)
        self._rebuild_page_widgets()
        self.content_changed.emit()
        self.status_message.emit(f"{page_index + 1}페이지를 삭제했습니다.")
        return True

    def delete_current_page(self) -> bool:
        return self.delete_page(self._current_page)

    def move_page(self, page_index: int, delta: int) -> bool:
        if self.is_read_only_viewer or self._doc is None:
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
        if self.is_read_only_viewer or self._doc is None:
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
        if self.is_read_only_viewer or self._doc is None:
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

        save_dir = self.default_save_dir_getter() if self.default_save_dir_getter else None
        if save_dir is not None and save_dir.exists() and save_dir.is_dir():
            base_dir = save_dir
        else:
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
