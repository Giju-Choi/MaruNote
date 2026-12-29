"""Per-tab document state, 4-mode container (WYSIWYG/Raw/Split/Read), and disk signatures."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QSplitter, QStackedWidget, QVBoxLayout, QWidget

from md_editor.doc_importer import CODE_EXT_TO_LANG, MARKDOWN_EXTENSIONS
from md_editor.md_codec import (
    DocumentStats,
    TocEntry,
    TypographyConfig,
    compute_stats,
    document_to_markdown,
    document_to_plain_text,
    extract_toc_from_document,
    extract_toc_from_markdown,
    markdown_to_document,
)
from md_editor.md_tags import (
    combine_frontmatter,
    extract_frontmatter_tags,
    extract_inline_tags,
    normalize_tag,
    split_frontmatter,
    update_frontmatter_tags,
)
from md_editor.raw_editor import RawMarkdownEditor
from md_editor.tag_bar import DocumentTagBar
from md_editor.themes import LIGHT_PALETTE, ThemePalette
from md_editor.wysiwyg_editor import WysiwygEditor

_PY_CLASS_RE = re.compile(r"^[ \t]*class\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_PY_DEF_RE = re.compile(r"^([ \t]*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_SQL_CREATE_RE = re.compile(
    r"^\s*(?:CREATE(?:\s+OR\s+(?:REPLACE|ALTER))?|ALTER)\s+(?:TEMP(?:ORARY)?\s+)?"
    r"(TABLE|VIEW|MATERIALIZED\s+VIEW|FUNCTION|PROC(?:EDURE)?|TRIGGER|INDEX)\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_.\"`\[\]]+)",
    re.IGNORECASE,
)
_SQL_SECTION_RE = re.compile(r"^\s*--\s*(?:===+|---+|##+)\s*(.+?)\s*(?:===+|---+|##+)?\s*$")


def extract_code_toc(text: str, lang: str) -> list[TocEntry]:
    """Extract lightweight outline entries for Python, SQL, Windows Batch, or JSON."""
    entries: list[TocEntry] = []
    norm = (lang or "").strip().lower()
    if norm not in ("python", "sql", "batch", "json"):
        return entries

    for idx, line in enumerate((text or "").splitlines()):
        if norm == "python":
            m_cls = _PY_CLASS_RE.match(line)
            if m_cls:
                entries.append(TocEntry(level=1, title=f"class {m_cls.group(1)}", block_number=idx))
                continue
            m_def = _PY_DEF_RE.match(line)
            if m_def:
                indent = m_def.group(1)
                lvl = 2 if indent else 1
                entries.append(TocEntry(level=lvl, title=f"{m_def.group(2)}()", block_number=idx))
        elif norm == "sql":
            m_obj = _SQL_CREATE_RE.match(line)
            if m_obj:
                kind = " ".join(m_obj.group(1).upper().split())
                name = m_obj.group(2)
                entries.append(TocEntry(level=1, title=f"{kind} {name}", block_number=idx))
                continue
            m_sec = _SQL_SECTION_RE.match(line)
            if m_sec:
                sec = m_sec.group(1).strip()
                if sec:
                    entries.append(TocEntry(level=2, title=sec, block_number=idx))
        elif norm == "batch":
            stripped = line.lstrip()
            if stripped.startswith("::"):
                continue
            m_lbl = re.match(r"^:([A-Za-z0-9_.-]+)\b", stripped)
            if m_lbl:
                entries.append(TocEntry(level=1, title=f":{m_lbl.group(1)}", block_number=idx))
        elif norm == "json":
            if len(entries) >= 200:
                break
            m_key = re.match(r'^(\s*)"((?:\\.|[^"\\])+)"\s*:', line)
            if m_key:
                indent_len = len(m_key.group(1).replace("\t", "  "))
                if indent_len <= 2:
                    entries.append(TocEntry(level=1, title=m_key.group(2), block_number=idx))
                elif indent_len <= 4:
                    entries.append(TocEntry(level=2, title=m_key.group(2), block_number=idx))
    return entries


class DocumentTab(QWidget):
    """Encapsulates one open document's WYSIWYG, Raw, Split-Preview, and dirty/file state."""

    is_compare_tab: bool = False
    is_pdf_tab: bool = False

    dirty_changed = Signal(bool)
    content_changed = Signal()
    cursor_or_format_changed = Signal()
    file_dropped = Signal(str)
    zoom_step_requested = Signal(int)
    link_activated = Signal(str)
    code_copied = Signal()
    tag_clicked = Signal(str)
    tag_report_requested = Signal()
    tags_changed = Signal()

    def __init__(
        self,
        palette: ThemePalette = LIGHT_PALETTE,
        typo: Optional[TypographyConfig] = None,
        width_mode: str = "comfortable",
        auto_markdown: bool = True,
        default_base_dir: Optional[str] = None,
        split_scroll_sync: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._palette: ThemePalette = palette
        self._typo: TypographyConfig = typo or TypographyConfig()
        self._width_mode: str = width_mode
        self._auto_markdown: bool = auto_markdown
        self._default_base_dir: Optional[str] = default_base_dir

        self.file_path: Optional[Path] = None
        self.suggested_save_path: Optional[Path] = None
        self.source_import_path: Optional[Path] = None
        self.display_name_override: Optional[str] = None
        self.is_sample: bool = False
        self.is_preview: bool = False
        self.is_dirty: bool = False
        self.code_language: str = ""
        self._non_markdown: bool = False
        self.file_encoding: str = "utf-8"
        self.file_line_ending: str = "\n"
        self.mode: str = "wysiwyg"  # "wysiwyg" | "raw" | "split" | "read"

        self.last_disk_mtime_ns: Optional[int] = None
        self.last_disk_size: Optional[int] = None
        self.external_change_dismissed_mtime: Optional[int] = None

        self._canonical_md: str = ""
        self._frontmatter_raw: Optional[str] = None
        self._tag_bar_focus_hidden: bool = False
        self._wysiwyg_dirty_since_sync: bool = False
        self._raw_dirty_since_sync: bool = False
        self._suppress_change_signals: bool = False
        self._split_scroll_sync: bool = bool(split_scroll_sync)
        self._syncing_scroll: bool = False
        self._split_initialized: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tag_bar = DocumentTagBar(palette=self._palette)
        self.tag_bar.tag_added.connect(self.add_tags)
        self.tag_bar.tag_removed.connect(self.remove_frontmatter_tag)
        self.tag_bar.tag_clicked.connect(self.tag_clicked)
        self.tag_bar.report_requested.connect(self.tag_report_requested)
        layout.addWidget(self.tag_bar)

        self.stack = QStackedWidget()
        self.wysiwyg_editor = WysiwygEditor()

        self.split_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.split_splitter.setChildrenCollapsible(False)
        self.raw_editor = RawMarkdownEditor()
        self.preview_editor = WysiwygEditor()
        self.preview_editor.setReadOnly(True)
        self.preview_editor.hide()
        self.split_splitter.addWidget(self.raw_editor)
        self.split_splitter.addWidget(self.preview_editor)

        self.stack.addWidget(self.wysiwyg_editor)
        self.stack.addWidget(self.split_splitter)
        layout.addWidget(self.stack, 1)

        self._split_preview_timer = QTimer(self)
        self._split_preview_timer.setSingleShot(True)
        self._split_preview_timer.setInterval(180)
        self._split_preview_timer.timeout.connect(self.refresh_split_preview)

        self._tag_refresh_timer = QTimer(self)
        self._tag_refresh_timer.setSingleShot(True)
        self._tag_refresh_timer.setInterval(220)
        self._tag_refresh_timer.timeout.connect(self._sync_tag_bar)

        self.wysiwyg_editor.textChanged.connect(self._on_wysiwyg_changed)
        self.wysiwyg_editor.document_edited.connect(self._on_wysiwyg_changed)
        self.wysiwyg_editor.format_state_changed.connect(self.cursor_or_format_changed)
        self.wysiwyg_editor.file_dropped.connect(self.file_dropped)
        self.wysiwyg_editor.zoom_step_requested.connect(self.zoom_step_requested)
        self.wysiwyg_editor.link_activated.connect(self.link_activated)
        self.wysiwyg_editor.code_copied.connect(self.code_copied)

        self.raw_editor.textChanged.connect(self._on_raw_changed)
        self.raw_editor.cursorPositionChanged.connect(self.cursor_or_format_changed)
        self.raw_editor.file_dropped.connect(self.file_dropped)
        self.raw_editor.zoom_step_requested.connect(self.zoom_step_requested)

        self.preview_editor.file_dropped.connect(self.file_dropped)
        self.preview_editor.zoom_step_requested.connect(self.zoom_step_requested)
        self.preview_editor.link_activated.connect(self.link_activated)
        self.preview_editor.code_copied.connect(self.code_copied)

        # Synchronized vertical scrolling in Split mode
        self.raw_editor.verticalScrollBar().valueChanged.connect(self._on_raw_scrolled)
        self.preview_editor.verticalScrollBar().valueChanged.connect(self._on_preview_scrolled)

        self.apply_theme_and_typography(
            palette=self._palette,
            typo=self._typo,
            width_mode=self._width_mode,
            auto_markdown=self._auto_markdown,
            rerender=False,
        )

    def is_markdown_file(self) -> bool:
        return not self._non_markdown

    def is_non_markdown(self) -> bool:
        return self._non_markdown

    def is_code_file(self) -> bool:
        return self.code_language in ("sql", "python", "batch", "json")

    def _update_tag_bar_visibility(self) -> None:
        self.tag_bar.setVisible((not self._non_markdown) and (not self._tag_bar_focus_hidden))

    def set_tag_bar_focus_hidden(self, hidden: bool) -> None:
        self._tag_bar_focus_hidden = bool(hidden)
        self._update_tag_bar_visibility()

    def _sync_tag_bar(self) -> None:
        if self._non_markdown:
            self.tag_bar.set_tags([], [])
            return
        fm, body = split_frontmatter(self.current_markdown())
        self.tag_bar.set_tags(extract_frontmatter_tags(fm), extract_inline_tags(body))

    def get_tags(self) -> tuple[list[str], list[str]]:
        if self._non_markdown:
            return [], []
        fm, body = split_frontmatter(self.current_markdown())
        return extract_frontmatter_tags(fm), extract_inline_tags(body)

    def _replace_raw_text_undoable(self, new_text: str) -> None:
        cur = QTextCursor(self.raw_editor.document())
        cur.beginEditBlock()
        cur.select(QTextCursor.SelectionType.Document)
        cur.insertText(new_text)
        cur.endEditBlock()

    def _apply_frontmatter_update(self, updated_md: str) -> None:
        self._frontmatter_raw, _ = split_frontmatter(updated_md)
        self._canonical_md = updated_md
        self._wysiwyg_dirty_since_sync = False
        self._raw_dirty_since_sync = False
        self.is_sample = False

        self._suppress_change_signals = True
        try:
            if self.mode in ("raw", "split"):
                self._replace_raw_text_undoable(updated_md)
                if self.mode == "split":
                    self.refresh_split_preview()
            else:
                self.raw_editor.setPlainText(updated_md)
        finally:
            self._suppress_change_signals = False

        self._sync_tag_bar()
        self.set_dirty(True)
        self.content_changed.emit()
        self.tags_changed.emit()

    def add_tags(self, raw_input: str) -> list[str]:
        if self._non_markdown or self.mode == "read":
            return []
        candidates = [normalize_tag(part) for part in re.split(r"[,\s]+", raw_input or "")]
        candidates = [c for c in candidates if c]
        if not candidates:
            return []

        cur_md = self.current_markdown()
        fm, _ = split_frontmatter(cur_md)
        existing = extract_frontmatter_tags(fm)
        existing_keys = {t.lower() for t in existing}
        added: list[str] = []
        for c in candidates:
            key = c.lower()
            if key not in existing_keys:
                existing_keys.add(key)
                added.append(c)
        if not added:
            return []

        updated = update_frontmatter_tags(cur_md, [*existing, *added])
        self._apply_frontmatter_update(updated)
        return added

    def remove_frontmatter_tag(self, tag: str) -> bool:
        if self._non_markdown or self.mode == "read":
            return False
        needle = normalize_tag(tag).lower()
        if not needle:
            return False
        cur_md = self.current_markdown()
        fm, _ = split_frontmatter(cur_md)
        existing = extract_frontmatter_tags(fm)
        remaining = [t for t in existing if t.lower() != needle]
        if len(remaining) == len(existing):
            return False
        updated = update_frontmatter_tags(cur_md, remaining)
        self._apply_frontmatter_update(updated)
        return True

    def _sync_non_markdown_view(self, raw_text_override: Optional[str] = None) -> None:
        if raw_text_override is not None:
            self._suppress_change_signals = True
            try:
                self.raw_editor.setPlainText(raw_text_override)
                self.raw_editor.document().clearUndoRedoStacks()
                self._canonical_md = raw_text_override
                self._raw_dirty_since_sync = False
                self._wysiwyg_dirty_since_sync = False
            finally:
                self._suppress_change_signals = False
        if self.mode != "read":
            self.mode = "raw"
        self.preview_editor.hide()
        self.raw_editor.setReadOnly(self.mode == "read")
        self._update_tag_bar_visibility()
        self.stack.setCurrentWidget(self.split_splitter)

    def sync_file_kind_from_path(self) -> None:
        p = self.file_path
        if p is None:
            self.code_language = ""
            self._non_markdown = False
            self.raw_editor.set_syntax_language("markdown")
            self.raw_editor.setReadOnly(False)
            self._update_tag_bar_visibility()
            self.tag_bar.set_read_only(self.mode == "read")
            self._sync_tag_bar()
            return
        ext = p.suffix.lower()
        lang = CODE_EXT_TO_LANG.get(ext, "")
        is_md = ext in MARKDOWN_EXTENSIONS
        pending_md: Optional[str] = None
        if not is_md and not self._non_markdown and self.mode in ("wysiwyg", "read") and self._wysiwyg_dirty_since_sync:
            pending_md = self.current_markdown()
        self.code_language = lang
        self._non_markdown = not is_md
        if self._non_markdown:
            self.raw_editor.set_syntax_language(lang or "plain")
            self._sync_non_markdown_view(pending_md)
        else:
            self.raw_editor.set_syntax_language("markdown")
            self.raw_editor.setReadOnly(False)
            self._update_tag_bar_visibility()
            self.tag_bar.set_read_only(self.mode == "read")
            self._sync_tag_bar()

    def set_code_language(self, lang: str) -> None:
        norm = lang if lang in ("sql", "python", "batch", "json") else ""
        self.code_language = norm
        if norm:
            self._non_markdown = True
            self.raw_editor.set_syntax_language(norm)
            self._sync_non_markdown_view()
        elif self.file_path is not None and self.file_path.suffix.lower() not in MARKDOWN_EXTENSIONS:
            self._non_markdown = True
            self.raw_editor.set_syntax_language("plain")
            self._sync_non_markdown_view()
        else:
            self._non_markdown = False
            self.raw_editor.set_syntax_language("markdown")
            self.raw_editor.setReadOnly(False)
            self._update_tag_bar_visibility()
            self.tag_bar.set_read_only(self.mode == "read")
            self._sync_tag_bar()

    def active_editor(self):
        if self._non_markdown or self.mode in ("raw", "split"):
            return self.raw_editor
        return self.wysiwyg_editor

    def effective_base_dir(self) -> Optional[str]:
        if self.file_path is not None:
            return str(self.file_path.parent)
        if self.suggested_save_path is not None:
            return str(self.suggested_save_path.parent)
        return self._default_base_dir

    def display_title(self) -> str:
        if self.file_path is not None:
            return self.file_path.name
        return self.display_name_override or "제목 없음.md"

    def tab_label(self) -> str:
        if self.is_dirty:
            prefix = "● "
        elif self.is_preview:
            prefix = "[미리보기] "
        else:
            prefix = ""
        return f"{prefix}{self.display_title()}"

    def tooltip_text(self) -> str:
        if self.file_path is not None:
            base = str(self.file_path)
            if self.is_preview:
                return f"[미리보기] {base}\n더블클릭하거나 '열기'·'탭에 고정'·편집 시 탭에 고정됩니다"
            return base
        if self.suggested_save_path is not None:
            if self.is_preview:
                return f"[미리보기] {self.display_title()} (저장 예정: {self.suggested_save_path})\n더블클릭하거나 '열기'·'탭에 고정'·편집 시 탭에 고정됩니다"
            return f"{self.display_title()} (저장 예정: {self.suggested_save_path})"
        return self.display_title()

    def is_reusable_blank(self) -> bool:
        """True when this tab holds only an untouched sample or empty untitled buffer."""
        if (
            self.is_dirty
            or self.is_preview
            or self.file_path is not None
            or self.suggested_save_path is not None
        ):
            return False
        if self.is_sample:
            return True
        return self.current_markdown().strip() == ""

    def set_dirty(self, dirty: bool) -> None:
        was_preview = self.is_preview
        if dirty and self.is_preview:
            self.is_preview = False
        if self.is_dirty == dirty:
            if was_preview and not self.is_preview:
                self.dirty_changed.emit(self.is_dirty)
            return
        self.is_dirty = dirty
        self.dirty_changed.emit(dirty)

    # ------------------------------------------------------------------
    # Disk Signature Tracking (External Change Detection)
    # ------------------------------------------------------------------

    def record_disk_signature(self) -> None:
        if self.file_path is not None and self.file_path.exists():
            try:
                st = self.file_path.stat()
                self.last_disk_mtime_ns = st.st_mtime_ns
                self.last_disk_size = st.st_size
                self.external_change_dismissed_mtime = None
                return
            except OSError:
                pass
        self.last_disk_mtime_ns = None
        self.last_disk_size = None
        self.external_change_dismissed_mtime = None

    def check_external_change(self) -> Optional[str]:
        """Return 'missing', 'modified', or None compared to last recorded signature."""
        if self.file_path is None:
            return None
        if not self.file_path.exists():
            return "missing"
        try:
            st = self.file_path.stat()
        except OSError:
            return None
        if self.last_disk_mtime_ns is None:
            return None
        if st.st_mtime_ns != self.last_disk_mtime_ns or st.st_size != self.last_disk_size:
            if self.external_change_dismissed_mtime == st.st_mtime_ns:
                return None
            return "modified"
        return None

    def dismiss_external_change(self) -> None:
        if self.file_path is not None and self.file_path.exists():
            try:
                self.external_change_dismissed_mtime = self.file_path.stat().st_mtime_ns
                return
            except OSError:
                pass
        self.external_change_dismissed_mtime = -1

    # ------------------------------------------------------------------
    # Scroll Synchronization (Split Mode)
    # ------------------------------------------------------------------

    def split_scroll_sync(self) -> bool:
        return self._split_scroll_sync

    def set_split_scroll_sync(self, enabled: bool) -> None:
        self._split_scroll_sync = bool(enabled)

    def _on_raw_scrolled(self, value: int) -> None:
        if (
            not self._split_scroll_sync
            or self.mode != "split"
            or self._syncing_scroll
            or not self.preview_editor.isVisible()
        ):
            return
        src_sb = self.raw_editor.verticalScrollBar()
        dst_sb = self.preview_editor.verticalScrollBar()
        src_max = src_sb.maximum()
        dst_max = dst_sb.maximum()
        if src_max <= 0 or dst_max <= 0:
            return
        self._syncing_scroll = True
        try:
            dst_sb.setValue(round((value / src_max) * dst_max))
        finally:
            self._syncing_scroll = False

    def _on_preview_scrolled(self, value: int) -> None:
        if (
            not self._split_scroll_sync
            or self.mode != "split"
            or self._syncing_scroll
            or not self.preview_editor.isVisible()
        ):
            return
        src_sb = self.preview_editor.verticalScrollBar()
        dst_sb = self.raw_editor.verticalScrollBar()
        src_max = src_sb.maximum()
        dst_max = dst_sb.maximum()
        if src_max <= 0 or dst_max <= 0:
            return
        self._syncing_scroll = True
        try:
            dst_sb.setValue(round((value / src_max) * dst_max))
        finally:
            self._syncing_scroll = False

    def refresh_split_preview(self) -> None:
        """Render current raw markdown into the read-only split preview pane."""
        if self.mode != "split":
            return
        md_text = self.raw_editor.toPlainText()
        sb = self.preview_editor.verticalScrollBar()
        prev_val = sb.value()
        prev_max = sb.maximum()
        ratio = (prev_val / prev_max) if prev_max > 0 else 0.0

        markdown_to_document(
            md_text,
            self.preview_editor.document(),
            self._palette,
            self._typo,
            base_dir=self.effective_base_dir(),
        )
        new_max = sb.maximum()
        self._syncing_scroll = True
        try:
            if prev_val > 0 and new_max > 0:
                sb.setValue(round(ratio * new_max))
            else:
                self.preview_editor.moveCursor(QTextCursor.MoveOperation.Start)
                sb.setValue(0)
        finally:
            self._syncing_scroll = False

    # ------------------------------------------------------------------
    # Change Tracking & Mode Switching
    # ------------------------------------------------------------------

    def mark_modified_from_find_replace(self) -> None:
        if self.mode in ("raw", "split"):
            self._raw_dirty_since_sync = True
            if self.mode == "split":
                self._split_preview_timer.start()
        else:
            self._wysiwyg_dirty_since_sync = True
        if not self._non_markdown:
            self._tag_refresh_timer.start()
        self.set_dirty(True)
        self.content_changed.emit()

    def _on_wysiwyg_changed(self) -> None:
        if self._suppress_change_signals:
            return
        self._wysiwyg_dirty_since_sync = True
        self.is_sample = False
        if not self._non_markdown:
            self._tag_refresh_timer.start()
        self.set_dirty(True)
        self.content_changed.emit()

    def _on_raw_changed(self) -> None:
        if self._suppress_change_signals:
            return
        self._raw_dirty_since_sync = True
        self.is_sample = False
        if self.mode == "split":
            self._split_preview_timer.start()
        if not self._non_markdown:
            self._tag_refresh_timer.start()
        self.set_dirty(True)
        self.content_changed.emit()

    def current_markdown(self) -> str:
        if self._non_markdown:
            if self._raw_dirty_since_sync:
                self._canonical_md = self.raw_editor.toPlainText()
                self._raw_dirty_since_sync = False
            return self._canonical_md
        if self.mode in ("wysiwyg", "read"):
            if self._wysiwyg_dirty_since_sync:
                body_md = document_to_markdown(self.wysiwyg_editor.document())
                self._canonical_md = combine_frontmatter(self._frontmatter_raw, body_md)
                self._wysiwyg_dirty_since_sync = False
            return self._canonical_md
        if self._raw_dirty_since_sync:
            raw_text = self.raw_editor.toPlainText()
            self._canonical_md = raw_text
            self._frontmatter_raw, _ = split_frontmatter(raw_text)
            self._raw_dirty_since_sync = False
        return self._canonical_md

    def exportable_markdown(self) -> str:
        """Return fenced code block Markdown when exporting/printing a code file (.sql/.py)."""
        text = self.current_markdown()
        if self.is_code_file():
            return f"```{self.code_language}\n{text}\n```\n"
        return text

    def current_plain_text(self) -> str:
        if self._non_markdown:
            return self.current_markdown()
        if self.mode in ("raw", "split"):
            tmp = QTextDocument()
            markdown_to_document(
                self.current_markdown(),
                tmp,
                self._palette,
                self._typo,
                base_dir=self.effective_base_dir(),
            )
            return document_to_plain_text(tmp)
        return document_to_plain_text(self.wysiwyg_editor.document())

    def load_markdown(
        self,
        md_text: str,
        file_path: Optional[Path] = None,
        display_override: Optional[str] = None,
        suggested_save_path: Optional[Path] = None,
        is_sample: bool = False,
        is_preview: bool = False,
        mark_dirty: bool = False,
        file_encoding: str = "utf-8",
        file_line_ending: str = "\n",
        source_import_path: Optional[Path] = None,
    ) -> None:
        ext = file_path.suffix.lower() if file_path is not None else ""
        lang = CODE_EXT_TO_LANG.get(ext, "") if file_path is not None else ""
        is_md = file_path is None or ext in MARKDOWN_EXTENSIONS
        keep_read = bool((not is_md) and self._non_markdown and self.mode == "read")

        self.file_path = file_path
        self.suggested_save_path = suggested_save_path
        self.source_import_path = source_import_path
        self.display_name_override = display_override
        self.is_sample = is_sample
        self.is_preview = bool(
            is_preview and not mark_dirty and (file_path is not None or suggested_save_path is not None)
        )
        self.code_language = lang
        self._non_markdown = not is_md
        self.file_encoding = (file_encoding or "utf-8").lower()
        self.file_line_ending = "\r\n" if file_line_ending == "\r\n" else "\n"
        self._canonical_md = md_text
        self._frontmatter_raw = None if self._non_markdown else split_frontmatter(md_text)[0]
        self._wysiwyg_dirty_since_sync = False
        self._raw_dirty_since_sync = False

        base_dir = self.effective_base_dir()
        self.wysiwyg_editor.set_base_dir(base_dir)
        self.preview_editor.set_base_dir(base_dir)

        self._suppress_change_signals = True
        try:
            syntax_lang = lang or ("plain" if self._non_markdown else "markdown")
            self.raw_editor.set_syntax_language(syntax_lang)
            self.raw_editor.setPlainText(md_text)
            self.raw_editor.document().clearUndoRedoStacks()
            self.raw_editor.moveCursor(QTextCursor.MoveOperation.Start)
            self.raw_editor.verticalScrollBar().setValue(0)

            if self._non_markdown:
                self.mode = "read" if keep_read else "raw"
                self.preview_editor.hide()
                self.raw_editor.setReadOnly(self.mode == "read")
                self.stack.setCurrentWidget(self.split_splitter)
            else:
                self.raw_editor.setReadOnly(False)
                markdown_to_document(
                    md_text,
                    self.wysiwyg_editor.document(),
                    self._palette,
                    self._typo,
                    base_dir=base_dir,
                )
                self.wysiwyg_editor.document().clearUndoRedoStacks()
                self.wysiwyg_editor.moveCursor(QTextCursor.MoveOperation.Start)
                self.wysiwyg_editor.verticalScrollBar().setValue(0)

                if self.mode == "split":
                    markdown_to_document(
                        md_text,
                        self.preview_editor.document(),
                        self._palette,
                        self._typo,
                        base_dir=base_dir,
                    )
                    self.preview_editor.document().clearUndoRedoStacks()
                    self.preview_editor.moveCursor(QTextCursor.MoveOperation.Start)
                    self.preview_editor.verticalScrollBar().setValue(0)
        finally:
            self._suppress_change_signals = False

        self._update_tag_bar_visibility()
        self.tag_bar.set_read_only(self.mode == "read")
        self._sync_tag_bar()
        self.record_disk_signature()
        self.is_dirty = mark_dirty
        self.dirty_changed.emit(mark_dirty)

    def set_mode(self, new_mode: str) -> None:
        if new_mode not in ("wysiwyg", "raw", "split", "read"):
            return
        if self._non_markdown:
            target_mode = "read" if new_mode == "read" else "raw"
            self.mode = target_mode
            self.preview_editor.hide()
            self.raw_editor.setReadOnly(target_mode == "read")
            self._update_tag_bar_visibility()
            self.stack.setCurrentWidget(self.split_splitter)
            return

        if new_mode == self.mode:
            self._update_tag_bar_visibility()
            self.tag_bar.set_read_only(self.mode == "read")
            return

        md_text = self.current_markdown()
        was_dirty = self.is_dirty
        prev_mode = self.mode
        prev_block = self.active_editor().textCursor().blockNumber()
        self.mode = new_mode

        self._suppress_change_signals = True
        try:
            if new_mode in ("raw", "split"):
                self.raw_editor.setReadOnly(False)
                if prev_mode not in ("raw", "split"):
                    self.raw_editor.setPlainText(md_text)
                    self.raw_editor.document().clearUndoRedoStacks()
                    self._raw_dirty_since_sync = False
                    blk = self.raw_editor.document().findBlockByNumber(
                        min(prev_block, max(0, self.raw_editor.document().blockCount() - 1))
                    )
                    if blk.isValid():
                        self.raw_editor.setTextCursor(QTextCursor(blk))
                        self.raw_editor.ensureCursorVisible()

                if new_mode == "split":
                    self.preview_editor.set_base_dir(self.effective_base_dir())
                    self.preview_editor.show()
                    self.refresh_split_preview()
                    if not self._split_initialized:
                        half = max(240, self.width() // 2)
                        self.split_splitter.setSizes([half, half])
                        self._split_initialized = True
                else:
                    self.preview_editor.hide()

                self.stack.setCurrentWidget(self.split_splitter)
            else:
                self.preview_editor.hide()
                if prev_mode in ("raw", "split"):
                    markdown_to_document(
                        md_text,
                        self.wysiwyg_editor.document(),
                        self._palette,
                        self._typo,
                        base_dir=self.effective_base_dir(),
                    )
                    self.wysiwyg_editor.document().clearUndoRedoStacks()
                    self._wysiwyg_dirty_since_sync = False
                    blk = self.wysiwyg_editor.document().findBlockByNumber(
                        min(prev_block, max(0, self.wysiwyg_editor.document().blockCount() - 1))
                    )
                    if blk.isValid():
                        self.wysiwyg_editor.setTextCursor(QTextCursor(blk))
                        self.wysiwyg_editor.ensureCursorVisible()
                self.wysiwyg_editor.setReadOnly(new_mode == "read")
                self.stack.setCurrentWidget(self.wysiwyg_editor)
        finally:
            self._suppress_change_signals = False

        self._update_tag_bar_visibility()
        self.tag_bar.set_read_only(self.mode == "read")
        self._sync_tag_bar()
        self.is_dirty = was_dirty

    def apply_theme_and_typography(
        self,
        palette: ThemePalette,
        typo: TypographyConfig,
        width_mode: str,
        auto_markdown: bool,
        rerender: bool = True,
    ) -> None:
        self._palette = palette
        self._typo = typo
        self._width_mode = width_mode
        self._auto_markdown = auto_markdown

        was_dirty = self.is_dirty
        active = self.active_editor()
        sb = active.verticalScrollBar()
        prev_scroll = sb.value()
        prev_max = sb.maximum()
        scroll_ratio = (prev_scroll / prev_max) if prev_max > 0 else 0.0
        cur = active.textCursor()
        cur_block = cur.blockNumber()
        cur_offset = cur.positionInBlock()

        self._suppress_change_signals = True
        try:
            self.tag_bar.apply_palette(palette)
            self.wysiwyg_editor.set_theme_and_typography(
                palette, typo, width_mode, auto_markdown
            )
            self.preview_editor.set_theme_and_typography(
                palette, typo, width_mode, False
            )
            self.raw_editor.set_theme_and_typography(palette, typo)

            if rerender and not self._non_markdown:
                md_text = self.current_markdown()
                markdown_to_document(
                    md_text,
                    self.wysiwyg_editor.document(),
                    palette,
                    typo,
                    base_dir=self.effective_base_dir(),
                )
                self._wysiwyg_dirty_since_sync = False
                if self.mode == "split":
                    self.refresh_split_preview()

                target_ed = self.active_editor()
                blk = target_ed.document().findBlockByNumber(cur_block)
                if blk.isValid():
                    new_cur = QTextCursor(blk)
                    move_n = min(cur_offset, max(0, len(blk.text())))
                    if move_n > 0:
                        new_cur.movePosition(
                            QTextCursor.MoveOperation.Right,
                            QTextCursor.MoveMode.MoveAnchor,
                            move_n,
                        )
                    target_ed.setTextCursor(new_cur)

                target_sb = target_ed.verticalScrollBar()
                if prev_scroll > 0 and target_sb.maximum() > 0:
                    target_sb.setValue(round(scroll_ratio * target_sb.maximum()))
        finally:
            self._suppress_change_signals = False

        self.is_dirty = was_dirty

    def get_toc_and_stats(self) -> tuple[list[TocEntry], int, DocumentStats]:
        if self.is_code_file():
            raw_text = self.raw_editor.toPlainText()
            return (
                extract_code_toc(raw_text, self.code_language),
                self.raw_editor.textCursor().blockNumber(),
                compute_stats(raw_text),
            )
        if self._non_markdown:
            raw_text = self.raw_editor.toPlainText()
            return (
                [],
                self.raw_editor.textCursor().blockNumber(),
                compute_stats(raw_text),
            )
        if self.mode in ("raw", "split"):
            raw_text = self.raw_editor.toPlainText()
            return (
                extract_toc_from_markdown(raw_text),
                self.raw_editor.textCursor().blockNumber(),
                compute_stats(raw_text),
            )
        doc = self.wysiwyg_editor.document()
        return (
            extract_toc_from_document(doc),
            self.wysiwyg_editor.textCursor().blockNumber(),
            compute_stats(doc.toPlainText()),
        )
