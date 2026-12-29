"""Lightweight Stage-2 side-by-side file comparison and selective merge tab."""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor, QTextDocument, QTextFormat
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from md_editor.doc_importer import (
    CODE_EXT_TO_LANG,
    MARKDOWN_EXTENSIONS,
    encoding_display_label,
    read_text_with_meta,
    write_text_with_meta,
)
from md_editor.draft_store import DraftRecord, DraftStore, commit_text_atomic, text_sha256
from md_editor.icons import make_icon
from md_editor.md_codec import DocumentStats, TocEntry, TypographyConfig, compute_stats
from md_editor.raw_editor import RawMarkdownEditor
from md_editor.themes import LIGHT_PALETTE, ThemePalette


@dataclass(frozen=True)
class DiffBlock:
    """One contiguous non-equal hunk between left and right documents."""

    index: int
    tag: str  # "replace" | "delete" | "insert"
    left_start: int
    left_end: int
    right_start: int
    right_end: int


@dataclass
class DiffResult:
    """Complete line + intra-line diff computation between two text buffers."""

    blocks: list[DiffBlock]
    left_line_tags: dict[int, str]
    right_line_tags: dict[int, str]
    left_char_spans: dict[int, list[tuple[int, int]]]
    right_char_spans: dict[int, list[tuple[int, int]]]
    added_lines: int
    deleted_lines: int
    modified_lines: int


def compute_diff(
    left_text: str, right_text: str, ignore_whitespace: bool = False
) -> DiffResult:
    """Compute exact line hunks and intra-line changed character spans via stdlib difflib."""
    left_norm = (left_text or "").replace("\r\n", "\n").replace("\r", "\n")
    right_norm = (right_text or "").replace("\r\n", "\n").replace("\r", "\n")
    left_lines = left_norm.split("\n")
    right_lines = right_norm.split("\n")

    if ignore_whitespace:
        cmp_left = [" ".join(ln.split()) for ln in left_lines]
        cmp_right = [" ".join(ln.split()) for ln in right_lines]
    else:
        cmp_left = left_lines
        cmp_right = right_lines

    matcher = difflib.SequenceMatcher(None, cmp_left, cmp_right, autojunk=False)
    blocks: list[DiffBlock] = []
    left_line_tags: dict[int, str] = {}
    right_line_tags: dict[int, str] = {}
    left_char_spans: dict[int, list[tuple[int, int]]] = {}
    right_char_spans: dict[int, list[tuple[int, int]]] = {}
    added = 0
    deleted = 0
    modified = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        blk = DiffBlock(
            index=len(blocks),
            tag=tag,
            left_start=i1,
            left_end=i2,
            right_start=j1,
            right_end=j2,
        )
        blocks.append(blk)

        if tag == "delete":
            for li in range(i1, i2):
                left_line_tags[li] = "delete"
            deleted += i2 - i1
        elif tag == "insert":
            for rj in range(j1, j2):
                right_line_tags[rj] = "insert"
            added += j2 - j1
        elif tag == "replace":
            l_len = i2 - i1
            r_len = j2 - j1
            paired = min(l_len, r_len)
            for li in range(i1, i2):
                left_line_tags[li] = "replace"
            for rj in range(j1, j2):
                right_line_tags[rj] = "replace"
            modified += paired
            if l_len > paired:
                deleted += l_len - paired
            if r_len > paired:
                added += r_len - paired

            for k in range(paired):
                l_str = left_lines[i1 + k]
                r_str = right_lines[j1 + k]
                if len(l_str) <= 2000 and len(r_str) <= 2000:
                    sm = difflib.SequenceMatcher(None, l_str, r_str, autojunk=False)
                    l_spans: list[tuple[int, int]] = []
                    r_spans: list[tuple[int, int]] = []
                    for c_tag, ci1, ci2, cj1, cj2 in sm.get_opcodes():
                        if c_tag == "equal":
                            continue
                        if ci2 > ci1:
                            l_spans.append((ci1, ci2 - ci1))
                        if cj2 > cj1:
                            r_spans.append((cj1, cj2 - cj1))
                    if l_spans:
                        left_char_spans[i1 + k] = l_spans
                    if r_spans:
                        right_char_spans[j1 + k] = r_spans

    return DiffResult(
        blocks=blocks,
        left_line_tags=left_line_tags,
        right_line_tags=right_line_tags,
        left_char_spans=left_char_spans,
        right_char_spans=right_char_spans,
        added_lines=added,
        deleted_lines=deleted,
        modified_lines=modified,
    )


def apply_block_left_to_right(left_text: str, right_text: str, block: DiffBlock) -> str:
    """Apply a single DiffBlock from left buffer into right buffer preserving newlines."""
    left_lines = (left_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    right_lines = (right_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    merged = (
        right_lines[: block.right_start]
        + left_lines[block.left_start : block.left_end]
        + right_lines[block.right_end :]
    )
    return "\n".join(merged)


def apply_block_right_to_left(left_text: str, right_text: str, block: DiffBlock) -> str:
    """Apply a single DiffBlock from right buffer into left buffer preserving newlines."""
    left_lines = (left_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    right_lines = (right_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    merged = (
        left_lines[: block.left_start]
        + right_lines[block.right_start : block.right_end]
        + left_lines[block.left_end :]
    )
    return "\n".join(merged)


_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_SPACE_CHARS = frozenset((" ", "\t", "\u00a0", "\u3000"))


def tokenize_space_br_units(text: str) -> list[tuple[str, str]]:
    """Split normalized text into atomic ('space'|'br'|'text', slice) tokens."""
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    units: list[tuple[str, str]] = []
    pos = 0
    n = len(norm)
    while pos < n:
        ch = norm[pos]
        if ch == "<":
            m = _BR_TAG_RE.match(norm, pos)
            if m is not None:
                units.append(("br", m.group(0)))
                pos = m.end()
                continue
        if ch == "\n":
            units.append(("br", "\n"))
        elif ch in _SPACE_CHARS:
            units.append(("space", ch))
        else:
            units.append(("text", ch))
        pos += 1
    return units


def _is_space_br_only_units(units: list[tuple[str, str]]) -> bool:
    return all(kind in ("space", "br") for kind, _val in units)


def _strip_space_br_text(text: str) -> str:
    return "".join(val for kind, val in tokenize_space_br_units(text) if kind == "text")


def _merge_space_br_slice(left_slice: str, right_slice: str) -> tuple[str, bool]:
    """Transfer ONLY <space> and <br>/newline changes from right_slice onto left_slice."""
    l_norm = (left_slice or "").replace("\r\n", "\n").replace("\r", "\n")
    r_norm = (right_slice or "").replace("\r\n", "\n").replace("\r", "\n")
    if l_norm == r_norm:
        return l_norm, False

    if len(l_norm) <= 6000 and len(r_norm) <= 6000:
        l_units = tokenize_space_br_units(l_norm)
        r_units = tokenize_space_br_units(r_norm)
        sm = difflib.SequenceMatcher(None, l_units, r_units, autojunk=False)
        out: list[tuple[str, str]] = []
        changed = False
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                out.extend(l_units[i1:i2])
            elif tag == "insert":
                if _is_space_br_only_units(r_units[j1:j2]):
                    out.extend(r_units[j1:j2])
                    changed = True
            elif tag == "delete":
                if _is_space_br_only_units(l_units[i1:i2]):
                    changed = True
                else:
                    out.extend(l_units[i1:i2])
            elif tag == "replace":
                if _is_space_br_only_units(l_units[i1:i2]) and _is_space_br_only_units(r_units[j1:j2]):
                    out.extend(r_units[j1:j2])
                    changed = True
                else:
                    out.extend(l_units[i1:i2])
        merged = "".join(val for _k, val in out)
        return merged, bool(changed and merged != l_norm)

    # Large-slice fallback (>6000 chars): exact text match or line-by-line
    if _strip_space_br_text(l_norm) == _strip_space_br_text(r_norm):
        return r_norm, True
    l_lines = l_norm.split("\n")
    r_lines = r_norm.split("\n")
    if len(l_lines) == len(r_lines):
        any_changed = False
        merged_lines: list[str] = []
        for l_ln, r_ln in zip(l_lines, r_lines):
            m_ln, ln_ch = _merge_space_br_slice(l_ln, r_ln)
            merged_lines.append(m_ln)
            if ln_ch:
                any_changed = True
        merged = "\n".join(merged_lines)
        return merged, bool(any_changed and merged != l_norm)
    return l_norm, False


def apply_block_space_br_right_to_left(
    left_text: str, right_text: str, block: DiffBlock
) -> tuple[str, bool]:
    """Apply ONLY <space> and <br>/blank-line differences from one DiffBlock right -> left."""
    left_lines = (left_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    right_lines = (right_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    l_sub = left_lines[block.left_start : block.left_end]
    r_sub = right_lines[block.right_start : block.right_end]

    if block.tag == "insert":
        if r_sub and all(_strip_space_br_text(ln) == "" for ln in r_sub):
            merged = left_lines[: block.left_start] + r_sub + left_lines[block.left_start :]
            return "\n".join(merged), True
        return "\n".join(left_lines), False

    if block.tag == "delete":
        if l_sub and all(_strip_space_br_text(ln) == "" for ln in l_sub):
            merged = left_lines[: block.left_start] + left_lines[block.left_end :]
            return "\n".join(merged), True
        return "\n".join(left_lines), False

    merged_slice, changed = _merge_space_br_slice("\n".join(l_sub), "\n".join(r_sub))
    if not changed:
        return "\n".join(left_lines), False
    merged = (
        left_lines[: block.left_start]
        + merged_slice.split("\n")
        + left_lines[block.left_end :]
    )
    return "\n".join(merged), True


def classify_block_space_br(left_text: str, right_text: str, block: DiffBlock) -> str:
    """Return 'space_br_only', 'mixed', or 'text_only' for one DiffBlock."""
    _merged, changed = apply_block_space_br_right_to_left(left_text, right_text, block)
    if not changed:
        return "text_only"
    left_lines = (left_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    right_lines = (right_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    l_slice = "\n".join(left_lines[block.left_start : block.left_end])
    r_slice = "\n".join(right_lines[block.right_start : block.right_end])
    if _strip_space_br_text(l_slice) == _strip_space_br_text(r_slice):
        return "space_br_only"
    return "mixed"


def apply_all_space_br_right_to_left(left_text: str, right_text: str) -> tuple[str, int]:
    """Apply all eligible <space> and <br> changes across the document right -> left."""
    cur_left = (left_text or "").replace("\r\n", "\n").replace("\r", "\n")
    r_norm = (right_text or "").replace("\r\n", "\n").replace("\r", "\n")
    res = compute_diff(cur_left, r_norm, ignore_whitespace=False)
    applied_count = 0
    for blk in reversed(res.blocks):
        new_left, changed = apply_block_space_br_right_to_left(cur_left, r_norm, blk)
        if changed:
            cur_left = new_left
            applied_count += 1
    return cur_left, applied_count


def _syntax_for_path(path: Optional[Path], fallback_path: Optional[Path] = None) -> str:
    cand = path or fallback_path
    if cand is None:
        return "plain"
    ext = cand.suffix.lower()
    if ext in CODE_EXT_TO_LANG:
        return CODE_EXT_TO_LANG[ext]
    if ext in MARKDOWN_EXTENSIONS:
        return "markdown"
    return "plain"


def _diff_colors(palette: ThemePalette) -> dict[str, str]:
    if palette.name == "dark":
        return {
            "del_line": "#4C1D24",
            "del_active": "#7F1D1D",
            "ins_line": "#173B2A",
            "ins_active": "#14532D",
            "rep_line": "#3D2E14",
            "rep_active": "#614517",
            "char_del": "#991B1B",
            "char_ins": "#166534",
            "char_rep": "#92400E",
        }
    if palette.name == "sepia":
        return {
            "del_line": "#FDE2E1",
            "del_active": "#FCA5A5",
            "ins_line": "#DCFCE7",
            "ins_active": "#86EFAC",
            "rep_line": "#FEF3C7",
            "rep_active": "#FDE68A",
            "char_del": "#FCA5A5",
            "char_ins": "#86EFAC",
            "char_rep": "#FCD34D",
        }
    return {
        "del_line": "#FEE2E2",
        "del_active": "#FECACA",
        "ins_line": "#DCFCE7",
        "ins_active": "#BBF7D0",
        "rep_line": "#FEF3C7",
        "rep_active": "#FDE68A",
        "char_del": "#FCA5A5",
        "char_ins": "#86EFAC",
        "char_rep": "#FCD34D",
    }


def _build_side_extra_selections(
    doc: QTextDocument,
    line_tags: dict[int, str],
    char_spans: dict[int, list[tuple[int, int]]],
    active_range: Optional[tuple[int, int]],
    colors: dict[str, str],
) -> list[QTextEdit.ExtraSelection]:
    selections: list[QTextEdit.ExtraSelection] = []
    block_count = doc.blockCount()

    for line_idx, tag in line_tags.items():
        if not (0 <= line_idx < block_count):
            continue
        blk = doc.findBlockByNumber(line_idx)
        if not blk.isValid():
            continue
        is_active = bool(active_range and active_range[0] <= line_idx < active_range[1])
        if tag == "delete":
            bg = colors["del_active"] if is_active else colors["del_line"]
        elif tag == "insert":
            bg = colors["ins_active"] if is_active else colors["ins_line"]
        else:
            bg = colors["rep_active"] if is_active else colors["rep_line"]
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(bg))
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        cur = QTextCursor(blk)
        cur.clearSelection()
        sel.cursor = cur
        selections.append(sel)

    for line_idx, spans in char_spans.items():
        if not (0 <= line_idx < block_count):
            continue
        blk = doc.findBlockByNumber(line_idx)
        if not blk.isValid():
            continue
        base_pos = blk.position()
        blk_len = len(blk.text())
        tag = line_tags.get(line_idx, "replace")
        char_bg = colors["char_del"] if tag == "delete" else (colors["char_ins"] if tag == "insert" else colors["char_rep"])
        for col_start, length in spans:
            if col_start >= blk_len or length <= 0:
                continue
            clipped_end = min(blk_len, col_start + length)
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor(char_bg))
            cur = QTextCursor(doc)
            cur.setPosition(base_pos + col_start)
            cur.setPosition(base_pos + clipped_end, QTextCursor.MoveMode.KeepAnchor)
            sel.cursor = cur
            selections.append(sel)

    return selections


class _FocusSideWatcher(QObject):
    def __init__(self, tab: "CompareTab", side: str) -> None:
        super().__init__(tab)
        self._tab = tab
        self._side = side

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self._tab._on_side_focused(self._side)
        return False


class CompareTab(QWidget):
    """Side-by-side file/buffer comparison tab with hunk navigation and selective merge."""

    is_compare_tab: bool = True
    is_pdf_tab: bool = False

    dirty_changed = Signal(bool)
    content_changed = Signal()
    zoom_step_requested = Signal(int)
    status_message = Signal(str)
    file_saved = Signal(str)
    original_committed = Signal(str, str)

    def __init__(
        self,
        palette: ThemePalette = LIGHT_PALETTE,
        typo: Optional[TypographyConfig] = None,
        draft_store: Optional[DraftStore] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._palette: ThemePalette = palette
        self._typo: TypographyConfig = typo or TypographyConfig()
        self.draft_store: Optional[DraftStore] = draft_store

        # Shared duck-typed tab metadata expected by MainWindow
        self.file_path: Optional[Path] = None
        self.suggested_save_path: Optional[Path] = None
        self.display_name_override: Optional[str] = None
        self.default_save_dir_getter: Optional[Callable[[], Optional[Path]]] = None
        self.is_sample: bool = False
        self.code_language: str = ""
        self.mode: str = "compare"

        self.left_path: Optional[Path] = None
        self.right_path: Optional[Path] = None
        self.left_label: str = "왼쪽 문서"
        self.right_label: str = "오른쪽 문서"
        self.left_encoding: str = "utf-8"
        self.right_encoding: str = "utf-8"
        self.left_eol: str = "\n"
        self.right_eol: str = "\n"
        self.left_read_only: bool = False
        self.right_read_only: bool = False
        self.left_dirty: bool = False
        self.right_dirty: bool = False

        self.draft_review_mode: bool = False
        self.left_staged_dirty: bool = False
        self._base_original_text: str = ""
        self._base_original_sha256: str = ""
        self._staged_undo_stack: list[str] = []
        self._space_br_applied_count: int = 0
        self._block_space_br_kinds: list[str] = []
        self._draft_saved_on_disk: bool = False

        self._last_focused_side: str = "right"
        self._suppress_change_signals: bool = False
        self._syncing_scroll: bool = False
        self._diff_result: DiffResult = DiffResult([], {}, {}, {}, {}, 0, 0, 0)
        self._current_diff_idx: int = -1

        self._recompute_timer = QTimer(self)
        self._recompute_timer.setSingleShot(True)
        self._recompute_timer.setInterval(160)
        self._recompute_timer.timeout.connect(self.recompute_diff)

        self._draft_save_timer = QTimer(self)
        self._draft_save_timer.setSingleShot(True)
        self._draft_save_timer.setInterval(600)
        self._draft_save_timer.timeout.connect(lambda: self.flush_draft_to_storage(quiet=True))

        self._setup_ui()
        self.apply_theme_and_typography(palette=self._palette, typo=self._typo)

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top compare action bar
        toolbar = QFrame()
        toolbar.setObjectName("CompareToolBar")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(8, 5, 8, 5)
        tb_layout.setSpacing(5)

        self.compare_badge = QLabel("비교")
        self.compare_badge.setObjectName("CompareBadge")
        tb_layout.addWidget(self.compare_badge)

        self.summary_label = QLabel("동일한 내용")
        self.summary_label.setObjectName("CompareSummaryLabel")
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        tb_layout.addWidget(self.summary_label)
        tb_layout.addSpacing(4)

        self.btn_prev_diff = QPushButton("이전")
        self.btn_prev_diff.setObjectName("CompareActionBtn")
        self.btn_prev_diff.setIconSize(QSize(13, 13))
        self.btn_prev_diff.setToolTip("이전 차이 블록으로 이동 (Alt+Up)")
        self.btn_prev_diff.clicked.connect(lambda: self.navigate_diff(-1))
        tb_layout.addWidget(self.btn_prev_diff)

        self.block_index_label = QLabel("0 / 0")
        self.block_index_label.setObjectName("CompareIndexLabel")
        self.block_index_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tb_layout.addWidget(self.block_index_label)

        self.btn_next_diff = QPushButton("다음")
        self.btn_next_diff.setObjectName("CompareActionBtn")
        self.btn_next_diff.setIconSize(QSize(13, 13))
        self.btn_next_diff.setToolTip("다음 차이 블록으로 이동 (Alt+Down)")
        self.btn_next_diff.clicked.connect(lambda: self.navigate_diff(1))
        tb_layout.addWidget(self.btn_next_diff)

        tb_layout.addSpacing(4)

        self.btn_copy_l2r = QPushButton("→ 오른쪽 반영")
        self.btn_copy_l2r.setObjectName("CompareMergeBtn")
        self.btn_copy_l2r.setToolTip("선택된 차이 블록을 왼쪽 → 오른쪽으로 반영")
        self.btn_copy_l2r.clicked.connect(self.copy_current_left_to_right)
        tb_layout.addWidget(self.btn_copy_l2r)

        self.btn_copy_r2l = QPushButton("← 왼쪽 반영")
        self.btn_copy_r2l.setObjectName("CompareMergeBtn")
        self.btn_copy_r2l.setToolTip("선택된 차이 블록을 오른쪽 → 왼쪽으로 반영")
        self.btn_copy_r2l.clicked.connect(self.copy_current_right_to_left)
        tb_layout.addWidget(self.btn_copy_r2l)

        self.btn_apply_space_br = QPushButton("← 공백·<br> 반영")
        self.btn_apply_space_br.setObjectName("CompareSpaceBrBtn")
        self.btn_apply_space_br.setToolTip("텍스트는 제외하고 공백(space)·줄바꿈(br) 차이만 원문에 반영")
        self.btn_apply_space_br.clicked.connect(self.apply_current_space_br_to_original)
        self.btn_apply_space_br.setVisible(False)
        tb_layout.addWidget(self.btn_apply_space_br)

        self.btn_apply_all_space_br = QPushButton("← 공백·<br> 전체")
        self.btn_apply_all_space_br.setObjectName("CompareActionBtn")
        self.btn_apply_all_space_br.setToolTip("문서 전체의 공백(space)·줄바꿈(br) 차이만 일괄 반영 (텍스트 제외)")
        self.btn_apply_all_space_br.clicked.connect(self.apply_all_space_br_to_original)
        self.btn_apply_all_space_br.setVisible(False)
        tb_layout.addWidget(self.btn_apply_all_space_br)

        self.btn_commit_original = QPushButton("완료 · 원문 저장")
        self.btn_commit_original.setObjectName("CompareCommitBtn")
        self.btn_commit_original.setToolTip("최종 완료 시에만 실제 디스크 원문 파일을 업데이트합니다")
        self.btn_commit_original.clicked.connect(self.commit_to_original)
        self.btn_commit_original.setVisible(False)
        tb_layout.addWidget(self.btn_commit_original)

        tb_layout.addStretch(1)

        self.chk_ignore_ws = QCheckBox("공백 무시")
        self.chk_ignore_ws.setToolTip("들여쓰기·연속 공백 차이를 무시하고 비교")
        self.chk_ignore_ws.toggled.connect(lambda _c: self.recompute_diff())
        tb_layout.addWidget(self.chk_ignore_ws)

        self.chk_sync_scroll = QCheckBox("동기화")
        self.chk_sync_scroll.setChecked(True)
        self.chk_sync_scroll.setToolTip("좌우 창 스크롤을 함께 이동")
        tb_layout.addWidget(self.chk_sync_scroll)

        self.btn_swap = QPushButton("좌우 바꾸기")
        self.btn_swap.setObjectName("CompareActionBtn")
        self.btn_swap.setIconSize(QSize(13, 13))
        self.btn_swap.setToolTip("왼쪽과 오른쪽 문서를 서로 맞바꿉니다")
        self.btn_swap.clicked.connect(self.swap_sides)
        tb_layout.addWidget(self.btn_swap)

        self.btn_reload = QPushButton("새로고침")
        self.btn_reload.setObjectName("CompareActionBtn")
        self.btn_reload.setIconSize(QSize(13, 13))
        self.btn_reload.setToolTip("디스크에 저장된 파일 내용을 다시 불러옵니다")
        self.btn_reload.clicked.connect(self.reload_from_disk)
        tb_layout.addWidget(self.btn_reload)

        root.addWidget(toolbar)

        # Side-by-side editors splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        self.left_pane = QWidget()
        l_lay = QVBoxLayout(self.left_pane)
        l_lay.setContentsMargins(0, 0, 0, 0)
        l_lay.setSpacing(0)
        l_hdr = QFrame()
        l_hdr.setObjectName("ComparePaneHeader")
        l_hlay = QHBoxLayout(l_hdr)
        l_hlay.setContentsMargins(8, 4, 8, 4)
        l_hlay.setSpacing(6)
        l_tag = QLabel("왼쪽")
        l_tag.setObjectName("CompareSideTag")
        self.left_side_tag = l_tag
        self.left_name_label = QLabel("왼쪽 문서")
        self.left_name_label.setObjectName("ComparePaneName")
        self.left_name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.left_enc_label = QLabel("UTF-8")
        self.left_enc_label.setObjectName("CompareEncTag")
        self.btn_pick_left = QToolButton()
        self.btn_pick_left.setObjectName("CompareMiniBtn")
        self.btn_pick_left.setText("파일...")
        self.btn_pick_left.setToolTip("왼쪽 창에 비교할 파일 선택")
        self.btn_pick_left.clicked.connect(lambda: self._pick_side_file("left"))
        self.btn_undo_staged = QToolButton()
        self.btn_undo_staged.setObjectName("CompareMiniBtn")
        self.btn_undo_staged.setText("되돌리기")
        self.btn_undo_staged.setToolTip("원문에 적용한 마지막 공백·br 반영 실행 취소 (Ctrl+Z)")
        self.btn_undo_staged.clicked.connect(self.undo_staged_original)
        self.btn_undo_staged.setVisible(False)
        self.btn_save_left = QToolButton()
        self.btn_save_left.setObjectName("CompareMiniBtn")
        self.btn_save_left.setText("저장")
        self.btn_save_left.setToolTip("왼쪽 파일 저장")
        self.btn_save_left.clicked.connect(lambda: self.save_side("left"))
        l_hlay.addWidget(l_tag)
        l_hlay.addWidget(self.left_name_label, 1)
        l_hlay.addWidget(self.left_enc_label)
        l_hlay.addWidget(self.btn_undo_staged)
        l_hlay.addWidget(self.btn_pick_left)
        l_hlay.addWidget(self.btn_save_left)
        l_lay.addWidget(l_hdr)

        self.left_editor = RawMarkdownEditor()
        self.left_editor.setLineWrapMode(RawMarkdownEditor.LineWrapMode.NoWrap)
        l_lay.addWidget(self.left_editor, 1)

        self.right_pane = QWidget()
        r_lay = QVBoxLayout(self.right_pane)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.setSpacing(0)
        r_hdr = QFrame()
        r_hdr.setObjectName("ComparePaneHeader")
        r_hlay = QHBoxLayout(r_hdr)
        r_hlay.setContentsMargins(8, 4, 8, 4)
        r_hlay.setSpacing(6)
        r_tag = QLabel("오른쪽")
        r_tag.setObjectName("CompareSideTag")
        self.right_side_tag = r_tag
        self.right_name_label = QLabel("오른쪽 문서")
        self.right_name_label.setObjectName("ComparePaneName")
        self.right_name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.draft_status_label = QLabel("SSD 임시저장")
        self.draft_status_label.setObjectName("CompareDraftPill")
        self.draft_status_label.setVisible(False)
        self.right_enc_label = QLabel("UTF-8")
        self.right_enc_label.setObjectName("CompareEncTag")
        self.btn_pick_right = QToolButton()
        self.btn_pick_right.setObjectName("CompareMiniBtn")
        self.btn_pick_right.setText("파일...")
        self.btn_pick_right.setToolTip("오른쪽 창에 비교할 파일 선택")
        self.btn_pick_right.clicked.connect(lambda: self._pick_side_file("right"))
        self.btn_discard_draft = QToolButton()
        self.btn_discard_draft.setObjectName("CompareMiniBtn")
        self.btn_discard_draft.setText("임시본 폐기")
        self.btn_discard_draft.setToolTip("SSD 임시저장본을 삭제하고 원문 상태로 되돌립니다")
        self.btn_discard_draft.clicked.connect(lambda: self.discard_draft(confirm=True))
        self.btn_discard_draft.setVisible(False)
        self.btn_save_right = QToolButton()
        self.btn_save_right.setObjectName("CompareMiniBtn")
        self.btn_save_right.setText("저장")
        self.btn_save_right.setToolTip("오른쪽 파일 저장")
        self.btn_save_right.clicked.connect(lambda: self.save_side("right"))
        r_hlay.addWidget(r_tag)
        r_hlay.addWidget(self.right_name_label, 1)
        r_hlay.addWidget(self.draft_status_label)
        r_hlay.addWidget(self.right_enc_label)
        r_hlay.addWidget(self.btn_discard_draft)
        r_hlay.addWidget(self.btn_pick_right)
        r_hlay.addWidget(self.btn_save_right)
        r_lay.addWidget(r_hdr)

        self.right_editor = RawMarkdownEditor()
        self.right_editor.setLineWrapMode(RawMarkdownEditor.LineWrapMode.NoWrap)
        r_lay.addWidget(self.right_editor, 1)

        self.splitter.addWidget(self.left_pane)
        self.splitter.addWidget(self.right_pane)
        self.splitter.setSizes([500, 500])
        root.addWidget(self.splitter, 1)

        self._left_focus_watcher = _FocusSideWatcher(self, "left")
        self._right_focus_watcher = _FocusSideWatcher(self, "right")
        self.left_editor.installEventFilter(self._left_focus_watcher)
        self.right_editor.installEventFilter(self._right_focus_watcher)

        self.left_editor.textChanged.connect(lambda: self._on_editor_text_changed("left"))
        self.right_editor.textChanged.connect(lambda: self._on_editor_text_changed("right"))
        self.left_editor.cursorPositionChanged.connect(lambda: self._on_cursor_moved("left"))
        self.right_editor.cursorPositionChanged.connect(lambda: self._on_cursor_moved("right"))
        self.left_editor.zoom_step_requested.connect(self.zoom_step_requested)
        self.right_editor.zoom_step_requested.connect(self.zoom_step_requested)

        self.left_editor.verticalScrollBar().valueChanged.connect(
            lambda v: self._on_vertical_scrolled("left", v)
        )
        self.right_editor.verticalScrollBar().valueChanged.connect(
            lambda v: self._on_vertical_scrolled("right", v)
        )
        self.left_editor.horizontalScrollBar().valueChanged.connect(
            lambda v: self._on_horizontal_scrolled("left", v)
        )
        self.right_editor.horizontalScrollBar().valueChanged.connect(
            lambda v: self._on_horizontal_scrolled("right", v)
        )

        sc_prev = QShortcut(QKeySequence("Alt+Up"), self)
        sc_prev.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_prev.activated.connect(lambda: self.navigate_diff(-1))
        sc_next = QShortcut(QKeySequence("Alt+Down"), self)
        sc_next.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_next.activated.connect(lambda: self.navigate_diff(1))

        sc_left_undo = QShortcut(QKeySequence.StandardKey.Undo, self.left_editor)
        sc_left_undo.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc_left_undo.activated.connect(self._on_left_undo_shortcut)

    def _on_left_undo_shortcut(self) -> None:
        if self.draft_review_mode:
            self.undo_staged_original()

    # ------------------------------------------------------------------
    # Tab Protocol Properties & Compatibility Helpers
    # ------------------------------------------------------------------

    @property
    def is_dirty(self) -> bool:
        return bool(self.left_dirty or self.right_dirty or self.left_staged_dirty)

    def set_dirty(self, dirty: bool) -> None:
        flag = bool(dirty)
        prev = self.is_dirty
        if not flag:
            self.left_dirty = False
            self.right_dirty = False
            self.left_staged_dirty = False
        else:
            if not self.right_read_only and (self._last_focused_side == "right" or self.left_read_only):
                self.right_dirty = True
            elif not self.left_read_only:
                self.left_dirty = True
        self._sync_pane_headers()
        if self.is_dirty != prev:
            self.dirty_changed.emit(self.is_dirty)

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

    @staticmethod
    def check_external_change() -> Optional[str]:
        return None

    @staticmethod
    def record_disk_signature() -> None:
        return

    @staticmethod
    def dismiss_external_change() -> None:
        return

    def active_editor(self) -> RawMarkdownEditor:
        return self.left_editor if self._last_focused_side == "left" else self.right_editor

    def effective_base_dir(self) -> Optional[str]:
        target = self.right_path or self.left_path
        return str(target.parent) if target is not None else None

    def current_markdown(self) -> str:
        return self.active_editor().toPlainText()

    def exportable_markdown(self) -> str:
        return self.active_editor().toPlainText()

    def current_plain_text(self) -> str:
        return self.active_editor().toPlainText()

    def _side_short_name(self, side: str) -> str:
        path = self.left_path if side == "left" else self.right_path
        label = self.left_label if side == "left" else self.right_label
        if label:
            return label
        if path is not None:
            return path.name
        return "왼쪽" if side == "left" else "오른쪽"

    def display_title(self) -> str:
        if self.display_name_override:
            return self.display_name_override
        if self.draft_review_mode:
            base = self.left_path.name if self.left_path else self._side_short_name("left")
            return f"[원문·수정본] {base}"
        return f"[비교] {self._side_short_name('left')} ↔ {self._side_short_name('right')}"

    def tab_label(self) -> str:
        prefix = "● " if self.is_dirty else ""
        return f"{prefix}{self.display_title()}"

    def tooltip_text(self) -> str:
        l_desc = str(self.left_path) if self.left_path else self._side_short_name("left")
        r_desc = str(self.right_path) if self.right_path else self._side_short_name("right")
        if self.draft_review_mode:
            return (
                f"원문 ↔ 수정본 비교 (완료 전까지 원문 비접촉)\n"
                f"원문(읽기전용): {l_desc}\n"
                f"수정본: SSD 임시저장 관리"
            )
        return f"파일 비교 탭\n왼쪽: {l_desc}\n오른쪽: {r_desc}"

    # ------------------------------------------------------------------
    # Loading Sides, Theme & Sync
    # ------------------------------------------------------------------

    def load_sides(
        self,
        left_text: str,
        right_text: str,
        left_path: Optional[Path] = None,
        right_path: Optional[Path] = None,
        left_label: str = "",
        right_label: str = "",
        left_encoding: str = "utf-8",
        right_encoding: str = "utf-8",
        left_eol: str = "\n",
        right_eol: str = "\n",
        left_read_only: bool = False,
        right_read_only: bool = False,
        left_dirty: bool = False,
        right_dirty: bool = False,
        ignore_whitespace: bool = False,
        draft_review_mode: bool = False,
        base_original_text: Optional[str] = None,
        left_staged_dirty: bool = False,
        space_br_applied_count: int = 0,
    ) -> None:
        self._draft_save_timer.stop()
        self.left_path = left_path.resolve() if left_path is not None else None
        self.right_path = right_path.resolve() if right_path is not None else None
        self.draft_review_mode = bool(draft_review_mode)
        if self.draft_review_mode:
            left_read_only = True
        self.left_label = left_label or (self.left_path.name if self.left_path else "왼쪽 문서")
        self.right_label = right_label or (self.right_path.name if self.right_path else "오른쪽 문서")
        self.left_encoding = (left_encoding or "utf-8").lower()
        self.right_encoding = (right_encoding or "utf-8").lower()
        self.left_eol = "\r\n" if left_eol == "\r\n" else "\n"
        self.right_eol = "\r\n" if right_eol == "\r\n" else "\n"
        self.left_read_only = bool(left_read_only)
        self.right_read_only = bool(right_read_only)

        l_norm = (left_text or "").replace("\r\n", "\n").replace("\r", "\n")
        r_norm = (right_text or "").replace("\r\n", "\n").replace("\r", "\n")
        base_norm = (
            (base_original_text or "").replace("\r\n", "\n").replace("\r", "\n")
            if base_original_text is not None
            else l_norm
        )
        self._base_original_text = base_norm
        self._base_original_sha256 = text_sha256(base_norm)
        self._staged_undo_stack.clear()
        self._space_br_applied_count = int(space_br_applied_count or 0)
        self._draft_saved_on_disk = bool(
            self.draft_review_mode
            and self.draft_store is not None
            and self.left_path is not None
            and self.draft_store.has_draft(self.left_path)
        )

        self._suppress_change_signals = True
        try:
            self.chk_ignore_ws.blockSignals(True)
            self.chk_ignore_ws.setChecked(False if self.draft_review_mode else bool(ignore_whitespace))
            self.chk_ignore_ws.blockSignals(False)

            self.left_editor.set_syntax_language(_syntax_for_path(self.left_path, self.right_path))
            self.right_editor.set_syntax_language(_syntax_for_path(self.right_path, self.left_path))
            self.left_editor.setPlainText(l_norm)
            self.right_editor.setPlainText(r_norm)
            self.left_editor.document().clearUndoRedoStacks()
            self.right_editor.document().clearUndoRedoStacks()
            self.left_editor.setReadOnly(self.left_read_only)
            self.right_editor.setReadOnly(self.right_read_only)
            self.left_editor.moveCursor(QTextCursor.MoveOperation.Start)
            self.right_editor.moveCursor(QTextCursor.MoveOperation.Start)
            self.left_editor.verticalScrollBar().setValue(0)
            self.right_editor.verticalScrollBar().setValue(0)
        finally:
            self._suppress_change_signals = False

        if self.draft_review_mode:
            self.left_dirty = False
            self.left_staged_dirty = bool(left_staged_dirty or (l_norm != base_norm))
            self.right_dirty = bool(right_dirty or (r_norm != base_norm))
        else:
            self.left_dirty = bool(left_dirty) and not self.left_read_only
            self.left_staged_dirty = False
            self.right_dirty = bool(right_dirty) and not self.right_read_only
        if self.right_read_only and not self.left_read_only:
            self._last_focused_side = "left"
        else:
            self._last_focused_side = "right"

        self._sync_draft_mode_chrome()
        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=True)
        self.dirty_changed.emit(self.is_dirty)

    def _sync_draft_mode_chrome(self) -> None:
        is_dm = bool(self.draft_review_mode)
        self.compare_badge.setText("원문·수정본" if is_dm else "비교")
        self.compare_badge.setProperty("draftMode", "true" if is_dm else "false")
        st = self.compare_badge.style()
        if st is not None:
            st.unpolish(self.compare_badge)
            st.polish(self.compare_badge)

        self.left_side_tag.setText("원문" if is_dm else "왼쪽")
        self.right_side_tag.setText("수정본" if is_dm else "오른쪽")

        self.btn_apply_space_br.setVisible(is_dm)
        self.btn_apply_all_space_br.setVisible(is_dm)
        self.btn_commit_original.setVisible(is_dm)
        self.btn_undo_staged.setVisible(is_dm)
        self.draft_status_label.setVisible(is_dm)
        self.btn_discard_draft.setVisible(is_dm)

        self.btn_copy_r2l.setVisible(not is_dm)
        self.btn_swap.setVisible(not is_dm)
        self.chk_ignore_ws.setVisible(not is_dm)
        self.btn_pick_left.setVisible(not is_dm)
        self.btn_pick_right.setVisible(not is_dm)
        self.btn_save_left.setVisible(not is_dm)

        if is_dm:
            self.btn_copy_l2r.setText("→ 되돌리기")
            self.btn_copy_l2r.setToolTip("선택된 차이 블록의 수정본 내용을 원문 기준으로 되돌립니다")
            self.btn_save_right.setText("임시저장")
            self.btn_save_right.setToolTip("수정본을 SSD 임시저장소에 저장 (원문 파일은 변경하지 않음)")
            self.btn_reload.setToolTip("디스크 원문 파일을 다시 불러옵니다 (수정본은 유지)")
        else:
            self.btn_copy_l2r.setText("→ 오른쪽 반영")
            self.btn_copy_l2r.setToolTip("선택된 차이 블록을 왼쪽 → 오른쪽으로 반영")
            self.btn_save_right.setText("저장")
            self.btn_save_right.setToolTip("오른쪽 파일 저장")
            self.btn_reload.setToolTip("디스크에 저장된 파일 내용을 다시 불러옵니다")

    def _sync_pane_headers(self) -> None:
        if self.draft_review_mode:
            l_dot = "● " if self.left_staged_dirty else ""
            r_dot = "● " if self.right_dirty else ""
            l_ro = " [읽기전용 · 공백·<br> 반영대기]" if self.left_staged_dirty else " [읽기전용]"
            r_ro = ""
        else:
            l_dot = "● " if self.left_dirty else ""
            r_dot = "● " if self.right_dirty else ""
            l_ro = " [읽기전용]" if self.left_read_only else ""
            r_ro = " [읽기전용]" if self.right_read_only else ""

        self.left_name_label.setText(f"{l_dot}{self.left_label}{l_ro}")
        self.left_name_label.setToolTip(str(self.left_path) if self.left_path else self.left_label)
        self.right_name_label.setText(f"{r_dot}{self.right_label}{r_ro}")
        self.right_name_label.setToolTip(str(self.right_path) if self.right_path else self.right_label)

        self.left_enc_label.setText(encoding_display_label(self.left_encoding))
        self.right_enc_label.setText(encoding_display_label(self.right_encoding))

        if self.draft_review_mode:
            self.btn_save_left.setEnabled(False)
            self.btn_save_right.setEnabled(
                bool(self.left_path is not None and (self.right_dirty or self.left_staged_dirty))
            )
            if self._draft_save_timer.isActive():
                self.draft_status_label.setText("임시저장 중...")
            elif self._draft_saved_on_disk:
                self.draft_status_label.setText("SSD 임시저장됨")
            else:
                self.draft_status_label.setText("원문과 동일")
            if self.draft_store is not None and self.left_path is not None:
                dp, _sp, _mp = self.draft_store.paths_for(self.left_path)
                self.draft_status_label.setToolTip(f"SSD 임시저장 파일 (원문 비접촉):\n{dp}")
        else:
            self.btn_save_left.setEnabled((not self.left_read_only) and (self.left_dirty or self.left_path is None))
            self.btn_save_right.setEnabled((not self.right_read_only) and (self.right_dirty or self.right_path is None))
        self.btn_reload.setEnabled(bool(self.left_path or self.right_path))

    def _on_side_focused(self, side: str) -> None:
        self._last_focused_side = side

    def _on_editor_text_changed(self, side: str) -> None:
        if self._suppress_change_signals:
            return
        was_dirty = self.is_dirty
        if side == "left":
            if self.draft_review_mode:
                self.left_staged_dirty = (
                    self.left_editor.toPlainText() != self._base_original_text
                )
            else:
                self.left_dirty = True
        else:
            if self.draft_review_mode:
                self.right_dirty = (
                    self.right_editor.toPlainText() != self._base_original_text
                )
                self._schedule_draft_save()
            else:
                self.right_dirty = True
        self._sync_pane_headers()
        self._recompute_timer.start()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()

    def _on_cursor_moved(self, side: str) -> None:
        if self._suppress_change_signals or not self._diff_result.blocks:
            return
        line_num = (
            self.left_editor.textCursor().blockNumber()
            if side == "left"
            else self.right_editor.textCursor().blockNumber()
        )
        matched = -1
        for idx, b in enumerate(self._diff_result.blocks):
            if side == "left":
                end = max(b.left_end, b.left_start + 1)
                if b.left_start <= line_num < end:
                    matched = idx
                    break
            else:
                end = max(b.right_end, b.right_start + 1)
                if b.right_start <= line_num < end:
                    matched = idx
                    break
        if matched >= 0 and matched != self._current_diff_idx:
            self._current_diff_idx = matched
            self._apply_diff_highlights()
            self._sync_toolbar_diff_state()

    def _on_vertical_scrolled(self, src_side: str, value: int) -> None:
        if self._syncing_scroll or not self.chk_sync_scroll.isChecked():
            return
        src_sb = self.left_editor.verticalScrollBar() if src_side == "left" else self.right_editor.verticalScrollBar()
        dst_sb = self.right_editor.verticalScrollBar() if src_side == "left" else self.left_editor.verticalScrollBar()
        src_max = src_sb.maximum()
        dst_max = dst_sb.maximum()
        if src_max <= 0 or dst_max <= 0:
            return
        self._syncing_scroll = True
        try:
            dst_sb.setValue(round((value / src_max) * dst_max))
        finally:
            self._syncing_scroll = False

    def _on_horizontal_scrolled(self, src_side: str, value: int) -> None:
        if self._syncing_scroll or not self.chk_sync_scroll.isChecked():
            return
        dst_sb = (
            self.right_editor.horizontalScrollBar()
            if src_side == "left"
            else self.left_editor.horizontalScrollBar()
        )
        self._syncing_scroll = True
        try:
            dst_sb.setValue(min(value, dst_sb.maximum()))
        finally:
            self._syncing_scroll = False

    # ------------------------------------------------------------------
    # Diff Calculation, Navigation & Selective Merge
    # ------------------------------------------------------------------

    def recompute_diff(self, jump_to_first: bool = False) -> None:
        self._recompute_timer.stop()
        ignore_ws = False if self.draft_review_mode else self.chk_ignore_ws.isChecked()
        l_txt = self.left_editor.toPlainText()
        r_txt = self.right_editor.toPlainText()
        res = compute_diff(l_txt, r_txt, ignore_whitespace=ignore_ws)
        self._diff_result = res
        if self.draft_review_mode:
            self._block_space_br_kinds = [
                classify_block_space_br(l_txt, r_txt, blk) for blk in res.blocks
            ]
        else:
            self._block_space_br_kinds = []

        total = len(res.blocks)
        if total == 0:
            self._current_diff_idx = -1
        elif jump_to_first or self._current_diff_idx < 0:
            self._current_diff_idx = 0
        elif self._current_diff_idx >= total:
            self._current_diff_idx = total - 1

        self._apply_diff_highlights()
        self._sync_toolbar_diff_state()
        if jump_to_first and total > 0:
            self.jump_to_diff_index(0)

    def _apply_diff_highlights(self) -> None:
        colors = _diff_colors(self._palette)
        l_active: Optional[tuple[int, int]] = None
        r_active: Optional[tuple[int, int]] = None
        if 0 <= self._current_diff_idx < len(self._diff_result.blocks):
            b = self._diff_result.blocks[self._current_diff_idx]
            l_active = (b.left_start, max(b.left_end, b.left_start + 1))
            r_active = (b.right_start, max(b.right_end, b.right_start + 1))

        l_sels = _build_side_extra_selections(
            self.left_editor.document(),
            self._diff_result.left_line_tags,
            self._diff_result.left_char_spans,
            l_active,
            colors,
        )
        r_sels = _build_side_extra_selections(
            self.right_editor.document(),
            self._diff_result.right_line_tags,
            self._diff_result.right_char_spans,
            r_active,
            colors,
        )
        self.left_editor.set_diff_extra_selections(l_sels)
        self.right_editor.set_diff_extra_selections(r_sels)

    def _sync_toolbar_diff_state(self) -> None:
        res = self._diff_result
        total = len(res.blocks)
        if total == 0:
            self.summary_label.setText("원문과 동일 (차이 없음)" if self.draft_review_mode else "동일한 내용 (차이 없음)")
            self.block_index_label.setText("0 / 0")
            self.btn_prev_diff.setEnabled(False)
            self.btn_next_diff.setEnabled(False)
            self.btn_copy_l2r.setEnabled(False)
            self.btn_copy_r2l.setEnabled(False)
        else:
            cur_num = self._current_diff_idx + 1 if 0 <= self._current_diff_idx < total else 1
            self.block_index_label.setText(f"{cur_num} / {total}")
            self.btn_prev_diff.setEnabled(total > 1 or self._current_diff_idx != 0)
            self.btn_next_diff.setEnabled(total > 1 or self._current_diff_idx != 0)
            self.btn_copy_l2r.setEnabled(not self.right_read_only)
            self.btn_copy_r2l.setEnabled(not self.left_read_only)
            if self.draft_review_mode:
                applicable = sum(
                    1 for k in self._block_space_br_kinds if k in ("space_br_only", "mixed")
                )
                self.summary_label.setText(f"차이 {total} (공백·<br> {applicable})")
            else:
                self.summary_label.setText(
                    f"차이 {total}개  (+{res.added_lines} / -{res.deleted_lines} / ~{res.modified_lines}줄)"
                )

        if self.draft_review_mode:
            cur_idx = self._current_diff_idx
            kind = (
                self._block_space_br_kinds[cur_idx]
                if 0 <= cur_idx < len(self._block_space_br_kinds)
                else "text_only"
            )
            applicable_all = sum(
                1 for k in self._block_space_br_kinds if k in ("space_br_only", "mixed")
            )
            self.btn_apply_space_br.setEnabled(
                total > 0 and kind in ("space_br_only", "mixed")
            )
            if kind == "space_br_only":
                self.btn_apply_space_br.setToolTip(
                    "현재 블록의 공백(space)·줄바꿈(br) 변경을 원문에 반영합니다"
                )
            elif kind == "mixed":
                self.btn_apply_space_br.setToolTip(
                    "텍스트 변경은 제외하고 공백(space)·줄바꿈(br)만 원문에 반영합니다"
                )
            else:
                self.btn_apply_space_br.setToolTip(
                    "선택된 블록은 텍스트 변경만 있어 공백·br 반영이 차단됩니다"
                )
            self.btn_apply_all_space_br.setEnabled(applicable_all > 0)
            self.btn_undo_staged.setEnabled(bool(self._staged_undo_stack))
            has_draft_changes = bool(
                self.left_staged_dirty
                or self.right_dirty
                or self.right_editor.toPlainText() != self._base_original_text
            )
            self.btn_commit_original.setEnabled(
                bool(self.left_path is not None and has_draft_changes)
            )
            self.btn_discard_draft.setEnabled(
                bool(self._draft_saved_on_disk or has_draft_changes)
            )

    def navigate_diff(self, delta: int) -> None:
        if self._recompute_timer.isActive():
            self.recompute_diff(jump_to_first=False)
        total = len(self._diff_result.blocks)
        if total == 0:
            return
        if self._current_diff_idx < 0:
            nxt = 0 if delta >= 0 else total - 1
        else:
            nxt = (self._current_diff_idx + delta) % total
        self.jump_to_diff_index(nxt)

    def jump_to_diff_index(self, idx: int) -> None:
        if self._recompute_timer.isActive():
            self.recompute_diff(jump_to_first=False)
        total = len(self._diff_result.blocks)
        if not (0 <= idx < total):
            return
        self._current_diff_idx = idx
        b = self._diff_result.blocks[idx]

        prev_sync = self._syncing_scroll
        self._syncing_scroll = True
        try:
            l_line = min(b.left_start, max(0, self.left_editor.document().blockCount() - 1))
            r_line = min(b.right_start, max(0, self.right_editor.document().blockCount() - 1))
            l_blk = self.left_editor.document().findBlockByNumber(l_line)
            r_blk = self.right_editor.document().findBlockByNumber(r_line)
            if l_blk.isValid():
                self.left_editor.setTextCursor(QTextCursor(l_blk))
                self.left_editor.centerCursor()
            if r_blk.isValid():
                self.right_editor.setTextCursor(QTextCursor(r_blk))
                self.right_editor.centerCursor()
        finally:
            self._syncing_scroll = prev_sync

        self._apply_diff_highlights()
        self._sync_toolbar_diff_state()
        self.content_changed.emit()

    def _replace_editor_text_undoable(self, editor: RawMarkdownEditor, new_text: str) -> None:
        sb = editor.verticalScrollBar()
        prev_val = sb.value()
        doc = editor.document()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        cur.select(QTextCursor.SelectionType.Document)
        cur.insertText(new_text)
        cur.endEditBlock()
        editor.setTextCursor(QTextCursor(doc.findBlockByNumber(0)))
        if prev_val <= sb.maximum():
            sb.setValue(prev_val)

    def copy_current_left_to_right(self) -> bool:
        if self.right_read_only:
            return False
        if self._recompute_timer.isActive():
            self.recompute_diff(jump_to_first=False)
        if not (0 <= self._current_diff_idx < len(self._diff_result.blocks)):
            return False
        blk = self._diff_result.blocks[self._current_diff_idx]
        merged = apply_block_left_to_right(
            self.left_editor.toPlainText(),
            self.right_editor.toPlainText(),
            blk,
        )
        was_dirty = self.is_dirty
        self._suppress_change_signals = True
        try:
            self._replace_editor_text_undoable(self.right_editor, merged)
        finally:
            self._suppress_change_signals = False
        if self.draft_review_mode:
            self.right_dirty = (
                self.right_editor.toPlainText() != self._base_original_text
            )
            self._schedule_draft_save()
        else:
            self.right_dirty = True
        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=False)
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        if self.draft_review_mode:
            self.status_message.emit(
                f"차이 #{blk.index + 1}의 수정본을 원문 기준으로 되돌렸습니다 (Ctrl+Z로 실행 취소 가능)"
            )
        else:
            self.status_message.emit(
                f"차이 #{blk.index + 1}을 왼쪽 → 오른쪽에 반영했습니다 (Ctrl+Z로 실행 취소 가능)"
            )
        return True

    def copy_current_right_to_left(self) -> bool:
        if self.left_read_only:
            return False
        if self._recompute_timer.isActive():
            self.recompute_diff(jump_to_first=False)
        if not (0 <= self._current_diff_idx < len(self._diff_result.blocks)):
            return False
        blk = self._diff_result.blocks[self._current_diff_idx]
        merged = apply_block_right_to_left(
            self.left_editor.toPlainText(),
            self.right_editor.toPlainText(),
            blk,
        )
        was_dirty = self.is_dirty
        self._suppress_change_signals = True
        try:
            self._replace_editor_text_undoable(self.left_editor, merged)
        finally:
            self._suppress_change_signals = False
        self.left_dirty = True
        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=False)
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        self.status_message.emit(f"차이 #{blk.index + 1}을 오른쪽 → 왼쪽에 반영했습니다 (Ctrl+Z로 실행 취소 가능)")
        return True

    # ------------------------------------------------------------------
    # Original-vs-Draft Selective <space>/<br> Merge & SSD Storage
    # ------------------------------------------------------------------

    def _set_left_editor_text_preserving_view(self, new_text: str) -> None:
        vsb = self.left_editor.verticalScrollBar()
        hsb = self.left_editor.horizontalScrollBar()
        v_val, h_val = vsb.value(), hsb.value()
        self._suppress_change_signals = True
        try:
            self._replace_editor_text_undoable(self.left_editor, new_text)
        finally:
            self._suppress_change_signals = False
        if v_val <= vsb.maximum():
            vsb.setValue(v_val)
        if h_val <= hsb.maximum():
            hsb.setValue(h_val)

    def apply_current_space_br_to_original(self) -> bool:
        if not self.draft_review_mode:
            return False
        if self._recompute_timer.isActive():
            self.recompute_diff(jump_to_first=False)
        if not (0 <= self._current_diff_idx < len(self._diff_result.blocks)):
            return False

        blk = self._diff_result.blocks[self._current_diff_idx]
        cur_left = self.left_editor.toPlainText()
        cur_right = self.right_editor.toPlainText()
        merged, changed = apply_block_space_br_right_to_left(cur_left, cur_right, blk)
        if not changed:
            self.status_message.emit("선택한 차이 블록은 텍스트 변경만 있어 공백·<br> 반영 대상이 아닙니다")
            return False

        was_dirty = self.is_dirty
        self._staged_undo_stack.append(cur_left)
        self._set_left_editor_text_preserving_view(merged)
        self._space_br_applied_count += 1
        self.left_staged_dirty = (merged != self._base_original_text)
        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=False)
        self._schedule_draft_save()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        self.status_message.emit(
            f"차이 #{blk.index + 1}의 공백·<br> 변경만 원문에 반영했습니다 (텍스트 제외 · 완료 전까지 파일 미저장)"
        )
        return True

    def apply_all_space_br_to_original(self) -> int:
        if not self.draft_review_mode:
            return 0
        if self._recompute_timer.isActive():
            self.recompute_diff(jump_to_first=False)
        cur_left = self.left_editor.toPlainText()
        cur_right = self.right_editor.toPlainText()
        merged, applied_count = apply_all_space_br_right_to_left(cur_left, cur_right)
        if applied_count <= 0 or merged == cur_left:
            self.status_message.emit("원문에 반영할 공백·<br> 차이가 없습니다")
            return 0

        was_dirty = self.is_dirty
        self._staged_undo_stack.append(cur_left)
        self._set_left_editor_text_preserving_view(merged)
        self._space_br_applied_count += applied_count
        self.left_staged_dirty = (merged != self._base_original_text)
        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=False)
        self._schedule_draft_save()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        self.status_message.emit(
            f"전체 {applied_count}개 구간의 공백·<br> 변경만 원문에 반영했습니다 (텍스트 제외)"
        )
        return applied_count

    def undo_staged_original(self) -> bool:
        if not self.draft_review_mode or not self._staged_undo_stack:
            return False
        prev_left = self._staged_undo_stack.pop()
        was_dirty = self.is_dirty
        self._set_left_editor_text_preserving_view(prev_left)
        self.left_staged_dirty = (prev_left != self._base_original_text)
        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=False)
        self._schedule_draft_save()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        self.status_message.emit("원문 공백·<br> 반영을 실행 취소했습니다")
        return True

    def _schedule_draft_save(self) -> None:
        if not (self.draft_review_mode and self.draft_store is not None and self.left_path is not None):
            return
        self.draft_status_label.setText("임시저장 중...")
        self._draft_save_timer.start()

    def flush_draft_to_storage(self, quiet: bool = False) -> bool:
        self._draft_save_timer.stop()
        if not (self.draft_review_mode and self.draft_store is not None and self.left_path is not None):
            return False
        cur_left = self.left_editor.toPlainText()
        cur_right = self.right_editor.toPlainText()
        if cur_left == self._base_original_text and cur_right == self._base_original_text:
            self.draft_store.delete_draft(self.left_path)
            self._draft_saved_on_disk = False
            self.left_staged_dirty = False
            self.right_dirty = False
            self._sync_pane_headers()
            if not quiet:
                self.status_message.emit("원문과 동일하여 SSD 임시저장본을 정리했습니다")
            return True

        rec = self.draft_store.save_draft(
            self.left_path,
            cur_right,
            base_original_text=self._base_original_text,
            encoding=self.left_encoding,
            eol=self.left_eol,
            staged_left_text=(cur_left if self.left_staged_dirty else None),
            space_br_applied_count=self._space_br_applied_count,
        )
        self._draft_saved_on_disk = True
        self._sync_pane_headers()
        if not quiet:
            self.status_message.emit(
                f"수정본을 SSD에 임시저장했습니다 (원문 파일 미변경 · {rec.draft_path.name})"
            )
        return True

    def commit_to_original(
        self,
        source: str = "auto",
        confirm_external_change: bool = True,
    ) -> bool:
        if not (self.draft_review_mode and self.left_path is not None):
            return False
        self._draft_save_timer.stop()
        cur_left = self.left_editor.toPlainText()
        cur_right = self.right_editor.toPlainText()

        if source in ("staged_left", "draft_right"):
            chosen = source
        else:
            if self.left_staged_dirty and cur_left != cur_right:
                if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                    box = QMessageBox(self)
                    box.setTextFormat(Qt.TextFormat.PlainText)
                    box.setWindowTitle("완료 · 원문 파일 저장")
                    box.setIcon(QMessageBox.Icon.Question)
                    box.setText(f"'{self.left_path.name}' 원문 파일에 어떤 내용을 최종 저장할까요?")
                    box.setInformativeText(
                        "• 공백·<br> 선택 반영본 저장: 원문에 반영한 공백/줄바꿈 변경만 실제 파일에 기록하고, 나머지 텍스트 수정본은 SSD 임시저장소에 유지합니다.\n"
                        "• 수정본 전체 저장: 오른쪽 수정본 전체로 원문 파일을 업데이트하고 임시저장본을 정리합니다."
                    )
                    btn_staged = box.addButton("공백·<br> 선택 반영본 저장", QMessageBox.ButtonRole.AcceptRole)
                    btn_draft = box.addButton("수정본 전체 저장", QMessageBox.ButtonRole.DestructiveRole)
                    btn_cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
                    box.setDefaultButton(btn_staged)
                    box.exec()
                    clicked = box.clickedButton()
                    if clicked == btn_cancel or clicked is None:
                        return False
                    chosen = "draft_right" if clicked == btn_draft else "staged_left"
                else:
                    chosen = "staged_left"
            elif self.left_staged_dirty:
                chosen = "staged_left"
            else:
                chosen = "draft_right"

        payload_text = cur_left if chosen == "staged_left" else cur_right
        if payload_text == self._base_original_text:
            self.status_message.emit("원문과 변경된 내용이 없어 저장하지 않았습니다")
            return False

        if (
            confirm_external_change
            and self.draft_store is not None
            and self.draft_store.is_original_modified_on_disk(self.left_path, self._base_original_sha256)
            and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
        ):
            ans = QMessageBox.warning(
                self,
                "원문 외부 변경 경고",
                f"작업하는 동안 다른 프로그램이 '{self.left_path.name}' 원문 파일을 수정했습니다.\n"
                "그래도 선택한 내용으로 원문 파일을 덮어쓸까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        try:
            commit_text_atomic(self.left_path, payload_text, self.left_encoding, self.left_eol)
        except OSError as exc:
            QMessageBox.critical(self, "원문 저장 오류", f"원문 파일을 저장할 수 없습니다:\n{exc}")
            return False

        was_dirty = self.is_dirty
        self._base_original_text = payload_text
        self._base_original_sha256 = text_sha256(payload_text)
        self._staged_undo_stack.clear()
        self._space_br_applied_count = 0
        self.left_staged_dirty = False
        self.left_dirty = False

        if chosen == "draft_right" or cur_right == payload_text:
            if cur_left != payload_text:
                self._set_left_editor_text_preserving_view(payload_text)
            self.right_dirty = False
            if self.draft_store is not None:
                self.draft_store.delete_draft(self.left_path)
            self._draft_saved_on_disk = False
        else:
            # Staged left committed cleanly; keep right draft edits safely in SSD storage
            self.right_dirty = (cur_right != self._base_original_text)
            if self.draft_store is not None:
                if self.right_dirty:
                    self.draft_store.save_draft(
                        self.left_path,
                        cur_right,
                        base_original_text=self._base_original_text,
                        encoding=self.left_encoding,
                        eol=self.left_eol,
                        staged_left_text=None,
                        space_br_applied_count=0,
                    )
                    self._draft_saved_on_disk = True
                else:
                    self.draft_store.delete_draft(self.left_path)
                    self._draft_saved_on_disk = False

        self._sync_pane_headers()
        self.recompute_diff(jump_to_first=False)
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        resolved = str(self.left_path.resolve())
        self.original_committed.emit(resolved, chosen)
        self.file_saved.emit(resolved)
        msg_kind = "공백·<br> 선택 반영본" if chosen == "staged_left" else "수정본 전체"
        self.status_message.emit(f"완료: {msg_kind}으로 원문 파일을 저장했습니다 ({self.left_path.name})")
        return True

    def discard_draft(self, confirm: bool = True) -> bool:
        if not (self.draft_review_mode and self.left_path is not None):
            return False
        if confirm and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            ans = QMessageBox.question(
                self,
                "SSD 임시본 폐기",
                f"'{self.left_path.name}'의 SSD 임시저장본과 수정본 변경 내용을 모두 폐기하고\n디스크 원문 상태로 되돌릴까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        self._draft_save_timer.stop()
        if self.draft_store is not None:
            self.draft_store.delete_draft(self.left_path)
        try:
            orig_txt, orig_enc, orig_eol = read_text_with_meta(self.left_path)
        except OSError as exc:
            QMessageBox.warning(self, "불러오기 오류", f"디스크 원문을 다시 읽지 못했습니다:\n{exc}")
            return False

        self.load_sides(
            left_text=orig_txt,
            right_text=orig_txt,
            left_path=self.left_path,
            right_path=self.left_path,
            left_label=self.left_label,
            right_label=self.right_label,
            left_encoding=orig_enc,
            right_encoding=orig_enc,
            left_eol=orig_eol,
            right_eol=orig_eol,
            left_read_only=True,
            right_read_only=False,
            left_dirty=False,
            right_dirty=False,
            draft_review_mode=True,
            base_original_text=orig_txt,
            left_staged_dirty=False,
            space_br_applied_count=0,
        )
        self.content_changed.emit()
        self.status_message.emit("SSD 임시본을 폐기하고 디스크 원문 상태로 복원했습니다")
        return True

    def swap_sides(self) -> None:
        if self.draft_review_mode:
            return
        left_text = self.left_editor.toPlainText()
        right_text = self.right_editor.toPlainText()
        self.load_sides(
            left_text=right_text,
            right_text=left_text,
            left_path=self.right_path,
            right_path=self.left_path,
            left_label=self.right_label,
            right_label=self.left_label,
            left_encoding=self.right_encoding,
            right_encoding=self.left_encoding,
            left_eol=self.right_eol,
            right_eol=self.left_eol,
            left_read_only=self.right_read_only,
            right_read_only=self.left_read_only,
            left_dirty=self.right_dirty,
            right_dirty=self.left_dirty,
            ignore_whitespace=self.chk_ignore_ws.isChecked(),
        )
        self.content_changed.emit()
        self.status_message.emit("비교 창의 왼쪽 · 오른쪽 문서를 맞바꾸었습니다")

    def reload_from_disk(self) -> bool:
        if self.draft_review_mode:
            if self.left_path is None or not self.left_path.exists():
                return False
            if self.left_staged_dirty and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                ans = QMessageBox.question(
                    self,
                    "원문 새로고침",
                    "원문 창에 아직 최종 저장하지 않은 공백·<br> 반영 대기 내용이 있습니다.\n디스크 원문을 다시 불러올까요? (오른쪽 수정본은 유지됩니다)",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return False
            try:
                orig_txt, orig_enc, orig_eol = read_text_with_meta(self.left_path)
            except OSError as exc:
                QMessageBox.warning(self, "불러오기 오류", f"디스크 원문 파일을 읽지 못했습니다:\n{exc}")
                return False
            right_cur = self.right_editor.toPlainText()
            orig_norm = orig_txt.replace("\r\n", "\n").replace("\r", "\n")
            self.load_sides(
                left_text=orig_norm,
                right_text=right_cur,
                left_path=self.left_path,
                right_path=self.left_path,
                left_label=self.left_label,
                right_label=self.right_label,
                left_encoding=orig_enc,
                right_encoding=orig_enc,
                left_eol=orig_eol,
                right_eol=orig_eol,
                left_read_only=True,
                right_read_only=False,
                left_dirty=False,
                right_dirty=(right_cur != orig_norm),
                draft_review_mode=True,
                base_original_text=orig_norm,
                left_staged_dirty=False,
                space_br_applied_count=0,
            )
            self.flush_draft_to_storage(quiet=True)
            self.content_changed.emit()
            self.status_message.emit("디스크 원문을 다시 불러왔습니다 (오른쪽 수정본은 유지됨)")
            return True

        if not self.left_path and not self.right_path:
            return False
        if self.is_dirty and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            ans = QMessageBox.question(
                self,
                "비교 새로고침",
                "비교 창에 저장되지 않은 수정 내용이 있습니다.\n디스크 파일 기준으로 다시 불러올까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        l_txt = self.left_editor.toPlainText()
        r_txt = self.right_editor.toPlainText()
        l_enc, r_enc = self.left_encoding, self.right_encoding
        l_eol, r_eol = self.left_eol, self.right_eol
        l_dirty, r_dirty = self.left_dirty, self.right_dirty

        if self.left_path is not None and self.left_path.exists():
            try:
                l_txt, l_enc, l_eol = read_text_with_meta(self.left_path)
                l_dirty = False
            except OSError as exc:
                QMessageBox.warning(self, "불러오기 오류", f"왼쪽 파일을 읽지 못했습니다:\n{exc}")
                return False
        if self.right_path is not None and self.right_path.exists():
            try:
                r_txt, r_enc, r_eol = read_text_with_meta(self.right_path)
                r_dirty = False
            except OSError as exc:
                QMessageBox.warning(self, "불러오기 오류", f"오른쪽 파일을 읽지 못했습니다:\n{exc}")
                return False

        self.load_sides(
            left_text=l_txt,
            right_text=r_txt,
            left_path=self.left_path,
            right_path=self.right_path,
            left_label=self.left_label,
            right_label=self.right_label,
            left_encoding=l_enc,
            right_encoding=r_enc,
            left_eol=l_eol,
            right_eol=r_eol,
            left_read_only=self.left_read_only,
            right_read_only=self.right_read_only,
            left_dirty=l_dirty,
            right_dirty=r_dirty,
            ignore_whitespace=self.chk_ignore_ws.isChecked(),
        )
        self.content_changed.emit()
        self.status_message.emit("비교 문서를 디스크에서 다시 불러왔습니다")
        return True

    def _pick_side_file(self, side: str) -> bool:
        if self.draft_review_mode:
            return False
        is_dirty = self.left_dirty if side == "left" else self.right_dirty
        if is_dirty and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            ans = QMessageBox.question(
                self,
                "변경 확인",
                "선택한 쪽에 저장하지 않은 수정 내용이 있습니다. 다른 파일을 열까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        cur_path = self.left_path if side == "left" else self.right_path
        start_dir = str(cur_path.parent) if cur_path else str(self.effective_base_dir() or Path.home())
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "비교할 파일 선택",
            start_dir,
            "텍스트 / 코드 / 마크다운 (*.md *.markdown *.mdown *.mkd *.mdx *.txt *.sql *.py *.bat *.cmd *.json);;"
            "모든 파일 (*.*)",
        )
        if not path_str:
            return False

        p = Path(path_str).resolve()
        try:
            text, enc, eol = read_text_with_meta(p)
        except OSError as exc:
            QMessageBox.critical(self, "열기 오류", f"파일을 읽을 수 없습니다:\n{exc}")
            return False

        if side == "left":
            self.load_sides(
                left_text=text,
                right_text=self.right_editor.toPlainText(),
                left_path=p,
                right_path=self.right_path,
                left_label=p.name,
                right_label=self.right_label,
                left_encoding=enc,
                right_encoding=self.right_encoding,
                left_eol=eol,
                right_eol=self.right_eol,
                left_read_only=False,
                right_read_only=self.right_read_only,
                left_dirty=False,
                right_dirty=self.right_dirty,
                ignore_whitespace=self.chk_ignore_ws.isChecked(),
            )
        else:
            self.load_sides(
                left_text=self.left_editor.toPlainText(),
                right_text=text,
                left_path=self.left_path,
                right_path=p,
                left_label=self.left_label,
                right_label=p.name,
                left_encoding=self.left_encoding,
                right_encoding=enc,
                left_eol=self.left_eol,
                right_eol=eol,
                left_read_only=self.left_read_only,
                right_read_only=False,
                left_dirty=self.left_dirty,
                right_dirty=False,
                ignore_whitespace=self.chk_ignore_ws.isChecked(),
            )
        self.content_changed.emit()
        self.status_message.emit(f"비교 파일 변경: {p.name} ({encoding_display_label(enc)})")
        return True

    def save_side(self, side: str, save_as: bool = False, default_dir: Optional[Path] = None) -> bool:
        sidebar_dir = default_dir or (self.default_save_dir_getter() if self.default_save_dir_getter else None)
        valid_sidebar_dir = (
            sidebar_dir if (sidebar_dir is not None and sidebar_dir.exists() and sidebar_dir.is_dir()) else None
        )
        if self.draft_review_mode:
            if not save_as:
                return self.flush_draft_to_storage(quiet=False)
            text = self.right_editor.toPlainText()
            enc = self.right_encoding
            eol = self.right_eol
            default_name = (
                f"{self.left_path.stem}_수정본{self.left_path.suffix}"
                if self.left_path is not None
                else "수정본.md"
            )
            if valid_sidebar_dir is not None:
                default_p = valid_sidebar_dir / default_name
            elif self.left_path is not None:
                default_p = self.left_path.with_name(default_name)
            else:
                default_p = Path.home() / default_name
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "수정본 다른 이름으로 사본 저장",
                str(default_p),
                "모든 지원 파일 (*.md *.txt *.sql *.py *.bat *.cmd *.json);;모든 파일 (*.*)",
            )
            if not path_str:
                return False
            copy_target = Path(path_str).resolve()
            if self.left_path is not None and copy_target.suffix.lower() != self.left_path.suffix.lower():
                enc = "utf-8"
            try:
                commit_text_atomic(copy_target, text, enc, eol)
            except OSError as exc:
                QMessageBox.critical(self, "사본 저장 오류", f"사본 저장에 실패했습니다:\n{exc}")
                return False
            self.status_message.emit(f"수정본 사본을 저장했습니다: {copy_target}")
            return True

        if side == "left":
            if self.left_read_only:
                return False
            target = self.left_path
            text = self.left_editor.toPlainText()
            enc = self.left_encoding
            eol = self.left_eol
        else:
            if self.right_read_only:
                return False
            target = self.right_path
            text = self.right_editor.toPlainText()
            enc = self.right_encoding
            eol = self.right_eol

        if save_as or target is None:
            default_name = (target.name if target else None) or (
                self.left_label if side == "left" else self.right_label
            )
            if valid_sidebar_dir is not None:
                default_p = valid_sidebar_dir / default_name
            else:
                default_p = target or (Path(self.effective_base_dir() or Path.home()) / default_name)
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "비교 문서 저장",
                str(default_p),
                "모든 지원 파일 (*.md *.txt *.sql *.py *.bat *.cmd *.json);;모든 파일 (*.*)",
            )
            if not path_str:
                return False
            new_target = Path(path_str).resolve()
            if target is not None and new_target.suffix.lower() != target.suffix.lower():
                enc = "utf-8"
            target = new_target

        try:
            write_text_with_meta(target, text, enc, eol)
        except OSError as exc:
            QMessageBox.critical(self, "저장 오류", f"파일 저장에 실패했습니다:\n{exc}")
            return False

        was_dirty = self.is_dirty
        if side == "left":
            self.left_path = target.resolve()
            self.left_label = self.left_path.name
            self.left_encoding = enc
            self.left_eol = eol
            self.left_dirty = False
            self.left_editor.set_syntax_language(_syntax_for_path(self.left_path, self.right_path))
        else:
            self.right_path = target.resolve()
            self.right_label = self.right_path.name
            self.right_encoding = enc
            self.right_eol = eol
            self.right_dirty = False
            self.right_editor.set_syntax_language(_syntax_for_path(self.right_path, self.left_path))

        self._sync_pane_headers()
        if self.is_dirty != was_dirty:
            self.dirty_changed.emit(self.is_dirty)
        self.content_changed.emit()
        self.file_saved.emit(str(target.resolve()))
        self.status_message.emit(f"저장됨: {target}")
        return True

    def save_active_or_modified(self) -> bool:
        if self.draft_review_mode:
            return self.flush_draft_to_storage(quiet=False)
        sides: list[str] = []
        if self.left_dirty and not self.left_read_only:
            sides.append("left")
        if self.right_dirty and not self.right_read_only:
            sides.append("right")
        if not sides:
            pref = self._last_focused_side
            if (pref == "left" and self.left_read_only) or (pref == "right" and self.right_read_only):
                pref = "right" if not self.right_read_only else "left"
            return self.save_side(pref)
        ok = True
        for s in sides:
            if not self.save_side(s):
                ok = False
        return ok

    def save_active_side_as(self, default_dir: Optional[Path] = None) -> bool:
        if self.draft_review_mode:
            return self.save_side("right", save_as=True, default_dir=default_dir)
        pref = self._last_focused_side
        if (pref == "left" and self.left_read_only) or (pref == "right" and self.right_read_only):
            pref = "right" if not self.right_read_only else "left"
        return self.save_side(pref, save_as=True, default_dir=default_dir)

    # ------------------------------------------------------------------
    # Theme, Typography & TOC Integration
    # ------------------------------------------------------------------

    def apply_theme_and_typography(
        self,
        palette: ThemePalette,
        typo: TypographyConfig,
        width_mode: str = "comfortable",
        auto_markdown: bool = False,
        rerender: bool = True,
    ) -> None:
        self._palette = palette
        self._typo = typo
        was_dirty = self.is_dirty

        self._suppress_change_signals = True
        try:
            self.left_editor.set_theme_and_typography(palette, typo)
            self.right_editor.set_theme_and_typography(palette, typo)
        finally:
            self._suppress_change_signals = False

        self.btn_prev_diff.setIcon(make_icon("arrow_up", palette.text, size=13))
        self.btn_next_diff.setIcon(make_icon("arrow_down", palette.text, size=13))
        self.btn_swap.setIcon(make_icon("swap", palette.text, size=13))
        self.btn_reload.setIcon(make_icon("refresh", palette.text, size=13))

        self._apply_diff_highlights()
        self.left_dirty = was_dirty and self.left_dirty
        self.right_dirty = was_dirty and self.right_dirty

    def get_toc_and_stats(self) -> tuple[list[TocEntry], int, DocumentStats]:
        tag_labels = {"replace": "수정", "delete": "삭제", "insert": "추가"}
        cls_labels = {
            "space_br_only": "공백·<br>",
            "mixed": "공백·<br>+텍스트",
            "text_only": "텍스트 전용",
        }
        entries: list[TocEntry] = []
        for idx, b in enumerate(self._diff_result.blocks):
            if self.draft_review_mode and idx < len(self._block_space_br_kinds):
                cls_lbl = cls_labels.get(self._block_space_br_kinds[idx], "차이")
                title = f"차이 #{idx + 1} [{cls_lbl}] · L{b.left_start + 1}↔R{b.right_start + 1}"
            else:
                kind = tag_labels.get(b.tag, b.tag)
                title = f"차이 #{idx + 1} ({kind}) · L{b.left_start + 1}↔R{b.right_start + 1}"
            entries.append(TocEntry(level=1, title=title, block_number=idx))
        active = self._current_diff_idx if 0 <= self._current_diff_idx < len(entries) else 0
        stats = compute_stats(self.right_editor.toPlainText())
        return entries, active, stats

    def serialize_session_entry(self) -> Optional[dict]:
        """Serialize disk-backed compare tabs cleanly for session restore."""
        if self.left_path is None and self.right_path is None:
            return None
        if self.draft_review_mode:
            self.flush_draft_to_storage(quiet=True)
            return {
                "kind": "compare",
                "draft_review_mode": True,
                "left_path": str(self.left_path) if self.left_path else None,
                "right_path": str(self.right_path) if self.right_path else None,
                "left_label": self.left_label,
                "right_label": self.right_label,
                "left_read_only": True,
                "right_read_only": False,
                "ignore_whitespace": False,
                "left_draft": None,
                "right_draft": None,
                "left_dirty": False,
                "right_dirty": bool(self.right_dirty or self.left_staged_dirty),
            }
        return {
            "kind": "compare",
            "draft_review_mode": False,
            "left_path": str(self.left_path) if self.left_path else None,
            "right_path": str(self.right_path) if self.right_path else None,
            "left_label": self.left_label,
            "right_label": self.right_label,
            "left_read_only": self.left_read_only,
            "right_read_only": self.right_read_only,
            "ignore_whitespace": self.chk_ignore_ws.isChecked(),
            "left_draft": self.left_editor.toPlainText() if self.left_dirty else None,
            "right_draft": self.right_editor.toPlainText() if self.right_dirty else None,
            "left_dirty": self.left_dirty,
            "right_dirty": self.right_dirty,
        }
