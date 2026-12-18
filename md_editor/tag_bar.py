"""Compact per-document tag chip strip for Markdown tabs."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from md_editor.icons import make_icon
from md_editor.themes import LIGHT_PALETTE, ThemePalette


class _TagInputEscFilter(QObject):
    """Cancel inline tag editing on Escape without losing normal text editing keys."""

    def __init__(self, tag_bar: "DocumentTagBar") -> None:
        super().__init__(tag_bar)
        self._bar = tag_bar

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self._bar.cancel_input()
            return True
        if event.type() == QEvent.Type.FocusOut:
            self._bar._on_input_focus_out()
        return False


class DocumentTagBar(QFrame):
    """Compact top bar showing YAML frontmatter + inline #tags and quick tag/report controls."""

    tag_added = Signal(str)
    tag_removed = Signal(str)
    tag_clicked = Signal(str)
    report_requested = Signal()

    def __init__(self, palette: ThemePalette = LIGHT_PALETTE, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DocumentTagBar")
        self.setFixedHeight(34)

        self._palette: ThemePalette = palette
        self._read_only: bool = False
        self._frontmatter_tags: list[str] = []
        self._inline_tags: list[str] = []
        self._chip_widgets: list[QWidget] = []
        self._committing_input: bool = False

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 3, 10, 3)
        root.setSpacing(6)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(14, 14)
        root.addWidget(self.icon_label)

        self.title_label = QLabel("태그")
        self.title_label.setObjectName("TagBarTitle")
        root.addWidget(self.title_label)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setFixedHeight(26)
        self.scroll_area.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget "
            "{ background: transparent; border: none; }"
        )

        self.chips_container = QWidget()
        self.chips_layout = QHBoxLayout(self.chips_container)
        self.chips_layout.setContentsMargins(0, 1, 0, 1)
        self.chips_layout.setSpacing(5)

        self.add_btn = QPushButton("+ 태그")
        self.add_btn.setObjectName("TagAddBtn")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setToolTip("YAML 문서 태그 추가 (본문에서도 #태그 입력 가능)")
        self.add_btn.setFixedHeight(22)
        self.add_btn.clicked.connect(self.focus_add_input)

        self.tag_input = QLineEdit()
        self.tag_input.setObjectName("TagInputEdit")
        self.tag_input.setPlaceholderText("태그 입력 후 Enter (쉼표로 구분)...")
        self.tag_input.setFixedHeight(22)
        self.tag_input.hide()
        self.tag_input.returnPressed.connect(self._commit_input)
        self._esc_filter = _TagInputEscFilter(self)
        self.tag_input.installEventFilter(self._esc_filter)

        self.chips_layout.addWidget(self.add_btn)
        self.chips_layout.addWidget(self.tag_input)
        self.chips_layout.addStretch(1)

        self.scroll_area.setWidget(self.chips_container)
        root.addWidget(self.scroll_area, 1)

        self.report_btn = QToolButton()
        self.report_btn.setObjectName("TagBarActionBtn")
        self.report_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.report_btn.setIconSize(QSize(13, 13))
        self.report_btn.setText("태그·해시")
        self.report_btn.setToolTip("본문 제외 문서별 태그 · #제목 · 파일 해시 목록 출력 (Ctrl+Shift+G)")
        self.report_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.report_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.report_btn.clicked.connect(self.report_requested)
        root.addWidget(self.report_btn)

        self.apply_palette(palette)

    def apply_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.icon_label.setPixmap(make_icon("tag", palette.muted, size=13).pixmap(13, 13))
        self.report_btn.setIcon(make_icon("hash", palette.accent, size=13))

    def set_read_only(self, read_only: bool) -> None:
        ro = bool(read_only)
        if ro == self._read_only:
            return
        self._read_only = ro
        if ro:
            self.cancel_input()
            self.add_btn.hide()
        else:
            self.add_btn.setVisible(not self.tag_input.isVisible())
        self._rebuild_chips()

    def focus_add_input(self) -> None:
        if self._read_only:
            return
        self.add_btn.hide()
        self.tag_input.show()
        self.tag_input.setFocus()
        self.scroll_area.ensureWidgetVisible(self.tag_input, 20, 0)

    def cancel_input(self) -> None:
        self.tag_input.clear()
        self.tag_input.hide()
        self.add_btn.setVisible(not self._read_only)

    def _on_input_focus_out(self) -> None:
        if self._committing_input or not self.tag_input.isVisible():
            return
        raw = self.tag_input.text().strip()
        if raw:
            self._commit_input()
        else:
            self.cancel_input()

    def _commit_input(self) -> None:
        if self._committing_input:
            return
        self._committing_input = True
        try:
            raw = self.tag_input.text().strip()
            self.tag_input.clear()
            self.tag_input.hide()
            self.add_btn.setVisible(not self._read_only)
            if raw and not self._read_only:
                self.tag_added.emit(raw)
        finally:
            self._committing_input = False

    def set_tags(self, frontmatter_tags: list[str], inline_tags: list[str]) -> None:
        fm = list(frontmatter_tags or [])
        fm_keys = {t.lower() for t in fm}
        inline_only = [t for t in (inline_tags or []) if t.lower() not in fm_keys]
        if fm == self._frontmatter_tags and inline_only == self._inline_tags:
            return
        self._frontmatter_tags = fm
        self._inline_tags = inline_only
        self._rebuild_chips()

    def chip_labels(self) -> list[str]:
        labels = [f"#{t}" for t in self._frontmatter_tags]
        labels.extend(f"#{t}" for t in self._inline_tags)
        return labels

    def _make_chip_widget(self, tag: str, removable: bool) -> QFrame:
        chip = QFrame()
        chip.setObjectName("TagChip" if removable else "TagChipInline")
        chip.setFixedHeight(22)
        layout = QHBoxLayout(chip)
        layout.setContentsMargins(0, 0, 2 if removable else 0, 0)
        layout.setSpacing(0)

        btn = QPushButton(f"#{tag}")
        btn.setObjectName("TagChipBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFlat(True)
        btn.setToolTip(
            f"YAML 태그 #{tag} — 클릭하여 같은 태그 문서 보기"
            if removable
            else f"본문 #태그 #{tag} — 클릭하여 같은 태그 문서 보기"
        )
        btn.clicked.connect(lambda _chk=False, t=tag: self.tag_clicked.emit(t))
        layout.addWidget(btn)

        if removable and not self._read_only:
            close_btn = QToolButton()
            close_btn.setObjectName("TagChipCloseBtn")
            close_btn.setText("×")
            close_btn.setToolTip(f"#{tag} 태그 제거")
            close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            close_btn.setFixedSize(16, 18)
            close_btn.clicked.connect(lambda _chk=False, t=tag: self.tag_removed.emit(t))
            layout.addWidget(close_btn)

        return chip

    def _rebuild_chips(self) -> None:
        for w in self._chip_widgets:
            self.chips_layout.removeWidget(w)
            w.deleteLater()
        self._chip_widgets.clear()

        insert_pos = 0
        for t in self._frontmatter_tags:
            chip = self._make_chip_widget(t, removable=True)
            self.chips_layout.insertWidget(insert_pos, chip)
            self._chip_widgets.append(chip)
            insert_pos += 1

        for t in self._inline_tags:
            chip = self._make_chip_widget(t, removable=False)
            self.chips_layout.insertWidget(insert_pos, chip)
            self._chip_widgets.append(chip)
            insert_pos += 1
