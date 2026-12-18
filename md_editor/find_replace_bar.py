"""Inline Find and Replace bar supporting both WYSIWYG and Raw editors."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from md_editor.themes import LIGHT_PALETTE, ThemePalette


class FindReplaceBar(QFrame):
    """Collapsible Find & Replace bar attached to the currently active editor."""

    closed = Signal()
    document_modified = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("FindReplaceBar")
        self._palette: ThemePalette = LIGHT_PALETTE
        self._editor: Optional[QWidget] = None
        self._read_only: bool = False
        self._matches: list[QTextCursor] = []
        self._current_index: int = -1

        self._build_ui()
        self.hide()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 6)
        root.setSpacing(6)

        # Row 1: Find
        find_row = QHBoxLayout()
        find_row.setSpacing(6)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("문서에서 찾기...")
        self.search_input.setMinimumWidth(220)
        self.search_input.textChanged.connect(self._on_query_changed)
        self.search_input.installEventFilter(self)

        self.count_label = QLabel("0 / 0")
        self.count_label.setObjectName("FindCountLabel")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.prev_btn = QToolButton()
        self.prev_btn.setText("▲")
        self.prev_btn.setToolTip("이전 찾기 (Shift+Enter)")
        self.prev_btn.clicked.connect(self.find_prev)

        self.next_btn = QToolButton()
        self.next_btn.setText("▼")
        self.next_btn.setToolTip("다음 찾기 (Enter)")
        self.next_btn.clicked.connect(self.find_next)

        self.case_btn = QToolButton()
        self.case_btn.setText("Aa")
        self.case_btn.setCheckable(True)
        self.case_btn.setToolTip("대소문자 구분")
        self.case_btn.toggled.connect(self._on_query_changed)

        self.word_btn = QToolButton()
        self.word_btn.setText("W")
        self.word_btn.setCheckable(True)
        self.word_btn.setToolTip("단어 단위 일치")
        self.word_btn.toggled.connect(self._on_query_changed)

        self.toggle_replace_btn = QToolButton()
        self.toggle_replace_btn.setText("바꾸기")
        self.toggle_replace_btn.setCheckable(True)
        self.toggle_replace_btn.setToolTip("바꾸기 펼치기/접기")
        self.toggle_replace_btn.toggled.connect(self._on_replace_toggled)

        self.close_btn = QToolButton()
        self.close_btn.setText("✕")
        self.close_btn.setToolTip("닫기 (Esc)")
        self.close_btn.clicked.connect(self.close_bar)

        find_row.addWidget(self.search_input, 1)
        find_row.addWidget(self.count_label)
        find_row.addWidget(self.prev_btn)
        find_row.addWidget(self.next_btn)
        find_row.addWidget(self.case_btn)
        find_row.addWidget(self.word_btn)
        find_row.addWidget(self.toggle_replace_btn)
        find_row.addWidget(self.close_btn)
        root.addLayout(find_row)

        # Row 2: Replace
        self.replace_row_widget = QWidget()
        replace_row = QHBoxLayout(self.replace_row_widget)
        replace_row.setContentsMargins(0, 0, 0, 0)
        replace_row.setSpacing(6)

        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("바꿀 내용...")
        self.replace_input.setMinimumWidth(220)
        self.replace_input.installEventFilter(self)

        self.replace_btn = QPushButton("바꾸기")
        self.replace_btn.clicked.connect(self.replace_current)

        self.replace_all_btn = QPushButton("모두 바꾸기")
        self.replace_all_btn.clicked.connect(self.replace_all)

        replace_row.addWidget(self.replace_input, 1)
        replace_row.addWidget(self.replace_btn)
        replace_row.addWidget(self.replace_all_btn)
        self.replace_row_widget.hide()
        root.addWidget(self.replace_row_widget)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == event.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            if obj is self.search_input and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    self.find_prev()
                else:
                    self.find_next()
                return True
            if obj is self.replace_input and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.replace_current()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(event)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        if self.isVisible():
            self._highlight_matches()

    def attach_editor(self, editor: QWidget, read_only: bool = False) -> None:
        if self._editor is not None and self._editor is not editor:
            self._clear_editor_highlights(self._editor)
        self._editor = editor
        self._read_only = read_only
        self._update_replace_availability()
        if self.isVisible():
            self._collect_matches(move_cursor=False)

    def _update_replace_availability(self) -> None:
        can_replace = not self._read_only
        self.toggle_replace_btn.setEnabled(can_replace)
        self.replace_btn.setEnabled(can_replace)
        self.replace_all_btn.setEnabled(can_replace)
        self.replace_input.setEnabled(can_replace)
        if not can_replace:
            self.toggle_replace_btn.setChecked(False)
            self.replace_row_widget.hide()

    def _on_replace_toggled(self, checked: bool) -> None:
        self.replace_row_widget.setVisible(checked and not self._read_only)
        if checked and not self._read_only:
            self.replace_input.setFocus()

    def open_find(self, prefill: str = "") -> None:
        self.show()
        self.toggle_replace_btn.setChecked(False)
        self.replace_row_widget.hide()
        if prefill:
            self.search_input.setText(prefill)
        self.search_input.setFocus()
        self.search_input.selectAll()
        self._collect_matches(move_cursor=True)

    def open_replace(self, prefill: str = "") -> None:
        self.show()
        if prefill:
            self.search_input.setText(prefill)
        if not self._read_only:
            self.toggle_replace_btn.setChecked(True)
            self.replace_row_widget.show()
        self.search_input.setFocus()
        self.search_input.selectAll()
        self._collect_matches(move_cursor=True)

    def close_bar(self) -> None:
        self._matches.clear()
        self._current_index = -1
        self.count_label.setText("0 / 0")
        if self._editor is not None:
            self._clear_editor_highlights(self._editor)
            self._editor.setFocus()
        self.hide()
        self.closed.emit()

    def _clear_editor_highlights(self, editor: QWidget) -> None:
        if hasattr(editor, "set_find_extra_selections"):
            editor.set_find_extra_selections([])

    def _find_flags(self) -> QTextDocument.FindFlag:
        flags = QTextDocument.FindFlag(0)
        if self.case_btn.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if self.word_btn.isChecked():
            flags |= QTextDocument.FindFlag.FindWholeWords
        return flags

    def _on_query_changed(self) -> None:
        self._collect_matches(move_cursor=True)

    def _collect_matches(self, move_cursor: bool = False) -> None:
        self._matches.clear()
        self._current_index = -1

        if self._editor is None:
            self.count_label.setText("0 / 0")
            return

        query = self.search_input.text()
        if not query:
            self.count_label.setText("0 / 0")
            self._clear_editor_highlights(self._editor)
            return

        doc: QTextDocument = self._editor.document()
        flags = self._find_flags()
        pos = 0
        while True:
            match = doc.find(query, pos, flags)
            if match.isNull():
                break
            if match.selectionEnd() <= pos:
                break
            self._matches.append(match)
            pos = match.selectionEnd()

        if self._matches:
            cur_pos = self._editor.textCursor().selectionStart()
            chosen = 0
            for idx, m in enumerate(self._matches):
                if m.selectionStart() >= cur_pos:
                    chosen = idx
                    break
            self._current_index = chosen
            self._update_count_label()
            self._highlight_matches()
            if move_cursor:
                self._focus_current_match()
        else:
            self.count_label.setText("0 / 0")
            self._clear_editor_highlights(self._editor)

    def _update_count_label(self) -> None:
        if not self._matches or self._current_index < 0:
            self.count_label.setText("0 / 0")
        else:
            self.count_label.setText(f"{self._current_index + 1} / {len(self._matches)}")

    def _highlight_matches(self) -> None:
        if self._editor is None:
            return
        selections: list[QTextEdit.ExtraSelection] = []
        match_bg = QColor(self._palette.find_match_bg)
        cur_bg = QColor(self._palette.find_current_bg)

        for idx, m in enumerate(self._matches):
            sel = QTextEdit.ExtraSelection()
            sel.cursor = QTextCursor(m)
            if idx == self._current_index:
                sel.format.setBackground(cur_bg)
                sel.format.setForeground(QColor("#111827"))
            else:
                sel.format.setBackground(match_bg)
            selections.append(sel)

        if hasattr(self._editor, "set_find_extra_selections"):
            self._editor.set_find_extra_selections(selections)

    def _focus_current_match(self) -> None:
        if self._editor is None or not (0 <= self._current_index < len(self._matches)):
            return
        m = self._matches[self._current_index]
        self._editor.setTextCursor(QTextCursor(m))
        self._editor.ensureCursorVisible()

    def find_next(self) -> None:
        if not self._matches:
            self._collect_matches(move_cursor=True)
            return
        self._current_index = (self._current_index + 1) % len(self._matches)
        self._update_count_label()
        self._highlight_matches()
        self._focus_current_match()

    def find_prev(self) -> None:
        if not self._matches:
            self._collect_matches(move_cursor=True)
            return
        self._current_index = (self._current_index - 1) % len(self._matches)
        self._update_count_label()
        self._highlight_matches()
        self._focus_current_match()

    def replace_current(self) -> int:
        if self._editor is None or self._read_only or not self._matches:
            return 0
        if not (0 <= self._current_index < len(self._matches)):
            return 0

        target = QTextCursor(self._matches[self._current_index])
        replacement = self.replace_input.text()
        target.beginEditBlock()
        target.insertText(replacement)
        target.endEditBlock()
        self._editor.setTextCursor(target)
        self.document_modified.emit()
        self._collect_matches(move_cursor=True)
        return 1

    def replace_all(self) -> int:
        if self._editor is None or self._read_only or not self._matches:
            return 0

        replacement = self.replace_input.text()
        count = len(self._matches)
        doc: QTextDocument = self._editor.document()
        master = QTextCursor(doc)
        master.beginEditBlock()
        for m in reversed(self._matches):
            cur = QTextCursor(m)
            cur.insertText(replacement)
        master.endEditBlock()

        self.document_modified.emit()
        self._collect_matches(move_cursor=False)
        return count
