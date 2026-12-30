"""Main application window for Maru Note (마루 노트) v0.9.0."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from PySide6.QtCore import QEvent, QEventLoop, QFileSystemWatcher, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QMouseEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from md_editor import (
    __app_display_name__,
    __app_name__,
    __github_repo__,
    __license__,
    __privacy_url__,
    __publisher__,
    __releases_url__,
    __store_url__,
    __version__,
)
from md_editor.compare_tab import CompareTab
from md_editor.dialogs import (
    ComparePickerDialog,
    LinkDialog,
    SettingsDialog,
    ShortcutsDialog,
    TableDialog,
    TagHashReportDialog,
    UpdateDialog,
)
from md_editor.doc_importer import (
    ALL_OPEN_EXTENSIONS,
    CONVERTIBLE_EXTENSIONS,
    DocImportError,
    encoding_display_label,
    import_document_to_markdown,
    read_text_with_meta,
    write_text_with_meta,
)
from md_editor.document_tab import DocumentTab
from md_editor.draft_store import DraftStore
from md_editor.exporter import (
    export_docx,
    export_html,
    export_pdf,
    export_txt,
    print_document,
)
from md_editor.find_replace_bar import FindReplaceBar
from md_editor.icons import make_app_icon, make_file_ext_icon, make_icon
from md_editor.md_codec import TypographyConfig
from md_editor.md_tags import (
    DocumentTagSummary,
    analyze_markdown_tags_and_hashes,
    scan_folder_markdown_summaries,
)
from md_editor.office_viewer import (
    OFFICE_PPT_EXTENSIONS,
    OFFICE_VIEWER_EXTENSIONS,
    OfficePdfConversionError,
    OfficePdfResult,
    convert_office_to_pdf,
    detect_office_pdf_backend,
    lookup_cached_office_pdf,
)
from md_editor.pdf_importer import pdf_bytes_to_markdown
from md_editor.pdf_tab import PdfTab
from md_editor.raw_editor import RawMarkdownEditor
from md_editor.settings_manager import SettingsManager
from md_editor.themes import ThemePalette, build_app_qss, get_palette
from md_editor.toc_panel import TocPanel, reveal_in_file_manager
from md_editor.updater import (
    ReleaseInfo,
    UpdateCheckWorker,
    format_file_size,
    is_msix_package,
    is_newer_version,
)
from md_editor.wysiwyg_editor import WysiwygEditor

PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
SAMPLE_WELCOME_PATH = PROJECT_ROOT / "sample_welcome.md"


class _DocumentTabBar(QTabBar):
    """Bottom tab bar supporting middle-click close."""

    middle_clicked = Signal(int)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            idx = self.tabAt(event.position().toPoint())
            if idx >= 0:
                self.middle_clicked.emit(idx)
                event.accept()
                return
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    """Unified multi-tab WYSIWYG / Raw / Split / Read desktop viewer and editor."""

    def __init__(
        self,
        settings: Optional[SettingsManager] = None,
        initial_file: Optional[str | Path] = None,
        initial_files: Optional[list[str | Path]] = None,
    ) -> None:
        super().__init__()
        self.settings = settings or SettingsManager()
        self.draft_store = DraftStore(self.settings.settings_path.parent / "drafts")
        self._tabs: list[DocumentTab] = []
        self._untitled_seq: int = 1
        self._icon_specs: list[tuple[QToolButton, str, bool]] = []
        self._saving_paths: set[str] = set()
        self._is_focus_mode: bool = False
        self._focus_prev_state: dict[str, bool] = {}

        self._palette: ThemePalette = get_palette(self.settings.get("theme", "light"))
        self._typo: TypographyConfig = self._build_typo_config()

        self.setWindowIcon(make_app_icon())

        self._update_timer = QTimer(self)
        self._update_timer.setSingleShot(True)
        self._update_timer.setInterval(200)
        self._update_timer.timeout.connect(self._refresh_toc_and_stats)

        self._session_save_timer = QTimer(self)
        self._session_save_timer.setSingleShot(True)
        self._session_save_timer.setInterval(2000)
        self._session_save_timer.timeout.connect(self._save_session)

        self._auto_save_timer = QTimer(self)
        self._auto_save_timer.setSingleShot(True)
        self._auto_save_timer.setInterval(2500)
        self._auto_save_timer.timeout.connect(self._run_auto_save)

        self._file_watcher = QFileSystemWatcher(self)
        self._file_watcher.fileChanged.connect(self._on_watched_file_changed)

        self.setAcceptDrops(True)
        self._setup_ui()
        self._setup_menus()
        self._setup_shortcuts()
        self._apply_settings_to_ui(rerender_document=False)

        geom = self.settings.get("window_geometry")
        if isinstance(geom, list) and len(geom) == 2:
            self.resize(int(geom[0]), int(geom[1]))
        else:
            self.resize(1240, 820)

        # Gather explicit startup paths
        startup_paths: list[Path] = []
        for candidate in list(initial_files or []) + ([initial_file] if initial_file else []):
            if candidate:
                p = Path(candidate).resolve()
                if p not in startup_paths:
                    startup_paths.append(p)

        opened_any = False
        if startup_paths:
            for p in startup_paths:
                if self.open_file(p):
                    opened_any = True
            if not opened_any:
                self.load_sample_welcome()
        else:
            if self.settings.get("restore_session", True) and self._restore_session_if_available():
                opened_any = True
            else:
                self.load_sample_welcome()

        # Restore sidebar active tab & initial folder
        last_folder = self.settings.get("last_folder", "")
        if last_folder and Path(last_folder).is_dir():
            self.toc_panel.set_folder(Path(last_folder))
        elif self.current_file is not None:
            self.toc_panel.set_folder(self.current_file.parent)
        self.toc_panel.set_active_tab(self.settings.get("sidebar_tab", "toc"))
        if self.toc_panel.active_tab() == "tags":
            self._refresh_sidebar_tags()
        self.toc_panel.highlight_active_file(self.current_file)

        self._startup_update_worker: Optional[UpdateCheckWorker] = None
        self._pending_update_release: Optional[ReleaseInfo] = None
        if (
            self.settings.get("check_updates_on_startup", True)
            and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
            and not is_msix_package()
        ):
            QTimer.singleShot(1500, self._start_silent_update_check)

    # ------------------------------------------------------------------
    # Active-Tab Convenience Properties
    # ------------------------------------------------------------------

    @property
    def current_tab(self) -> DocumentTab:
        idx = self.tab_bar.currentIndex()
        if 0 <= idx < len(self._tabs):
            return self._tabs[idx]
        if self._tabs:
            return self._tabs[0]
        return self._create_tab(activate=True)

    @property
    def wysiwyg_editor(self) -> WysiwygEditor:
        return self.current_tab.wysiwyg_editor

    @property
    def raw_editor(self) -> RawMarkdownEditor:
        tab = self.current_tab
        if tab.is_compare_tab or tab.is_pdf_tab:
            return tab.active_editor()
        return tab.raw_editor

    @property
    def current_file(self) -> Optional[Path]:
        return self.current_tab.file_path

    @property
    def is_dirty(self) -> bool:
        return self.current_tab.is_dirty

    @is_dirty.setter
    def is_dirty(self, value: bool) -> None:
        self.current_tab.set_dirty(bool(value))

    @property
    def mode(self) -> str:
        return self.current_tab.mode

    @property
    def is_focus_mode(self) -> bool:
        return self._is_focus_mode

    def _build_typo_config(self) -> TypographyConfig:
        return TypographyConfig(
            font_family=self.settings.get("font_family", "Noto Sans CJK KR"),
            code_font_family=self.settings.get("code_font_family", "Noto Sans Mono CJK KR"),
            font_size=int(self.settings.get("font_size", 14)),
            line_height=float(self.settings.get("line_height", 1.65)),
            zoom_percent=int(self.settings.get("zoom_percent", 100)),
        )

    # ------------------------------------------------------------------
    # UI Setup
    # ------------------------------------------------------------------

    @staticmethod
    def _make_divider() -> QFrame:
        div = QFrame()
        div.setObjectName("ToolbarDivider")
        div.setFrameShape(QFrame.Shape.VLine)
        return div

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. Header Bar (Pure SVG Icon Toolbar + Capsule Mode Switcher)
        self.header_bar = QWidget()
        self.header_bar.setObjectName("HeaderBar")
        h_layout = QHBoxLayout(self.header_bar)
        h_layout.setContentsMargins(10, 6, 10, 6)
        h_layout.setSpacing(4)

        def _hdr_btn(
            icon_name: str,
            tip: str,
            callback=None,
            checkable: bool = False,
            text: str = "",
        ) -> QToolButton:
            b = QToolButton()
            b.setObjectName("HeaderIconBtn")
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setIconSize(QSize(17, 17))
            if text:
                b.setText(text)
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            else:
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            if callback is not None:
                b.clicked.connect(callback)
            self._icon_specs.append((b, icon_name, checkable))
            return b

        self.toc_toggle_btn = _hdr_btn(
            "sidebar", "사이드바 (목차 · 폴더) 열기/닫기 (Ctrl+Shift+O)", self._on_toc_toggled, checkable=True
        )
        self.toc_toggle_btn.setChecked(bool(self.settings.get("show_toc", True)))

        self.new_btn = _hdr_btn("file_plus", "새 문서 탭 열기 (Ctrl+T / Ctrl+N)", self.new_document)
        self.open_btn = _hdr_btn("folder_open", "파일 열기 — MD·TXT·SQL·Python·BAT·JSON·PDF·Word(.doc/.docx)·PPT(.ppt/.pptx)·HTML·CSV/TSV (Ctrl+O)", self.open_file_dialog)
        self.save_btn = _hdr_btn("save", "저장 (Ctrl+S) / 다른 이름으로 저장 (Ctrl+Shift+S)", lambda: self.save_file())

        self.file_title_label = QLabel("새 문서")
        self.file_title_label.setObjectName("FileTitleLabel")
        self.dirty_badge = QLabel("●")
        self.dirty_badge.setObjectName("DirtyBadge")
        self.dirty_badge.setToolTip("저장되지 않은 변경사항이 있습니다")
        self.dirty_badge.hide()

        self.btn_pin_preview = QToolButton()
        self.btn_pin_preview.setObjectName("PreviewPinBtn")
        self.btn_pin_preview.setText("탭에 고정")
        self.btn_pin_preview.setToolTip(
            "현재 미리보기 탭을 고정합니다 (폴더/태그 더블클릭 · '열기' · 탭 더블클릭 · 편집 시 자동 고정)"
        )
        self.btn_pin_preview.clicked.connect(lambda: self.pin_preview_tab())
        self.btn_pin_preview.hide()

        self.fav_btn = QToolButton()
        self.fav_btn.setObjectName("FavStarBtn")
        self.fav_btn.setCheckable(True)
        self.fav_btn.setIconSize(QSize(16, 16))
        self.fav_btn.setToolTip("현재 문서를 즐겨찾기에 추가")
        self.fav_btn.clicked.connect(self.toggle_current_file_favorite)

        # Mode Switcher (4 modes: 편집 / 원문 / 분할 / 읽기)
        self.mode_switcher = QFrame()
        self.mode_switcher.setObjectName("ModeSwitcher")
        m_layout = QHBoxLayout(self.mode_switcher)
        m_layout.setContentsMargins(2, 2, 2, 2)
        m_layout.setSpacing(2)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)

        self.btn_mode_wysiwyg = QPushButton("편집")
        self.btn_mode_raw = QPushButton("원문")
        self.btn_mode_split = QPushButton("분할")
        self.btn_mode_read = QPushButton("읽기")
        for btn, m_key, tip in (
            (self.btn_mode_wysiwyg, "wysiwyg", "메모장처럼 바로 보이는 위지윅 편집 모드"),
            (self.btn_mode_raw, "raw", "마크다운 원문 소스 편집 모드"),
            (self.btn_mode_split, "split", "왼쪽 원문 + 오른쪽 실시간 미리보기 분할 모드"),
            (self.btn_mode_read, "read", "깔끔한 읽기 전용 뷰어 모드"),
        ):
            btn.setObjectName("ModePill")
            btn.setCheckable(True)
            btn.setToolTip(tip)
            self.mode_group.addButton(btn)
            m_layout.addWidget(btn)
            btn.clicked.connect(lambda _chk, k=m_key: self.set_mode(k))
        self.btn_mode_wysiwyg.setChecked(True)

        self.btn_split_sync = QToolButton()
        self.btn_split_sync.setObjectName("SplitSyncBtn")
        self.btn_split_sync.setCheckable(True)
        self.btn_split_sync.setText("동기화")
        self.btn_split_sync.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_split_sync.setIconSize(QSize(14, 14))
        self.btn_split_sync.setChecked(bool(self.settings.get("split_scroll_sync", False)))
        self.btn_split_sync.setToolTip("분할 보기 스크롤 동기화 켜기/끄기 (끄면 마우스를 올린 창만 독립 이동)")
        self.btn_split_sync.toggled.connect(self._on_split_scroll_sync_toggled)
        self.btn_split_sync.hide()

        self.find_btn = _hdr_btn("search", "찾기 / 바꾸기 (Ctrl+F)", lambda: self.open_find_bar(replace=False))
        self.compare_btn = _hdr_btn("compare", "파일 비교 탭 열기 (Ctrl+Shift+D)", lambda: self.open_compare_dialog())

        self.export_btn = _hdr_btn("download", "내보내기 / 인쇄", text="내보내기")
        self.export_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        export_menu = QMenu(self.export_btn)
        export_menu.addAction("HTML 파일(.html)로 내보내기...", self.export_to_html)
        export_menu.addSeparator()
        export_menu.addAction("인쇄...", self.print_current_document)
        self.export_btn.setMenu(export_menu)

        self.focus_btn = _hdr_btn("maximize", "집중 모드 전환 (F11 / Esc)", self._on_focus_btn_clicked, checkable=True)
        self.settings_btn = _hdr_btn("settings", "글꼴, 줄간격, 편집 설정 (Ctrl+,)", self.open_settings_dialog)

        self.theme_btn = _hdr_btn("sun", "화면 테마 선택 (라이트 · 세피아 · 다크 / Ctrl+Shift+T)")
        self.theme_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        theme_menu = QMenu(self.theme_btn)
        self._theme_action_group = QActionGroup(self)
        self._theme_action_group.setExclusive(True)
        self._theme_actions: dict[str, QAction] = {}
        for t_key, t_label in (
            ("light", "라이트 테마 (맑은 종이)"),
            ("sepia", "세피아 테마 (따뜻한 종이)"),
            ("dark", "다크 테마 (차분한 차콜)"),
        ):
            act = theme_menu.addAction(t_label)
            act.setCheckable(True)
            act.triggered.connect(lambda _chk=False, k=t_key: self.set_theme(k))
            self._theme_action_group.addAction(act)
            self._theme_actions[t_key] = act
        self.theme_btn.setMenu(theme_menu)

        h_layout.addWidget(self.toc_toggle_btn)
        h_layout.addWidget(self._make_divider())
        h_layout.addWidget(self.new_btn)
        h_layout.addWidget(self.open_btn)
        h_layout.addWidget(self.save_btn)
        h_layout.addSpacing(8)
        h_layout.addWidget(self.file_title_label)
        h_layout.addWidget(self.dirty_badge)
        h_layout.addWidget(self.btn_pin_preview)
        h_layout.addWidget(self.fav_btn)
        h_layout.addStretch(1)
        h_layout.addWidget(self.mode_switcher)
        h_layout.addWidget(self.btn_split_sync)
        h_layout.addStretch(1)
        h_layout.addWidget(self.find_btn)
        h_layout.addWidget(self.compare_btn)
        h_layout.addWidget(self.export_btn)
        h_layout.addWidget(self._make_divider())
        h_layout.addWidget(self.focus_btn)
        h_layout.addWidget(self.settings_btn)
        h_layout.addWidget(self.theme_btn)
        main_layout.addWidget(self.header_bar)

        # 2. Formatting Bar (Pure-SVG Icon Toolbar with Dividers)
        self.format_bar = QWidget()
        self.format_bar.setObjectName("FormatBar")
        f_layout = QHBoxLayout(self.format_bar)
        f_layout.setContentsMargins(12, 4, 12, 4)
        f_layout.setSpacing(3)

        def _fmt_icon_btn(
            icon_name: str, tip: str, callback, checkable: bool = False
        ) -> QToolButton:
            b = QToolButton()
            b.setObjectName("FormatIconBtn")
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setIconSize(QSize(17, 17))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.clicked.connect(callback)
            f_layout.addWidget(b)
            self._icon_specs.append((b, icon_name, checkable))
            return b

        self.btn_undo = _fmt_icon_btn("undo", "실행 취소 (Ctrl+Z)", lambda: self._dispatch_edit("undo"))
        self.btn_redo = _fmt_icon_btn("redo", "다시 실행 (Ctrl+Y)", lambda: self._dispatch_edit("redo"))
        f_layout.addWidget(self._make_divider())

        self.heading_combo = QComboBox()
        self.heading_combo.addItem("본문", 0)
        self.heading_combo.addItem("제목 1", 1)
        self.heading_combo.addItem("제목 2", 2)
        self.heading_combo.addItem("제목 3", 3)
        self.heading_combo.addItem("제목 4", 4)
        self.heading_combo.setMinimumWidth(84)
        self.heading_combo.setToolTip("문단 스타일 선택 (Ctrl+0 ~ Ctrl+4)")
        self.heading_combo.activated.connect(self._on_heading_combo_activated)
        f_layout.addWidget(self.heading_combo)
        f_layout.addWidget(self._make_divider())

        self.btn_bold = _fmt_icon_btn("bold", "굵게 (Ctrl+B)", lambda: self._active_editor().toggle_bold(), True)
        self.btn_italic = _fmt_icon_btn("italic", "기울임 (Ctrl+I)", lambda: self._active_editor().toggle_italic(), True)
        self.btn_underline = _fmt_icon_btn("underline", "밑줄 (Ctrl+U)", lambda: self._active_editor().toggle_underline(), True)
        self.btn_strike = _fmt_icon_btn("strikethrough", "취소선 (Ctrl+Shift+X)", lambda: self._active_editor().toggle_strikethrough(), True)
        self.btn_highlight = _fmt_icon_btn("highlighter", "형광펜 강조 ==텍스트== (Ctrl+Shift+H)", lambda: self._active_editor().toggle_highlight(), True)
        self.btn_inline_code = _fmt_icon_btn("code", "인라인 코드 (Ctrl+`)", lambda: self._active_editor().toggle_inline_code(), True)
        self.btn_clear_format = _fmt_icon_btn("remove_format", "서식 지우기 (Ctrl+\\)", lambda: self._active_editor().clear_formatting())
        f_layout.addWidget(self._make_divider())

        self.btn_bullet = _fmt_icon_btn("list", "글머리 기호 목록", lambda: self._active_editor().toggle_bullet_list(), True)
        self.btn_numbered = _fmt_icon_btn("list_ordered", "번호 매기기 목록", lambda: self._active_editor().toggle_numbered_list(), True)
        self.btn_checklist = _fmt_icon_btn("check_square", "체크리스트 (Ctrl+Shift+C)", lambda: self._active_editor().toggle_checklist(), True)
        f_layout.addWidget(self._make_divider())

        self.btn_quote = _fmt_icon_btn("quote", "인용구 (>)", lambda: self._active_editor().toggle_blockquote(), True)
        self.btn_codeblock = _fmt_icon_btn("code_block", "코드 블록 삽입", lambda: self._active_editor().insert_code_block(""))
        self.btn_table = _fmt_icon_btn("table", "표 삽입", self.prompt_insert_table)
        self.btn_hr = _fmt_icon_btn("minus", "구분선 삽입", lambda: self._active_editor().insert_horizontal_rule())
        f_layout.addWidget(self._make_divider())

        self.btn_link = _fmt_icon_btn("link", "링크 삽입 (Ctrl+K)", self.prompt_insert_link)
        self.btn_image = _fmt_icon_btn("image", "이미지 파일 삽입", self.prompt_insert_image)
        f_layout.addStretch(1)
        main_layout.addWidget(self.format_bar)

        # 3. Find & Replace Bar (hidden by default)
        self.find_bar = FindReplaceBar(self)
        self.find_bar.document_modified.connect(self._on_find_replace_modified)
        main_layout.addWidget(self.find_bar)

        # 4. Main Workspace Splitter (Sidebar [TOC|Folder] + [External Banner + Tabbed Document Stack])
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        self.toc_panel = TocPanel(settings=self.settings)
        self.toc_panel.heading_clicked.connect(self._on_toc_heading_clicked)
        self.toc_panel.close_requested.connect(lambda: self._set_toc_visible(False))
        self.toc_panel.file_selected.connect(self.open_file)
        self.toc_panel.file_preview_requested.connect(
            lambda path_str: self.open_file(path_str, preview=True)
        )
        self.toc_panel.folder_open_requested.connect(self.open_folder_dialog)
        self.toc_panel.sidebar_tab_changed.connect(self._on_sidebar_tab_changed)
        self.toc_panel.explorer_meta_changed.connect(self._refresh_all_tab_titles)
        self.toc_panel.favorites_changed.connect(self._update_favorite_button_state)
        self.toc_panel.compare_with_current_requested.connect(self._compare_explorer_file_with_current)
        self.toc_panel.compare_file_requested.connect(self._compare_explorer_file_with_picker)
        self.toc_panel.tag_report_requested.connect(self.open_tag_hash_report_dialog)
        self.toc_panel.folder_tag_report_requested.connect(
            lambda p: self.open_tag_hash_report_dialog(folder=Path(p))
        )
        self.toc_panel.tag_refresh_requested.connect(self._refresh_sidebar_tags)
        self.toc_panel.open_tab_focus_requested.connect(self._focus_open_tab_by_title)
        self.toc_panel.files_compare_requested.connect(
            lambda p1, p2: self.open_compare_tab(left_path=Path(p1), right_path=Path(p2))
        )
        self.splitter.addWidget(self.toc_panel)

        right_container = QWidget()
        rc_layout = QVBoxLayout(right_container)
        rc_layout.setContentsMargins(0, 0, 0, 0)
        rc_layout.setSpacing(0)

        # Startup / background update notification banner (hidden by default)
        self.update_banner = QFrame()
        self.update_banner.setObjectName("UpdateBanner")
        ub_layout = QHBoxLayout(self.update_banner)
        ub_layout.setContentsMargins(12, 5, 10, 5)
        ub_layout.setSpacing(8)
        self.update_banner_label = QLabel("")
        self.update_banner_label.setObjectName("UpdateBannerLabel")
        self.btn_open_update_banner = QPushButton("업데이트 확인 / 설치")
        self.btn_open_update_banner.setObjectName("AccentButton")
        self.btn_open_update_banner.clicked.connect(self._on_update_banner_clicked)
        self.btn_dismiss_update_banner = QPushButton("닫기")
        self.btn_dismiss_update_banner.clicked.connect(self.update_banner.hide)
        ub_layout.addWidget(self.update_banner_label, 1)
        ub_layout.addWidget(self.btn_open_update_banner)
        ub_layout.addWidget(self.btn_dismiss_update_banner)
        self.update_banner.hide()
        rc_layout.addWidget(self.update_banner)

        # External file change notification banner (hidden by default)
        self.external_change_banner = QFrame()
        self.external_change_banner.setObjectName("ExternalChangeBanner")
        eb_layout = QHBoxLayout(self.external_change_banner)
        eb_layout.setContentsMargins(12, 5, 10, 5)
        eb_layout.setSpacing(8)
        self.external_change_label = QLabel("")
        self.external_change_label.setObjectName("ExternalChangeLabel")
        self.btn_reload_external = QPushButton("다시 불러오기")
        self.btn_reload_external.clicked.connect(self._on_external_primary_action)
        self.btn_dismiss_external = QPushButton("무시")
        self.btn_dismiss_external.clicked.connect(self._dismiss_external_banner)
        eb_layout.addWidget(self.external_change_label, 1)
        eb_layout.addWidget(self.btn_reload_external)
        eb_layout.addWidget(self.btn_dismiss_external)
        self.external_change_banner.hide()
        rc_layout.addWidget(self.external_change_banner)

        self.tabs_stack = QStackedWidget()
        rc_layout.addWidget(self.tabs_stack, 1)

        self.splitter.addWidget(right_container)
        self.splitter.setSizes([235, 1005])
        main_layout.addWidget(self.splitter, 1)

        # 5. Bottom Document Tab Strip (above Status Bar)
        self.bottom_tab_strip = QFrame()
        self.bottom_tab_strip.setObjectName("BottomTabStrip")
        tab_strip_layout = QHBoxLayout(self.bottom_tab_strip)
        tab_strip_layout.setContentsMargins(4, 0, 4, 0)
        tab_strip_layout.setSpacing(2)

        self.tab_bar = _DocumentTabBar()
        self.tab_bar.setObjectName("DocumentTabBar")
        self.tab_bar.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.tab_bar.setIconSize(QSize(14, 14))
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setMovable(True)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setElideMode(Qt.TextElideMode.ElideRight)
        self.tab_bar.setUsesScrollButtons(True)
        self.tab_bar.setDocumentMode(True)
        self.tab_bar.currentChanged.connect(self._on_tab_bar_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_tab)
        self.tab_bar.middle_clicked.connect(self.close_tab)
        self.tab_bar.tabBarDoubleClicked.connect(self._on_tab_bar_double_clicked)
        self.tab_bar.tabMoved.connect(self._on_tab_moved)
        self.tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tab_bar.customContextMenuRequested.connect(self._show_tab_context_menu)

        self.new_tab_btn = QToolButton()
        self.new_tab_btn.setObjectName("NewTabBtn")
        self.new_tab_btn.setText("+")
        self.new_tab_btn.setToolTip("새 문서 탭 추가 (Ctrl+T)")
        self.new_tab_btn.clicked.connect(self.new_document)

        tab_strip_layout.addWidget(self.tab_bar, 0)
        tab_strip_layout.addWidget(self.new_tab_btn, 0)
        tab_strip_layout.addStretch(1)
        main_layout.addWidget(self.bottom_tab_strip)

        # 6. Status Bar (including compact Zoom % widget)
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.status_mode_label = QLabel("모드: 위지윅 편집")
        self.status_stats_label = QLabel("글자: 0 (공백 제외 0) | 단어: 0 | 줄: 0 | 읽기: 0분")
        self.status_msg_label = QLabel(
            "드래그 앤 드롭으로 .md · .txt · .sql · .py · .bat · .json · .pdf · .docx · .html · .csv 파일을 열 수 있습니다"
        )
        self.status_msg_label.setTextFormat(Qt.TextFormat.PlainText)

        zoom_box = QWidget()
        zoom_layout = QHBoxLayout(zoom_box)
        zoom_layout.setContentsMargins(4, 0, 2, 0)
        zoom_layout.setSpacing(2)

        self.zoom_out_btn = QToolButton()
        self.zoom_out_btn.setObjectName("ZoomBtn")
        self.zoom_out_btn.setText("−")
        self.zoom_out_btn.setToolTip("화면 축소 (Ctrl+- / Ctrl+마우스 휠)")
        self.zoom_out_btn.clicked.connect(lambda: self.adjust_zoom(-10))

        self.zoom_percent_btn = QToolButton()
        self.zoom_percent_btn.setObjectName("ZoomLabelBtn")
        self.zoom_percent_btn.setText(f"{self._typo.zoom_percent}%")
        self.zoom_percent_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.zoom_percent_btn.setToolTip("화면 배율 선택 (50% ~ 250%)")
        zoom_menu = QMenu(self.zoom_percent_btn)
        for pct in (50, 75, 90, 100, 125, 150, 200, 250):
            label = f"{pct}% (기본)" if pct == 100 else f"{pct}%"
            zoom_menu.addAction(label, lambda _chk=False, v=pct: self.set_zoom_percent(v))
        self.zoom_percent_btn.setMenu(zoom_menu)

        self.zoom_in_btn = QToolButton()
        self.zoom_in_btn.setObjectName("ZoomBtn")
        self.zoom_in_btn.setText("+")
        self.zoom_in_btn.setToolTip("화면 확대 (Ctrl++ / Ctrl+마우스 휠)")
        self.zoom_in_btn.clicked.connect(lambda: self.adjust_zoom(10))

        zoom_layout.addWidget(self.zoom_out_btn)
        zoom_layout.addWidget(self.zoom_percent_btn)
        zoom_layout.addWidget(self.zoom_in_btn)

        sb.addWidget(self.status_mode_label)
        sb.addWidget(self.status_msg_label, 1)
        sb.addPermanentWidget(self.status_stats_label)
        sb.addPermanentWidget(zoom_box)

        self._set_toc_visible(bool(self.settings.get("show_toc", True)), save=False)

        # Create initial tab
        self._create_tab(activate=True)

    # ------------------------------------------------------------------
    # Menus & Shortcuts
    # ------------------------------------------------------------------

    def _setup_menus(self) -> None:
        mb = self.menuBar()

        # File Menu
        file_menu = mb.addMenu("파일(&F)")
        self._add_action(file_menu, "새 문서(&N)", "Ctrl+N", self.new_document)
        self._add_action(file_menu, "새 탭(&T)", "Ctrl+T", self.new_document)
        self._add_action(file_menu, "열기(&O)...", "Ctrl+O", self.open_file_dialog)
        self._add_action(file_menu, "폴더 열기...", None, self.open_folder_dialog)
        file_menu.addSeparator()
        self._add_action(file_menu, "파일 비교...", "Ctrl+Shift+D", self.open_compare_dialog)
        self._add_action(
            file_menu,
            "원문 ↔ 수정본 비교 (임시저장 · 공백/<br>)",
            "Ctrl+Alt+D",
            self.compare_current_with_disk_original,
        )
        self._add_action(file_menu, "문서별 태그·해시 출력...", "Ctrl+Shift+G", self.open_tag_hash_report_dialog)
        file_menu.addSeparator()

        self.recent_menu = file_menu.addMenu("최근 열어본 파일")
        self._rebuild_recent_menu()

        file_menu.addSeparator()
        self._add_action(file_menu, "저장(&S)", "Ctrl+S", lambda: self.save_file())
        self._add_action(file_menu, "다른 이름으로 저장(&A)...", "Ctrl+Shift+S", lambda: self.save_file_as())
        self.act_auto_save = file_menu.addAction("자동 저장")
        self.act_auto_save.setCheckable(True)
        self.act_auto_save.setChecked(bool(self.settings.get("auto_save", False)))
        self.act_auto_save.toggled.connect(self._on_auto_save_toggled)
        file_menu.addSeparator()
        self._add_action(file_menu, "HTML로 내보내기...", None, self.export_to_html)
        self._add_action(file_menu, "인쇄(&P)...", "Ctrl+P", self.print_current_document)
        file_menu.addSeparator()
        self._add_action(file_menu, "현재 탭 닫기(&W)", "Ctrl+W", lambda: self.close_tab())
        self._add_action(file_menu, "모든 탭 닫기", "Ctrl+Shift+W", self.close_all_tabs)
        self._add_action(file_menu, "종료(&Q)", "Ctrl+Q", self.close)

        # Edit Menu
        edit_menu = mb.addMenu("편집(&E)")
        act_undo = edit_menu.addAction("실행 취소\tCtrl+Z")
        act_undo.triggered.connect(lambda: self._dispatch_edit("undo"))
        act_redo = edit_menu.addAction("다시 실행\tCtrl+Y")
        act_redo.triggered.connect(lambda: self._dispatch_edit("redo"))
        edit_menu.addSeparator()
        act_cut = edit_menu.addAction("잘라내기\tCtrl+X")
        act_cut.triggered.connect(lambda: self._dispatch_edit("cut"))
        act_copy = edit_menu.addAction("복사\tCtrl+C")
        act_copy.triggered.connect(lambda: self._dispatch_edit("copy"))
        act_paste = edit_menu.addAction("붙여넣기\tCtrl+V")
        act_paste.triggered.connect(lambda: self._dispatch_edit("paste"))
        self._add_action(
            edit_menu,
            "서식 없이 붙여넣기",
            "Ctrl+Shift+V",
            lambda: self._active_editor().paste_plain_text(),
        )
        edit_menu.addSeparator()
        self._add_action(edit_menu, "찾기(&F)...", "Ctrl+F", lambda: self.open_find_bar(replace=False))
        self._add_action(edit_menu, "바꾸기(&H)...", "Ctrl+H", lambda: self.open_find_bar(replace=True))

        # Format Menu
        self.format_menu = mb.addMenu("서식(&O)")
        self._format_menu_actions = [
            self._add_action(self.format_menu, "본문", "Ctrl+0", lambda: self._active_editor().set_heading_level(0)),
            self._add_action(self.format_menu, "제목 1", "Ctrl+1", lambda: self._active_editor().set_heading_level(1)),
            self._add_action(self.format_menu, "제목 2", "Ctrl+2", lambda: self._active_editor().set_heading_level(2)),
            self._add_action(self.format_menu, "제목 3", "Ctrl+3", lambda: self._active_editor().set_heading_level(3)),
            self._add_action(self.format_menu, "제목 4", "Ctrl+4", lambda: self._active_editor().set_heading_level(4)),
        ]
        self.format_menu.addSeparator()
        self._format_menu_actions.extend([
            self._add_action(self.format_menu, "굵게", "Ctrl+B", lambda: self._active_editor().toggle_bold()),
            self._add_action(self.format_menu, "기울임", "Ctrl+I", lambda: self._active_editor().toggle_italic()),
            self._add_action(self.format_menu, "밑줄", "Ctrl+U", lambda: self._active_editor().toggle_underline()),
            self._add_action(self.format_menu, "취소선", "Ctrl+Shift+X", lambda: self._active_editor().toggle_strikethrough()),
            self._add_action(self.format_menu, "형광펜 강조", "Ctrl+Shift+H", lambda: self._active_editor().toggle_highlight()),
            self._add_action(self.format_menu, "인라인 코드", "Ctrl+`", lambda: self._active_editor().toggle_inline_code()),
            self._add_action(self.format_menu, "서식 지우기", "Ctrl+\\", lambda: self._active_editor().clear_formatting()),
        ])
        self.format_menu.addSeparator()
        self._format_menu_actions.extend([
            self._add_action(self.format_menu, "글머리 기호 목록", None, lambda: self._active_editor().toggle_bullet_list()),
            self._add_action(self.format_menu, "번호 매기기 목록", None, lambda: self._active_editor().toggle_numbered_list()),
            self._add_action(self.format_menu, "체크리스트", "Ctrl+Shift+C", lambda: self._active_editor().toggle_checklist()),
            self._add_action(self.format_menu, "인용구", None, lambda: self._active_editor().toggle_blockquote()),
            self._add_action(self.format_menu, "코드 블록", None, lambda: self._active_editor().insert_code_block("")),
            self._add_action(self.format_menu, "구분선", None, lambda: self._active_editor().insert_horizontal_rule()),
        ])
        self.format_menu.addSeparator()
        self._format_menu_actions.extend([
            self._add_action(self.format_menu, "표 삽입...", None, self.prompt_insert_table),
            self._add_action(self.format_menu, "링크 삽입...", "Ctrl+K", self.prompt_insert_link),
            self._add_action(self.format_menu, "이미지 삽입...", None, self.prompt_insert_image),
        ])

        # View Menu
        view_menu = mb.addMenu("보기(&V)")
        self.act_mode_wysiwyg = self._add_action(view_menu, "편집 모드", None, lambda: self.set_mode("wysiwyg"))
        self.act_mode_raw = self._add_action(view_menu, "원문 모드 (Markdown)", None, lambda: self.set_mode("raw"))
        self.act_mode_split = self._add_action(view_menu, "좌우 분할 보기 (원문 + 미리보기)", None, lambda: self.set_mode("split"))
        self.act_mode_read = self._add_action(view_menu, "읽기 전용 모드", None, lambda: self.set_mode("read"))
        view_menu.addSeparator()
        self._add_action(view_menu, "다음 탭으로 이동", "Ctrl+Tab", lambda: self.cycle_tab(1))
        self._add_action(view_menu, "이전 탭으로 이동", "Ctrl+Shift+Tab", lambda: self.cycle_tab(-1))
        view_menu.addSeparator()
        self._add_action(
            view_menu,
            "사이드바 표시/숨기기",
            "Ctrl+Shift+O",
            lambda: self._set_toc_visible(not self.toc_panel.isVisible()),
        )
        self._add_action(view_menu, "사이드바: 목차 보기", None, lambda: self._open_sidebar_tab("toc"))
        self._add_action(view_menu, "사이드바: 폴더 탐색기", None, lambda: self._open_sidebar_tab("folder"))
        self._add_action(view_menu, "사이드바: 태그 모아보기", None, lambda: self._open_sidebar_tab("tags"))
        self._add_action(view_menu, "집중 모드 전환", "F11", self.toggle_focus_mode)
        view_menu.addSeparator()
        self._add_action(view_menu, "화면 확대", "Ctrl++", lambda: self.adjust_zoom(10))
        self._add_action(view_menu, "화면 축소", "Ctrl+-", lambda: self.adjust_zoom(-10))
        self._add_action(view_menu, "화면 배율 초기화 (100%)", "Ctrl+Alt+0", lambda: self.set_zoom_percent(100))

        theme_sub = view_menu.addMenu("테마 선택")
        theme_sub.addAction("라이트 테마", lambda: self.set_theme("light"))
        theme_sub.addAction("세피아 테마 (따뜻한 종이)", lambda: self.set_theme("sepia"))
        theme_sub.addAction("다크 테마", lambda: self.set_theme("dark"))
        self._add_action(view_menu, "라이트 / 다크 테마 전환", "Ctrl+Shift+T", self.toggle_theme)

        # Settings Menu
        settings_menu = mb.addMenu("설정(&S)")
        self._add_action(settings_menu, "글꼴 및 편집기 설정...", "Ctrl+,", self.open_settings_dialog)

        # Help Menu
        help_menu = mb.addMenu("도움말(&H)")
        self._add_action(help_menu, "샘플 안내 문서 열기", None, self.load_sample_welcome)
        self._add_action(help_menu, "단축키 및 작성 팁...", "F1", self.show_shortcuts_dialog)
        help_menu.addSeparator()
        update_label = (
            "Microsoft Store에서 업데이트 확인"
            if is_msix_package()
            else "업데이트 확인..."
        )
        self.check_updates_action = self._add_action(
            help_menu, update_label, None, self.check_for_updates
        )
        self._add_action(
            help_menu,
            "GitHub 저장소 열기",
            None,
            lambda: QDesktopServices.openUrl(QUrl(f"https://github.com/{__github_repo__}")),
        )
        self.licenses_action = self._add_action(
            help_menu,
            "오픈소스 라이선스 정보...",
            None,
            self.show_licenses_dialog,
        )
        help_menu.addSeparator()
        self._add_action(help_menu, f"{__app_display_name__} 정보", None, self.show_about_dialog)

    def _add_action(self, menu: QMenu, title: str, shortcut: Optional[str], slot) -> QAction:
        act = menu.addAction(title)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(lambda _checked=False, fn=slot: fn())
        return act

    def _setup_shortcuts(self) -> None:
        sc_zoom = QShortcut(QKeySequence("Ctrl+="), self)
        sc_zoom.activated.connect(lambda: self.adjust_zoom(10))
        sc_esc_focus = QShortcut(QKeySequence("Escape"), self)
        sc_esc_focus.activated.connect(self._on_escape_pressed)

    def _on_escape_pressed(self) -> None:
        if self.current_tab.is_pdf_tab and self.current_tab.find_bar.isVisible():
            self.current_tab.close_pdf_find_bar()
            return
        if self.find_bar.isVisible():
            self.find_bar.close_bar()
            return
        if self._is_focus_mode:
            self.toggle_focus_mode(False)

    def _dispatch_edit(self, op: str) -> None:
        focus = QApplication.focusWidget()
        target = (
            focus
            if isinstance(focus, (QLineEdit, WysiwygEditor, RawMarkdownEditor))
            else self._active_editor()
        )
        if hasattr(target, op):
            getattr(target, op)()

    def _active_editor(self):
        return self.current_tab.active_editor()

    # ------------------------------------------------------------------
    # Multi-Tab Management & Context Menu
    # ------------------------------------------------------------------

    def _build_document_tab(self) -> DocumentTab:
        tab = DocumentTab(
            palette=self._palette,
            typo=self._typo,
            width_mode=self.settings.get("content_width", "comfortable"),
            auto_markdown=bool(self.settings.get("auto_markdown", True)),
            default_base_dir=str(PROJECT_ROOT),
            split_scroll_sync=bool(self.settings.get("split_scroll_sync", False)),
        )
        tab.dirty_changed.connect(lambda _d, t=tab: self._on_tab_dirty_changed(t))
        tab.content_changed.connect(lambda t=tab: self._on_tab_content_changed(t))
        tab.cursor_or_format_changed.connect(lambda t=tab: self._on_tab_cursor_changed(t))
        tab.file_dropped.connect(self.open_file)
        tab.zoom_step_requested.connect(self.adjust_zoom)
        tab.link_activated.connect(self.open_link)
        tab.code_copied.connect(lambda: self.status_msg_label.setText("코드 블록을 클립보드에 복사했습니다"))
        tab.tag_clicked.connect(self._on_document_tag_clicked)
        tab.tag_report_requested.connect(self.open_tag_hash_report_dialog)
        tab.tags_changed.connect(self._on_document_tags_changed)
        if self._is_focus_mode:
            tab.set_tag_bar_focus_hidden(True)
        return tab

    def _replace_tab_widget(self, replace_idx: int, new_tab) -> int:
        old_tab = self._tabs[replace_idx]
        was_current = self.tab_bar.currentIndex() == replace_idx
        self._tabs[replace_idx] = new_tab
        self.tab_bar.blockSignals(True)
        self.tabs_stack.removeWidget(old_tab)
        self.tabs_stack.addWidget(new_tab)
        self.tab_bar.removeTab(replace_idx)
        idx = self.tab_bar.insertTab(replace_idx, new_tab.tab_label())
        self.tab_bar.setTabToolTip(idx, new_tab.tooltip_text())
        if was_current:
            self.tab_bar.setCurrentIndex(idx)
            self.tabs_stack.setCurrentWidget(new_tab)
        self.tab_bar.blockSignals(False)
        old_tab.deleteLater()
        return idx

    def _default_save_directory(self) -> Optional[Path]:
        folder = self.toc_panel.current_folder()
        if folder is not None and folder.exists() and folder.is_dir():
            return folder
        return None

    def _refresh_sidebar_folder_if_matches(self, saved_path: Optional[Path]) -> None:
        if saved_path is None:
            return
        cur = self.toc_panel.current_folder()
        if cur is not None:
            try:
                if saved_path.resolve().parent == cur.resolve():
                    self.toc_panel.refresh_folder()
            except OSError:
                pass

    def _create_tab(self, activate: bool = True) -> DocumentTab:
        tab = self._build_document_tab()

        self._tabs.append(tab)
        self.tabs_stack.addWidget(tab)

        self.tab_bar.blockSignals(True)
        idx = self.tab_bar.addTab(tab.tab_label())
        self.tab_bar.setTabToolTip(idx, tab.tooltip_text())
        self.tab_bar.blockSignals(False)
        self._sync_tab_header_and_title(tab)

        if activate:
            self.tab_bar.setCurrentIndex(idx)
            self._on_tab_bar_changed(idx)
        return tab

    def _index_of_tab(self, tab: DocumentTab) -> int:
        try:
            return self._tabs.index(tab)
        except ValueError:
            return -1

    def _sync_tab_header_and_title(self, tab: DocumentTab) -> None:
        idx = self._index_of_tab(tab)
        if idx >= 0:
            self.tab_bar.setTabText(idx, tab.tab_label())
            self.tab_bar.setTabToolTip(idx, tab.tooltip_text())
            if tab.is_compare_tab:
                if getattr(tab, "draft_review_mode", False):
                    teal = "#2DD4BF" if self._palette.name == "dark" else "#0F766E"
                    self.tab_bar.setTabIcon(idx, make_icon("compare", teal, size=14))
                    self.tab_bar.setTabTextColor(idx, QColor(teal))
                else:
                    purple = "#C084FC" if self._palette.name == "dark" else "#6D28D9"
                    self.tab_bar.setTabIcon(idx, make_icon("compare", purple, size=14))
                    self.tab_bar.setTabTextColor(idx, QColor(purple))
            else:
                meta = self.settings.get_explorer_meta(tab.file_path) if tab.file_path is not None else {}
                target_icon = tab.file_path or tab.display_title()
                self.tab_bar.setTabIcon(
                    idx,
                    make_file_ext_icon(
                        target_icon,
                        is_dark=(self._palette.name == "dark"),
                        custom_color=meta.get("color"),
                        size=14,
                    ),
                )
                is_tab_preview = bool(getattr(tab, "is_preview", False))
                self.tab_bar.setTabTextColor(
                    idx, QColor(self._palette.muted) if is_tab_preview else QColor()
                )

        if self._tabs and tab is self.current_tab:
            name = tab.display_title()
            is_preview = bool(not tab.is_compare_tab and getattr(tab, "is_preview", False))
            self.file_title_label.setText(f"[미리보기] {name}" if is_preview else name)
            self.dirty_badge.setVisible(tab.is_dirty)
            if hasattr(self, "btn_pin_preview"):
                self.btn_pin_preview.setVisible(is_preview)
            prefix = "*" if tab.is_dirty else ("[미리보기] " if is_preview else "")
            self.setWindowTitle(f"{prefix}{name} — {__app_display_name__}")
            self._update_favorite_button_state()

    def _refresh_all_tab_titles(self) -> None:
        for tab in self._tabs:
            self._sync_tab_header_and_title(tab)

    def _find_reusable_preview_tab(self):
        for tab in self._tabs:
            if (
                not tab.is_compare_tab
                and getattr(tab, "is_preview", False)
                and not tab.is_dirty
            ):
                return tab
        return None

    def pin_preview_tab(self, tab: Optional[DocumentTab] = None) -> bool:
        target_tab = tab or (self.current_tab if self._tabs else None)
        if (
            target_tab is None
            or target_tab.is_compare_tab
            or not getattr(target_tab, "is_preview", False)
        ):
            return False
        target_tab.is_preview = False
        self._sync_tab_header_and_title(target_tab)
        recent_target = target_tab.file_path or getattr(target_tab, "source_import_path", None)
        if recent_target is not None:
            self.settings.add_recent_file(recent_target)
            self._rebuild_recent_menu()
        if self.settings.get("restore_session", True):
            self._session_save_timer.start()
        self.status_msg_label.setText(f"탭에 고정됨: {target_tab.display_title()}")
        return True

    def _on_tab_bar_double_clicked(self, idx: int) -> None:
        if 0 <= idx < len(self._tabs) and getattr(self._tabs[idx], "is_preview", False):
            self.pin_preview_tab(self._tabs[idx])

    def _update_favorite_button_state(self) -> None:
        if not hasattr(self, "fav_btn"):
            return
        cur_tab = self.current_tab if self._tabs else None
        cur_file = None if (cur_tab is None or cur_tab.is_compare_tab) else cur_tab.file_path
        is_fav = bool(cur_file is not None and self.settings.is_favorite(cur_file))
        self.fav_btn.blockSignals(True)
        self.fav_btn.setEnabled(cur_file is not None)
        self.fav_btn.setChecked(is_fav)
        if is_fav:
            self.fav_btn.setIcon(make_icon("star_filled", "#F59E0B", size=16))
            self.fav_btn.setToolTip("현재 문서를 즐겨찾기에서 제거")
        elif cur_file is not None:
            self.fav_btn.setIcon(make_icon("star", self._palette.muted, size=16))
            self.fav_btn.setToolTip("현재 문서를 즐겨찾기에 추가")
        else:
            self.fav_btn.setIcon(make_icon("star", self._palette.muted, size=16))
            self.fav_btn.setToolTip("저장된 파일을 연 후 즐겨찾기에 추가할 수 있습니다")
        self.fav_btn.blockSignals(False)

    def toggle_current_file_favorite(self) -> None:
        cur_tab = self.current_tab if self._tabs else None
        cur_file = None if (cur_tab is None or cur_tab.is_compare_tab) else cur_tab.file_path
        if cur_file is None:
            self._update_favorite_button_state()
            self.status_msg_label.setText("먼저 파일을 저장하면 즐겨찾기에 추가할 수 있습니다")
            return
        added = self.toc_panel.toggle_item_favorite(str(cur_file))
        self._update_favorite_button_state()
        self.status_msg_label.setText(
            f"즐겨찾기에 추가됨: {cur_file.name}" if added else f"즐겨찾기에서 제거됨: {cur_file.name}"
        )

    def _on_split_scroll_sync_toggled(self, enabled: bool) -> None:
        sync = bool(enabled)
        self.settings.set("split_scroll_sync", sync)
        for tab in self._tabs:
            if not tab.is_compare_tab and not tab.is_pdf_tab:
                tab.set_split_scroll_sync(sync)
        self.status_msg_label.setText(
            "분할 보기 스크롤 동기화 켜짐"
            if sync
            else "분할 보기 독립 스크롤 모드 (마우스를 올린 창만 이동)"
        )

    def _on_tab_dirty_changed(self, tab: DocumentTab) -> None:
        self._sync_tab_header_and_title(tab)
        if self.settings.get("restore_session", True):
            self._session_save_timer.start()

    def _on_tab_content_changed(self, tab: DocumentTab) -> None:
        if tab is self.current_tab:
            self._update_timer.start()
        if (
            self.settings.get("auto_save", False)
            and not tab.is_compare_tab
            and not tab.is_pdf_tab
            and tab.file_path is not None
            and tab.is_dirty
        ):
            self._auto_save_timer.start()
        if self.settings.get("restore_session", True):
            self._session_save_timer.start()

    def _on_tab_cursor_changed(self, tab: DocumentTab) -> None:
        if tab is not self.current_tab or tab.is_compare_tab or tab.is_pdf_tab:
            return
        if tab.mode in ("raw", "split"):
            self.toc_panel.highlight_for_block(tab.raw_editor.textCursor().blockNumber())
        else:
            self._sync_toolbar_states()

    def _on_tab_bar_changed(self, index: int) -> None:
        if not (0 <= index < len(self._tabs)):
            return
        tab = self._tabs[index]
        self.tabs_stack.setCurrentWidget(tab)
        self._sync_tab_header_and_title(tab)
        self._sync_mode_chrome(tab)
        if tab.is_pdf_tab:
            self.find_bar.close_bar()
        else:
            self.find_bar.attach_editor(
                tab.active_editor(),
                read_only=(False if tab.is_compare_tab else (tab.mode == "read")),
            )
        self._refresh_toc_and_stats()
        self._sync_toolbar_states()
        self.toc_panel.highlight_active_file(None if tab.is_compare_tab else tab.file_path)
        if tab.is_compare_tab:
            self.external_change_banner.hide()
        else:
            self._check_active_tab_external_change()

    def _on_tab_moved(self, from_idx: int, to_idx: int) -> None:
        if 0 <= from_idx < len(self._tabs) and 0 <= to_idx < len(self._tabs):
            tab = self._tabs.pop(from_idx)
            self._tabs.insert(to_idx, tab)
            if self.settings.get("restore_session", True):
                self._session_save_timer.start()

    def cycle_tab(self, delta: int) -> None:
        count = len(self._tabs)
        if count <= 1:
            return
        nxt = (self.tab_bar.currentIndex() + delta) % count
        self.tab_bar.setCurrentIndex(nxt)

    def rename_tab(self, index: int, new_name: str) -> bool:
        if not (0 <= index < len(self._tabs)):
            return False
        cleaned = new_name.strip()
        if not cleaned:
            return False
        tab = self._tabs[index]
        if tab.file_path is not None:
            return False
        tab.display_name_override = cleaned
        self._sync_tab_header_and_title(tab)
        if self.settings.get("restore_session", True):
            self._session_save_timer.start()
        return True

    def close_other_tabs(self, keep_index: int) -> None:
        if not (0 <= keep_index < len(self._tabs)):
            return
        keep_tab = self._tabs[keep_index]
        for tab in list(self._tabs):
            if tab is keep_tab:
                continue
            idx = self._index_of_tab(tab)
            if idx >= 0:
                if not self.close_tab(idx):
                    break

    def close_tabs_to_right(self, index: int) -> None:
        if not (0 <= index < len(self._tabs) - 1):
            return
        targets = list(self._tabs[index + 1 :])
        for tab in targets:
            idx = self._index_of_tab(tab)
            if idx >= 0:
                if not self.close_tab(idx):
                    break

    def close_all_tabs(self) -> None:
        for tab in list(self._tabs):
            idx = self._index_of_tab(tab)
            if idx >= 0:
                if not self.close_tab(idx):
                    break

    def _show_tab_context_menu(self, pos: QPoint) -> None:
        idx = self.tab_bar.tabAt(pos)
        if idx < 0 or idx >= len(self._tabs):
            return
        tab = self._tabs[idx]
        menu = QMenu(self)

        if tab.is_compare_tab:
            if getattr(tab, "draft_review_mode", False):
                menu.addAction("완료 · 원문 파일에 반영 저장", lambda t=tab: t.commit_to_original())
                menu.addAction("수정본 SSD 임시저장", lambda t=tab: t.flush_draft_to_storage(quiet=False))
                menu.addAction("임시본 폐기 (원문으로 복원)", lambda t=tab: t.discard_draft(confirm=True))
                menu.addAction("디스크 원문 다시 불러오기", tab.reload_from_disk)
            else:
                menu.addAction("좌우 문서 맞바꾸기", tab.swap_sides)
                menu.addAction("비교 새로고침", tab.reload_from_disk)
            menu.addSeparator()
        elif tab.is_pdf_tab:
            menu.addAction("마크다운(.md)으로 변환하여 열기", lambda t=tab: self.convert_pdf_tab_to_markdown(t))
            menu.addAction("PDF 다시 불러오기", lambda t=tab: self._reload_tab_from_disk(t))
            menu.addSeparator()
        elif tab.file_path is None:
            act_rename = menu.addAction("탭 이름 바꾸기...")
            act_rename.triggered.connect(lambda: self._prompt_rename_tab(idx))
            menu.addSeparator()

        if not tab.is_compare_tab and getattr(tab, "is_preview", False):
            menu.addAction("미리보기 탭 고정", lambda t=tab: self.pin_preview_tab(t))
            menu.addSeparator()

        act_close = menu.addAction("현재 탭 닫기")
        act_close.triggered.connect(lambda: self.close_tab(idx))
        act_others = menu.addAction("다른 탭 모두 닫기")
        act_others.setEnabled(len(self._tabs) > 1)
        act_others.triggered.connect(lambda: self.close_other_tabs(idx))
        act_right = menu.addAction("오른쪽 탭 모두 닫기")
        act_right.setEnabled(idx < len(self._tabs) - 1)
        act_right.triggered.connect(lambda: self.close_tabs_to_right(idx))
        act_all = menu.addAction("모든 탭 닫기")
        act_all.triggered.connect(self.close_all_tabs)

        if not tab.is_compare_tab and not tab.is_pdf_tab:
            menu.addSeparator()
            menu.addAction(
                "다른 파일/탭과 비교...",
                lambda p=tab.file_path: self.open_compare_dialog(prefill_left=p),
            )
            act_orig = menu.addAction(
                "원문 ↔ 수정본 비교 (임시저장 · 공백/<br>)",
                lambda t=tab: self.compare_current_with_disk_original(t),
            )
            act_orig.setEnabled(tab.file_path is not None)
            other_tabs = [
                (i, other.display_title())
                for i, other in enumerate(self._tabs)
                if i != idx and not other.is_compare_tab and not other.is_pdf_tab
            ]
            if other_tabs:
                cmp_menu = menu.addMenu("열린 탭과 비교")
                for other_idx, title in other_tabs:
                    cmp_menu.addAction(
                        title,
                        lambda a=idx, b=other_idx: self._compare_two_tabs(a, b),
                    )

        if not tab.is_compare_tab and tab.file_path is not None:
            menu.addSeparator()
            is_fav = self.settings.is_favorite(tab.file_path)
            menu.addAction(
                "★ 즐겨찾기에서 제거" if is_fav else "★ 즐겨찾기에 추가",
                lambda p=str(tab.file_path): self.toc_panel.toggle_item_favorite(p),
            )
            menu.addAction("탐색기에서 폴더 열기", lambda p=tab.file_path: reveal_in_file_manager(p))
            menu.addAction("파일 경로 복사", lambda p=tab.file_path: self._copy_text_to_clipboard(str(p)))

        menu.exec(self.tab_bar.mapToGlobal(pos))

    def _prompt_rename_tab(self, idx: int) -> None:
        if not (0 <= idx < len(self._tabs)):
            return
        tab = self._tabs[idx]
        new_name, ok = QInputDialog.getText(
            self, "탭 이름 바꾸기", "표시할 탭 이름:", text=tab.display_title()
        )
        if ok and new_name.strip():
            self.rename_tab(idx, new_name)

    @staticmethod
    def _copy_text_to_clipboard(text: str) -> None:
        cb = QApplication.clipboard()
        if cb:
            cb.setText(text)

    def close_tab(self, index: Optional[int] = None, force: bool = False) -> bool:
        if index is None or isinstance(index, bool):
            index = self.tab_bar.currentIndex()
        if not (0 <= index < len(self._tabs)):
            return True

        tab = self._tabs[index]
        if not force and not self._confirm_discard_tab(tab):
            return False

        old_path = tab.file_path
        self._tabs.pop(index)
        self.tab_bar.blockSignals(True)
        self.tab_bar.removeTab(index)
        self.tab_bar.blockSignals(False)
        self.tabs_stack.removeWidget(tab)
        tab.deleteLater()

        if old_path is not None:
            self._sync_file_watcher()

        if not self._tabs:
            self._untitled_seq = 1
            blank = self._create_tab(activate=True)
            blank.load_markdown("", file_path=None, display_override="제목 없음.md")
        else:
            new_idx = min(index, len(self._tabs) - 1)
            self.tab_bar.setCurrentIndex(new_idx)
            self._on_tab_bar_changed(new_idx)

        if self.settings.get("restore_session", True):
            self._session_save_timer.start()
        return True

    def _sync_mode_chrome(self, tab: DocumentTab) -> None:
        if tab.is_compare_tab or tab.is_pdf_tab:
            self.mode_switcher.setVisible(False)
            self.btn_split_sync.setVisible(False)
            self.format_bar.setVisible(False)
            if hasattr(self, "export_btn"):
                self.export_btn.setEnabled(False)
            if hasattr(self, "format_menu"):
                self.format_menu.setEnabled(False)
                self.format_menu.menuAction().setEnabled(False)
                for act in getattr(self, "_format_menu_actions", []):
                    act.setEnabled(False)
            for attr in ("act_mode_wysiwyg", "act_mode_raw", "act_mode_split", "act_mode_read"):
                if hasattr(self, attr):
                    getattr(self, attr).setEnabled(False)
            if hasattr(self, "status_mode_label"):
                if tab.is_pdf_tab:
                    if getattr(tab, "is_read_only_viewer", False):
                        src = getattr(tab, "source_office_path", None)
                        is_ppt = bool(src is not None and src.suffix.lower() in OFFICE_PPT_EXTENSIONS)
                        mode_txt = "모드: PowerPoint 뷰어 (읽기 전용)" if is_ppt else "모드: Word 뷰어 (읽기 전용)"
                    else:
                        mode_txt = "모드: PDF 뷰어 · 편집"
                elif getattr(tab, "draft_review_mode", False):
                    mode_txt = "모드: 원문 ↔ 수정본 (SSD 임시저장)"
                else:
                    mode_txt = "모드: 파일 비교"
                self.status_mode_label.setText(mode_txt)
            return

        self.mode_switcher.setVisible(True)
        if hasattr(self, "export_btn"):
            self.export_btn.setEnabled(True)
        if hasattr(self, "act_mode_wysiwyg"):
            self.act_mode_wysiwyg.setEnabled(True)
        if hasattr(self, "act_mode_read"):
            self.act_mode_read.setEnabled(True)

        is_non_md = tab.is_non_markdown()
        self.btn_mode_wysiwyg.setVisible(True)
        self.btn_mode_wysiwyg.setEnabled(True)
        self.btn_mode_wysiwyg.setText("편집")
        self.btn_mode_read.setVisible(True)
        self.btn_mode_read.setEnabled(True)

        self.btn_mode_raw.setVisible(not is_non_md)
        self.btn_mode_raw.setEnabled(not is_non_md)
        self.btn_mode_split.setVisible(not is_non_md)
        self.btn_mode_split.setEnabled(not is_non_md)

        if hasattr(self, "format_menu"):
            self.format_menu.setEnabled(not is_non_md)
            self.format_menu.menuAction().setEnabled(not is_non_md)
            for act in getattr(self, "_format_menu_actions", []):
                act.setEnabled(not is_non_md)
        if hasattr(self, "act_mode_raw"):
            self.act_mode_raw.setEnabled(not is_non_md)
        if hasattr(self, "act_mode_split"):
            self.act_mode_split.setEnabled(not is_non_md)

        if hasattr(self, "btn_split_sync"):
            self.btn_split_sync.setVisible(
                not is_non_md and tab.mode == "split" and not self._is_focus_mode
            )

        if is_non_md:
            self.btn_mode_wysiwyg.setToolTip("문서 내용을 바로 편집합니다")
            self.format_bar.setVisible(False)
            if tab.code_language == "sql":
                kind_label = "SQL"
            elif tab.code_language == "python":
                kind_label = "Python"
            elif tab.code_language == "batch":
                kind_label = "배치 스크립트"
            elif tab.code_language == "json":
                kind_label = "JSON"
            else:
                kind_label = "텍스트"
            if tab.mode == "read":
                self.btn_mode_read.setChecked(True)
                self.status_mode_label.setText(f"모드: {kind_label} 읽기 전용")
            else:
                self.btn_mode_wysiwyg.setChecked(True)
                self.status_mode_label.setText(f"모드: {kind_label} 편집")
            return

        self.btn_mode_wysiwyg.setToolTip("메모장처럼 바로 보이는 위지윅 편집 모드")
        if tab.mode == "raw":
            self.btn_mode_raw.setChecked(True)
            self.format_bar.setVisible(not self._is_focus_mode)
            self.status_mode_label.setText("모드: 마크다운 원문")
        elif tab.mode == "split":
            self.btn_mode_split.setChecked(True)
            self.format_bar.setVisible(not self._is_focus_mode)
            self.status_mode_label.setText("모드: 좌우 분할 보기")
        elif tab.mode == "read":
            self.btn_mode_read.setChecked(True)
            self.format_bar.setVisible(False)
            self.status_mode_label.setText("모드: 읽기 전용")
        else:
            self.btn_mode_wysiwyg.setChecked(True)
            self.format_bar.setVisible(not self._is_focus_mode)
            self.status_mode_label.setText("모드: 위지윅 편집")

    # ------------------------------------------------------------------
    # Settings, Vector Icons, Theme, Focus Mode & Zoom Application
    # ------------------------------------------------------------------

    def _refresh_all_vector_icons(self) -> None:
        p = self._palette
        theme = p.name
        for btn, icon_name, is_checkable in self._icon_specs:
            if btn is self.theme_btn:
                if theme == "dark":
                    t_icon = "moon"
                elif theme == "sepia":
                    t_icon = "book_open"
                else:
                    t_icon = "sun"
                btn.setIcon(make_icon(t_icon, p.text, size=17))
            elif btn is self.focus_btn:
                f_icon = "minimize" if self._is_focus_mode else "maximize"
                btn.setIcon(make_icon(f_icon, p.text, active_color=p.accent, size=17))
            elif is_checkable:
                btn.setIcon(make_icon(icon_name, p.text, active_color=p.accent, size=17))
            else:
                btn.setIcon(make_icon(icon_name, p.text, size=17))
        if hasattr(self, "btn_split_sync"):
            self.btn_split_sync.setIcon(
                make_icon("link_scroll", p.muted, active_color=p.accent, size=14)
            )
        self._update_favorite_button_state()
        self._refresh_all_tab_titles()

    def _apply_settings_to_ui(self, rerender_document: bool = True) -> None:
        theme = self.settings.get("theme", "light")
        self._palette = get_palette(theme)
        self._typo = self._build_typo_config()
        width_mode = self.settings.get("content_width", "comfortable")
        auto_md = bool(self.settings.get("auto_markdown", True))

        app = QApplication.instance()
        qss = build_app_qss(self._palette, self._typo.font_family)
        if app is not None:
            app.setStyleSheet(qss)
        else:
            self.setStyleSheet(qss)

        for k, act in self._theme_actions.items():
            act.setChecked(k == theme)
        self._refresh_all_vector_icons()
        self.toc_panel.apply_palette(self._palette)

        self.zoom_percent_btn.setText(f"{self._typo.zoom_percent}%")
        self.find_bar.set_palette(self._palette)
        if hasattr(self, "act_auto_save"):
            self.act_auto_save.blockSignals(True)
            self.act_auto_save.setChecked(bool(self.settings.get("auto_save", False)))
            self.act_auto_save.blockSignals(False)

        for tab in self._tabs:
            tab.apply_theme_and_typography(
                palette=self._palette,
                typo=self._typo,
                width_mode=width_mode,
                auto_markdown=auto_md,
                rerender=rerender_document,
            )

        if rerender_document:
            self._refresh_toc_and_stats()

    def set_theme(self, theme_name: str) -> None:
        if theme_name not in ("light", "sepia", "dark"):
            theme_name = "light"
        if self.settings.get("theme") == theme_name:
            return
        self.settings.set("theme", theme_name)
        self._apply_settings_to_ui(rerender_document=True)
        labels = {"light": "라이트", "sepia": "세피아", "dark": "다크"}
        self.status_msg_label.setText(f"테마 변경: {labels[theme_name]}")

    def toggle_theme(self) -> None:
        cur = self.settings.get("theme", "light")
        new_theme = "light" if cur == "dark" else "dark"
        self.set_theme(new_theme)

    def _on_focus_btn_clicked(self) -> None:
        self.toggle_focus_mode()

    def toggle_focus_mode(self, enabled: Optional[bool] = None) -> None:
        target = (not self._is_focus_mode) if enabled is None else bool(enabled)
        if target == self._is_focus_mode:
            return
        self._is_focus_mode = target

        if target:
            self._focus_prev_state = {
                "toc": self.toc_panel.isVisible(),
            }
            self.menuBar().hide()
            self.header_bar.hide()
            self.format_bar.hide()
            self.toc_panel.hide()
            self.bottom_tab_strip.hide()
            self.statusBar().hide()
            if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                self.showFullScreen()
        else:
            if os.environ.get("QT_QPA_PLATFORM") != "offscreen" and self.isFullScreen():
                self.showNormal()
            self.menuBar().show()
            self.header_bar.show()
            self._sync_mode_chrome(self.current_tab)
            self.toc_panel.setVisible(self._focus_prev_state.get("toc", bool(self.settings.get("show_toc", True))))
            self.bottom_tab_strip.show()
            self.statusBar().show()

        for tab in self._tabs:
            if not tab.is_compare_tab and not tab.is_pdf_tab:
                tab.set_tag_bar_focus_hidden(target)

        self.focus_btn.blockSignals(True)
        self.focus_btn.setChecked(target)
        self.focus_btn.blockSignals(False)
        self._refresh_all_vector_icons()
        if not target:
            self.status_msg_label.setText("집중 모드를 종료했습니다")

    def set_zoom_percent(self, percent: int) -> None:
        clamped = max(50, min(250, int(percent)))
        cur = int(self.settings.get("zoom_percent", 100))
        if clamped == cur:
            return
        self.settings.set("zoom_percent", clamped)
        self._apply_settings_to_ui(rerender_document=True)
        self.status_msg_label.setText(f"화면 배율: {clamped}%")

    def adjust_zoom(self, delta: int) -> None:
        cur = int(self.settings.get("zoom_percent", 100))
        self.set_zoom_percent(cur + delta)

    def _adjust_font_size(self, delta: int) -> None:
        cur = int(self.settings.get("font_size", 14))
        nxt = max(10, min(26, cur + delta))
        if nxt != cur:
            self.settings.set("font_size", nxt)
            self._apply_settings_to_ui(rerender_document=True)
            self.status_msg_label.setText(f"글자 크기: {nxt} pt")

    def open_settings_dialog(self) -> None:
        snapshot = self.settings.as_dict()
        dlg = SettingsDialog(snapshot, parent=self)

        def _on_preview(vals: dict) -> None:
            self.settings.update(vals, auto_save=False)
            self._apply_settings_to_ui(rerender_document=True)

        dlg.settings_preview.connect(_on_preview)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self.settings.update(dlg.current_values(), auto_save=True)
            self._apply_settings_to_ui(rerender_document=True)
        else:
            self.settings.update(snapshot, auto_save=False)
            self._apply_settings_to_ui(rerender_document=True)

    # ------------------------------------------------------------------
    # External File Change Watcher & Auto-Save
    # ------------------------------------------------------------------

    def _sync_file_watcher(self) -> None:
        existing_watched = self._file_watcher.files()
        if existing_watched:
            self._file_watcher.removePaths(existing_watched)
        desired = {
            str(t.file_path)
            for t in self._tabs
            if t.file_path is not None and t.file_path.exists()
        }
        if desired:
            self._file_watcher.addPaths(sorted(desired))

    def _on_watched_file_changed(self, path_str: str) -> None:
        norm = str(Path(path_str).resolve())
        if norm in self._saving_paths:
            return
        self._sync_file_watcher()
        cur = self.current_tab
        if cur.file_path is not None and str(cur.file_path) == norm:
            self._check_active_tab_external_change()

    def _check_active_tab_external_change(self) -> None:
        tab = self.current_tab
        status = tab.check_external_change()
        if status == "modified":
            self.external_change_label.setText(
                f"'{tab.display_title()}' 파일이 외부 프로그램에서 변경되었습니다."
            )
            self.btn_reload_external.setText("다시 불러오기")
            self.btn_reload_external.setProperty("extAction", "reload")
            self.external_change_banner.show()
        elif status == "missing":
            self.external_change_label.setText(
                f"'{tab.display_title()}' 파일이 이동되었거나 삭제되었습니다. 현재 내용은 유지됩니다."
            )
            self.btn_reload_external.setText("다른 이름으로 저장")
            self.btn_reload_external.setProperty("extAction", "save_as")
            self.external_change_banner.show()
        else:
            self.external_change_banner.hide()

    def _on_external_primary_action(self) -> None:
        action = self.btn_reload_external.property("extAction")
        tab = self.current_tab
        if action == "save_as":
            self.save_file_as(tab)
            self.external_change_banner.hide()
            return
        self._reload_tab_from_disk(tab)

    def _dismiss_external_banner(self) -> None:
        self.current_tab.dismiss_external_change()
        self.external_change_banner.hide()

    def _reload_tab_from_disk(self, tab: DocumentTab) -> bool:
        if tab.file_path is None or not tab.file_path.exists():
            self.external_change_banner.hide()
            return False
        if tab.is_dirty and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            ans = QMessageBox.question(
                self,
                "다시 불러오기",
                f"'{tab.display_title()}'에 저장하지 않은 수정 내용이 있습니다.\n"
                "디스크의 최신 내용으로 덮어쓸까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False

        if tab.is_pdf_tab:
            try:
                ok = tab.reload_from_disk()
            except Exception as exc:
                QMessageBox.warning(self, "불러오기 오류", f"PDF 파일을 다시 읽지 못했습니다:\n{exc}")
                return False
            self._sync_tab_header_and_title(tab)
            if tab is self.current_tab:
                self._sync_mode_chrome(tab)
            self._refresh_toc_and_stats()
            self.external_change_banner.hide()
            self._sync_file_watcher()
            return ok

        try:
            text, file_enc, file_eol = read_text_with_meta(tab.file_path)
        except OSError as exc:
            QMessageBox.warning(self, "불러오기 오류", f"파일을 다시 읽지 못했습니다:\n{exc}")
            return False

        tab.load_markdown(
            text,
            file_path=tab.file_path,
            is_sample=False,
            mark_dirty=False,
            file_encoding=file_enc,
            file_line_ending=file_eol,
        )
        self._sync_tab_header_and_title(tab)
        if tab is self.current_tab:
            self._sync_mode_chrome(tab)
            self.find_bar.attach_editor(
                tab.active_editor(),
                read_only=(tab.mode == "read"),
            )
        self._refresh_toc_and_stats()
        self.external_change_banner.hide()
        self._sync_file_watcher()
        self.status_msg_label.setText(f"다시 불러옴: {tab.file_path.name}")
        return True

    def _on_auto_save_toggled(self, checked: bool) -> None:
        self.settings.set("auto_save", bool(checked))
        if checked:
            self._run_auto_save()
            self.status_msg_label.setText("자동 저장을 켰습니다")
        else:
            self._auto_save_timer.stop()
            self.status_msg_label.setText("자동 저장을 껐습니다")

    def _run_auto_save(self) -> None:
        if not self.settings.get("auto_save", False):
            return
        for tab in list(self._tabs):
            if (
                not tab.is_compare_tab
                and not tab.is_pdf_tab
                and tab.is_dirty
                and tab.file_path is not None
                and tab.file_path.exists()
            ):
                self._write_tab_to_path(tab, tab.file_path, is_auto_save=True)

    # ------------------------------------------------------------------
    # Session Restore & Persistence (#1)
    # ------------------------------------------------------------------

    def _save_session(self) -> None:
        if not self.settings.get("restore_session", True):
            return
        entries: list[dict] = []
        for tab in self._tabs:
            if tab.is_compare_tab or tab.is_pdf_tab:
                serialized = tab.serialize_session_entry()
                if serialized is not None:
                    entries.append(serialized)
                continue
            entries.append(
                {
                    "file_path": str(tab.file_path) if tab.file_path else None,
                    "display_name_override": tab.display_name_override,
                    "suggested_save_path": str(tab.suggested_save_path) if tab.suggested_save_path else None,
                    "mode": tab.mode,
                    "is_dirty": bool(tab.is_dirty),
                    "is_sample": bool(tab.is_sample),
                    "is_preview": bool(getattr(tab, "is_preview", False) and not tab.is_dirty),
                    "draft_content": tab.current_markdown() if (tab.is_dirty or tab.file_path is None) else None,
                }
            )
        self.settings.save_session(
            {
                "active_index": self.tab_bar.currentIndex(),
                "tabs": entries,
            }
        )

    def _restore_session_if_available(self) -> bool:
        data = self.settings.load_session()
        tabs_data = data.get("tabs") or []
        if not tabs_data:
            return False

        restored_count = 0
        used_initial_blank = False
        for item in tabs_data:
            if item.get("kind") == "office_pdf":
                fp_str = item.get("file_path")
                if fp_str:
                    fp = Path(fp_str)
                    if fp.exists() and fp.is_file():
                        pg = int(item.get("current_page", 0) or 0)
                        pdf_preview = bool(item.get("is_preview", False))
                        res = lookup_cached_office_pdf(fp)
                        if res is None and detect_office_pdf_backend(fp.suffix.lower()) is not None:
                            try:
                                res = convert_office_to_pdf(fp)
                            except OfficePdfConversionError:
                                res = None
                        if res is not None and self.open_office_viewer_tab(
                            fp,
                            res.pdf_path,
                            engine_label=res.engine_label,
                            initial_page=pg,
                            activate=False,
                            preview=pdf_preview,
                        ):
                            restored_count += 1
                continue

            if item.get("kind") == "pdf":
                fp_str = item.get("file_path")
                if fp_str:
                    fp = Path(fp_str)
                    if fp.exists() and fp.is_file():
                        pg = int(item.get("current_page", 0) or 0)
                        pdf_preview = bool(item.get("is_preview", False))
                        if self.open_pdf_tab(fp, initial_page=pg, activate=False, preview=pdf_preview):
                            restored_count += 1
                continue

            if item.get("kind") == "compare":
                lp_str = item.get("left_path")
                rp_str = item.get("right_path")
                lp = Path(lp_str) if lp_str else None
                rp = Path(rp_str) if rp_str else None
                if item.get("draft_review_mode") and lp is not None and lp.exists() and lp.is_file():
                    try:
                        orig_txt, orig_enc, orig_eol = read_text_with_meta(lp)
                    except OSError:
                        continue
                    rec = self.draft_store.load_draft(lp)
                    left_t = rec.staged_left_text if (rec and rec.staged_left_text is not None) else orig_txt
                    right_t = rec.draft_text if rec else orig_txt
                    orig_norm = orig_txt.replace("\r\n", "\n").replace("\r", "\n")
                    right_norm = right_t.replace("\r\n", "\n").replace("\r", "\n")
                    self.open_compare_tab(
                        left_path=lp,
                        right_path=lp,
                        left_text=left_t,
                        right_text=right_t,
                        left_label=str(item.get("left_label") or f"{lp.name} (원본)"),
                        right_label=str(item.get("right_label") or f"{lp.name} (수정본)"),
                        left_read_only=True,
                        right_read_only=False,
                        left_encoding=orig_enc,
                        right_encoding=orig_enc,
                        left_eol=orig_eol,
                        right_eol=orig_eol,
                        left_dirty=False,
                        right_dirty=(right_norm != orig_norm),
                        ignore_whitespace=False,
                        draft_review_mode=True,
                        base_original_text=orig_txt,
                        left_staged_dirty=bool(rec and rec.staged_left_text is not None),
                        space_br_applied_count=(rec.space_br_applied_count if rec else 0),
                        activate=False,
                    )
                    restored_count += 1
                    continue

                l_txt: Optional[str] = None
                r_txt: Optional[str] = None
                l_enc, r_enc = "utf-8", "utf-8"
                l_eol, r_eol = "\n", "\n"
                if lp is not None and lp.exists() and lp.is_file():
                    try:
                        l_txt, l_enc, l_eol = read_text_with_meta(lp)
                    except OSError:
                        l_txt = None
                if item.get("left_dirty") and isinstance(item.get("left_draft"), str):
                    l_txt = item["left_draft"]
                if rp is not None and rp.exists() and rp.is_file():
                    try:
                        r_txt, r_enc, r_eol = read_text_with_meta(rp)
                    except OSError:
                        r_txt = None
                if item.get("right_dirty") and isinstance(item.get("right_draft"), str):
                    r_txt = item["right_draft"]
                if l_txt is None and r_txt is None:
                    continue
                self.open_compare_tab(
                    left_path=lp if (lp and lp.exists()) else None,
                    right_path=rp if (rp and rp.exists()) else None,
                    left_text=l_txt or "",
                    right_text=r_txt or "",
                    left_label=str(item.get("left_label") or ""),
                    right_label=str(item.get("right_label") or ""),
                    left_read_only=bool(item.get("left_read_only", False)),
                    right_read_only=bool(item.get("right_read_only", False)),
                    left_encoding=l_enc,
                    right_encoding=r_enc,
                    left_eol=l_eol,
                    right_eol=r_eol,
                    left_dirty=bool(item.get("left_dirty", False)),
                    right_dirty=bool(item.get("right_dirty", False)),
                    ignore_whitespace=bool(item.get("ignore_whitespace", False)),
                    activate=False,
                )
                restored_count += 1
                continue

            file_path_str = item.get("file_path")
            draft = item.get("draft_content")
            disp = item.get("display_name_override")
            sugg_str = item.get("suggested_save_path")
            sugg = Path(sugg_str) if sugg_str else None
            mode = item.get("mode", "wysiwyg")
            is_sample = bool(item.get("is_sample", False))
            is_dirty = bool(item.get("is_dirty", False))
            is_preview = bool(item.get("is_preview", False))

            if file_path_str:
                p = Path(file_path_str)
                if p.exists() and p.is_file():
                    if is_dirty and isinstance(draft, str):
                        try:
                            _, file_enc, file_eol = read_text_with_meta(p)
                        except OSError:
                            file_enc, file_eol = "utf-8", "\n"
                        target_tab = self._tabs[0] if not used_initial_blank else self._create_tab(activate=False)
                        used_initial_blank = True
                        target_tab.load_markdown(
                            draft,
                            file_path=p.resolve(),
                            display_override=disp,
                            suggested_save_path=sugg,
                            is_sample=False,
                            mark_dirty=True,
                            file_encoding=file_enc,
                            file_line_ending=file_eol,
                        )
                    else:
                        try:
                            text, file_enc, file_eol = read_text_with_meta(p)
                        except OSError:
                            continue
                        target_tab = self._tabs[0] if not used_initial_blank else self._create_tab(activate=False)
                        used_initial_blank = True
                        target_tab.load_markdown(
                            text,
                            file_path=p.resolve(),
                            display_override=disp,
                            suggested_save_path=sugg,
                            is_sample=False,
                            is_preview=(is_preview and not is_dirty),
                            mark_dirty=False,
                            file_encoding=file_enc,
                            file_line_ending=file_eol,
                        )
                elif isinstance(draft, str):
                    target_tab = self._tabs[0] if not used_initial_blank else self._create_tab(activate=False)
                    used_initial_blank = True
                    target_tab.load_markdown(
                        draft,
                        file_path=None,
                        display_override=disp or p.name,
                        suggested_save_path=sugg,
                        is_sample=False,
                        mark_dirty=True,
                    )
                else:
                    continue
            else:
                text = draft if isinstance(draft, str) else ""
                target_tab = self._tabs[0] if not used_initial_blank else self._create_tab(activate=False)
                used_initial_blank = True
                target_tab.load_markdown(
                    text,
                    file_path=None,
                    display_override=disp or "제목 없음.md",
                    suggested_save_path=sugg,
                    is_sample=is_sample,
                    mark_dirty=is_dirty,
                )

            if mode in ("wysiwyg", "raw", "split", "read") and mode != "wysiwyg":
                target_tab.set_mode(mode)
            self._sync_tab_header_and_title(target_tab)
            restored_count += 1

        if restored_count == 0:
            return False

        if not used_initial_blank and self._tabs and self._tabs[0].is_reusable_blank() and len(self._tabs) > 1:
            blank = self._tabs.pop(0)
            self.tab_bar.blockSignals(True)
            self.tab_bar.removeTab(0)
            self.tab_bar.blockSignals(False)
            self.tabs_stack.removeWidget(blank)
            blank.deleteLater()

        active_idx = int(data.get("active_index", 0) or 0)
        active_idx = max(0, min(len(self._tabs) - 1, active_idx))
        self.tab_bar.setCurrentIndex(active_idx)
        self._on_tab_bar_changed(active_idx)
        self._sync_file_watcher()
        self.status_msg_label.setText(f"이전 세션의 {restored_count}개 탭을 복원했습니다")
        return True

    # ------------------------------------------------------------------
    # Document Loading, Multi-Format Import, Saving & Mode Switching
    # ------------------------------------------------------------------

    def current_markdown(self) -> str:
        return self.current_tab.current_markdown()

    def _confirm_discard_tab(self, tab: DocumentTab) -> bool:
        if not tab.is_dirty:
            return True
        idx = self._index_of_tab(tab)
        if idx >= 0 and self.tab_bar.currentIndex() != idx:
            self.tab_bar.setCurrentIndex(idx)
        if tab.is_compare_tab and getattr(tab, "draft_review_mode", False):
            tab.flush_draft_to_storage(quiet=True)
            if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
                return True
            name = tab.display_title()
            box = QMessageBox(self)
            box.setWindowTitle("원문 ↔ 수정본 닫기 확인")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(
                f"'{name}' 수정본은 SSD 임시저장소에 안전하게 보관됩니다. (디스크 원문은 아직 변경되지 않았습니다)"
            )
            box.setInformativeText("어떻게 처리하고 탭을 닫을까요?")
            btn_keep = box.addButton("임시저장 유지 후 닫기", QMessageBox.ButtonRole.AcceptRole)
            btn_commit = box.addButton("완료 · 원문 저장 후 닫기", QMessageBox.ButtonRole.YesRole)
            btn_discard = box.addButton("임시본 폐기 후 닫기", QMessageBox.ButtonRole.DestructiveRole)
            btn_cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_keep)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel or clicked is None:
                return False
            if clicked == btn_commit:
                return tab.commit_to_original()
            if clicked == btn_discard:
                return tab.discard_draft(confirm=False)
            return clicked == btn_keep

        name = tab.display_title()
        box = QMessageBox(self)
        box.setWindowTitle("저장 확인")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"'{name}' 문서에 저장하지 않은 변경사항이 있습니다.")
        box.setInformativeText("변경사항을 저장하시겠습니까?")
        btn_save = box.addButton("저장", QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton("저장 안 함", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.exec()

        clicked = box.clickedButton()
        if clicked == btn_cancel:
            return False
        if clicked == btn_save:
            return self.save_file(tab)
        return clicked == btn_discard

    def _next_untitled_name(self) -> str:
        existing = {t.display_title() for t in self._tabs}
        if "제목 없음.md" not in existing:
            return "제목 없음.md"
        while True:
            self._untitled_seq += 1
            candidate = f"제목 없음 {self._untitled_seq}.md"
            if candidate not in existing:
                return candidate

    def new_document(self) -> None:
        title = self._next_untitled_name()
        tab = self._create_tab(activate=True)
        tab.load_markdown("", file_path=None, display_override=title, is_sample=False)
        self._sync_tab_header_and_title(tab)
        self._refresh_toc_and_stats()
        tab.wysiwyg_editor.setFocus()
        self.status_msg_label.setText(f"새 탭을 열었습니다: {title}")

    def load_sample_welcome(self) -> None:
        if SAMPLE_WELCOME_PATH.exists():
            text = SAMPLE_WELCOME_PATH.read_text(encoding="utf-8")
        else:
            text = f"# {__app_display_name__}\n\n일반 메모장처럼 편하게 작성해 보세요.\n"

        target_tab = self.current_tab if self.current_tab.is_reusable_blank() else self._create_tab(activate=True)
        target_tab.load_markdown(
            text,
            file_path=None,
            display_override="시작 안내 (샘플)",
            is_sample=True,
            mark_dirty=False,
        )
        self._sync_tab_header_and_title(target_tab)
        self._refresh_toc_and_stats()
        self.status_msg_label.setText("안내 문서를 불러왔습니다 (바로 수정하거나 새 탭을 여세요)")

    def open_folder_dialog(self) -> None:
        cur_dir = self.toc_panel.current_folder() or (
            self.current_file.parent if self.current_file else Path.home()
        )
        folder = QFileDialog.getExistingDirectory(self, "문서 폴더 선택", str(cur_dir))
        if folder:
            self.toc_panel.set_folder(Path(folder))
            self.settings.set("last_folder", folder)
            self._open_sidebar_tab("folder")
            self.status_msg_label.setText(f"폴더 열림: {folder}")

    def _open_sidebar_tab(self, tab_name: str) -> None:
        self._set_toc_visible(True)
        self.toc_panel.set_active_tab(tab_name, emit_signal=False)
        self.settings.set("sidebar_tab", tab_name)
        if tab_name == "tags":
            self._refresh_sidebar_tags()

    def open_file_dialog(self) -> None:
        cur = self.current_tab.file_path
        start_dir = str(cur.parent) if cur else str(Path.home())
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "문서 열기 (MD · TXT · SQL · Python · BAT · JSON · PDF · Word · PPT · HTML · CSV/TSV)",
            start_dir,
            "지원 문서 (*.md *.markdown *.mdown *.mkd *.mdx *.txt *.sql *.py *.bat *.cmd *.json *.pdf *.doc *.docx *.ppt *.pptx *.html *.htm *.csv *.tsv);;"
            "Markdown 파일 (*.md *.markdown *.mdown *.mkd *.mdx);;"
            "코드 파일 — SQL / Python / BAT / JSON (*.sql *.py *.bat *.cmd *.json);;"
            "PDF 문서 (*.pdf);;"
            "텍스트 파일 (*.txt);;"
            "Office / 웹 / 표 (*.doc *.docx *.ppt *.pptx *.html *.htm *.csv *.tsv);;"
            "모든 파일 (*.*)",
        )
        for path_str in paths:
            self.open_file(path_str)

    def _convert_office_path_with_ui(
        self, p: Path, *, force_refresh: bool = False
    ) -> tuple[Optional[OfficePdfResult], str]:
        if not force_refresh:
            cached = lookup_cached_office_pdf(p)
            if cached is not None:
                return cached, ""

        backend = detect_office_pdf_backend(p.suffix.lower())
        if backend is None:
            return None, "no_backend"

        label = "MS Office" if backend == "ms_office" else "LibreOffice"
        self.status_msg_label.setText(f"{label}로 PDF 뷰어 변환 중: {p.name} ...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        done = threading.Event()
        result_box: dict[str, object] = {}

        def _run() -> None:
            try:
                result_box["result"] = convert_office_to_pdf(p, force_refresh=force_refresh)
            except Exception as exc:  # pragma: no cover - captured cleanly
                result_box["error"] = exc
            finally:
                done.set()

        worker = threading.Thread(target=_run, daemon=True)
        worker.start()
        try:
            while not done.wait(0.02):
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        finally:
            QApplication.restoreOverrideCursor()

        if "result" in result_box:
            return result_box["result"], ""  # type: ignore[return-value]
        err = result_box.get("error")
        return None, str(err) if err is not None else "변환 실패"

    def _reload_office_source(self, source_path: Path) -> tuple[Path, str]:
        res, err = self._convert_office_path_with_ui(source_path, force_refresh=True)
        if res is None:
            raise OfficePdfConversionError(
                err if err and err != "no_backend" else "MS Office 또는 LibreOffice로 다시 변환할 수 없습니다."
            )
        return res.pdf_path, res.engine_label

    def open_file(self, file_path: str | Path, preview: bool = False) -> bool:
        p = Path(file_path).resolve()
        if not p.exists() or not p.is_file():
            QMessageBox.warning(self, "열기 오류", f"파일을 찾을 수 없습니다:\n{p}")
            self.settings.remove_recent_file(p)
            self._rebuild_recent_menu()
            return False

        # Open PDF files directly in interactive viewer/annotation/page editor tab
        if p.suffix.lower() == ".pdf":
            return self.open_pdf_tab(p, preview=preview)

        # Open Office documents (.docx/.doc/.pptx/.ppt) in read-only PDF viewer when Office/LibreOffice is available
        office_fallback_note = ""
        if p.suffix.lower() in OFFICE_VIEWER_EXTENSIONS:
            for idx, existing_tab in enumerate(self._tabs):
                if (
                    existing_tab.is_pdf_tab
                    and getattr(existing_tab, "is_read_only_viewer", False)
                    and getattr(existing_tab, "source_office_path", None) == p
                ):
                    was_preview = bool(getattr(existing_tab, "is_preview", False))
                    if not preview and was_preview:
                        self.pin_preview_tab(existing_tab)
                    self.tab_bar.setCurrentIndex(idx)
                    if not preview and was_preview:
                        self.status_msg_label.setText(f"탭에 고정됨: {p.name}")
                    elif preview:
                        self.status_msg_label.setText(f"미리보기 탭으로 이동: {p.name}")
                    else:
                        self.status_msg_label.setText(f"열려 있는 뷰어 탭으로 이동: {p.name}")
                    return True

            office_res, office_err = self._convert_office_path_with_ui(p)
            if office_res is not None:
                return self.open_office_viewer_tab(
                    p,
                    office_res.pdf_path,
                    engine_label=office_res.engine_label,
                    preview=preview,
                )

            if p.suffix.lower() in (".doc", ".ppt"):
                if office_err == "no_backend":
                    msg = (
                        f"'{p.name}' ({p.suffix.lower()}) 파일은 구형 바이너리 형식입니다.\n\n"
                        "원본 서식 그대로 보려면 MS Office 또는 LibreOffice를 설치해 주세요.\n"
                        f"(또는 원본 프로그램에서 .{'docx' if p.suffix.lower() == '.doc' else 'pptx'} 형식으로 저장 후 열어 주세요.)"
                    )
                else:
                    msg = f"'{p.name}' 파일을 PDF 뷰어로 변환하지 못했습니다:\n{office_err}"
                QMessageBox.warning(self, "Office 뷰어 열기 오류", msg)
                return False

            office_fallback_note = (
                " (MS Office/LibreOffice 미감지로 마크다운 변환 표시)"
                if office_err == "no_backend"
                else " (PDF 변환 실패로 마크다운 변환 표시)"
            )

        # Handle convertible document formats (HTML / CSV / TSV, plus DOCX/PPTX fallback -> Markdown)
        if p.suffix.lower() in CONVERTIBLE_EXTENSIONS:
            for idx, existing_tab in enumerate(self._tabs):
                if (
                    not existing_tab.is_compare_tab
                    and not existing_tab.is_pdf_tab
                    and getattr(existing_tab, "source_import_path", None) == p
                ):
                    was_preview = bool(getattr(existing_tab, "is_preview", False))
                    if not preview and was_preview:
                        self.pin_preview_tab(existing_tab)
                    self.tab_bar.setCurrentIndex(idx)
                    if not preview and was_preview:
                        self.status_msg_label.setText(f"탭에 고정됨: {existing_tab.display_title()}")
                    elif preview:
                        self.status_msg_label.setText(f"미리보기 탭으로 이동: {p.name}")
                    else:
                        self.status_msg_label.setText(f"열려 있는 탭으로 이동: {existing_tab.display_title()}")
                    return True

            try:
                md_text, badge, summary = import_document_to_markdown(p)
            except DocImportError as exc:
                QMessageBox.warning(self, "문서 변환 오류", str(exc))
                return False
            except Exception as exc:
                QMessageBox.critical(self, "문서 변환 오류", f"문서를 변환하는 중 오류가 발생했습니다:\n{exc}")
                return False

            if preview:
                reusable_preview = self._find_reusable_preview_tab()
                if reusable_preview is not None:
                    if getattr(reusable_preview, "is_pdf_tab", False):
                        replace_idx = self._index_of_tab(reusable_preview)
                        target_tab = self._build_document_tab()
                        self._replace_tab_widget(replace_idx, target_tab)
                    else:
                        target_tab = reusable_preview
                elif self.current_tab.is_reusable_blank():
                    target_tab = self.current_tab
                else:
                    target_tab = self._create_tab(activate=True)
            else:
                target_tab = (
                    self.current_tab
                    if self.current_tab.is_reusable_blank()
                    else self._create_tab(activate=True)
                )
            target_tab.load_markdown(
                md_text,
                file_path=None,
                display_override=f"{p.stem}.md ({badge})",
                suggested_save_path=p.with_suffix(".md"),
                is_sample=False,
                is_preview=preview,
                mark_dirty=(not preview),
                source_import_path=p,
            )
            idx = self._index_of_tab(target_tab)
            if idx >= 0:
                if self.tab_bar.currentIndex() != idx:
                    self.tab_bar.setCurrentIndex(idx)
                else:
                    self.tabs_stack.setCurrentWidget(target_tab)
            self._sync_tab_header_and_title(target_tab)
            if target_tab is self.current_tab:
                self._sync_mode_chrome(target_tab)
                self.find_bar.attach_editor(
                    target_tab.active_editor(),
                    read_only=(target_tab.mode == "read"),
                )
            self._refresh_toc_and_stats()
            if self.toc_panel.current_folder() is None:
                self.toc_panel.set_folder(p.parent)
            self.toc_panel.highlight_active_file(p)
            if not preview:
                self.settings.add_recent_file(p)
                self._rebuild_recent_menu()
                self.status_msg_label.setText(
                    f"{badge} 변환 완료 ({summary}): {p.name}{office_fallback_note} — 편집 후 Ctrl+S로 .md 저장 가능"
                )
            else:
                self.status_msg_label.setText(
                    f"미리보기 ({badge}): {p.name} ({summary}){office_fallback_note} — '열기'·더블클릭·편집 시 탭에 고정됨"
                )
            return True

        # If this file is already open in an existing document tab, focus it (and pin if opened normally)
        for idx, existing_tab in enumerate(self._tabs):
            if not existing_tab.is_compare_tab and not existing_tab.is_pdf_tab and existing_tab.file_path == p:
                was_preview = bool(getattr(existing_tab, "is_preview", False))
                if not preview and was_preview:
                    self.pin_preview_tab(existing_tab)
                self.tab_bar.setCurrentIndex(idx)
                if not preview and was_preview:
                    self.status_msg_label.setText(f"탭에 고정됨: {p.name}")
                elif preview:
                    self.status_msg_label.setText(f"미리보기 탭으로 이동: {p.name}")
                else:
                    self.status_msg_label.setText(f"열려 있는 탭으로 이동: {p.name}")
                return True

        try:
            text, file_enc, file_eol = read_text_with_meta(p)
        except OSError as exc:
            QMessageBox.critical(self, "열기 오류", f"파일을 읽을 수 없습니다:\n{exc}")
            return False

        if preview:
            reusable_preview = self._find_reusable_preview_tab()
            if reusable_preview is not None:
                if getattr(reusable_preview, "is_pdf_tab", False):
                    replace_idx = self._index_of_tab(reusable_preview)
                    target_tab = self._build_document_tab()
                    self._replace_tab_widget(replace_idx, target_tab)
                else:
                    target_tab = reusable_preview
            elif self.current_tab.is_reusable_blank():
                target_tab = self.current_tab
            else:
                target_tab = self._create_tab(activate=True)
        else:
            target_tab = (
                self.current_tab
                if self.current_tab.is_reusable_blank()
                else self._create_tab(activate=True)
            )
        target_tab.load_markdown(
            text,
            file_path=p,
            is_sample=False,
            is_preview=preview,
            mark_dirty=False,
            file_encoding=file_enc,
            file_line_ending=file_eol,
        )
        idx = self._index_of_tab(target_tab)
        if idx >= 0:
            if self.tab_bar.currentIndex() != idx:
                self.tab_bar.setCurrentIndex(idx)
            else:
                self.tabs_stack.setCurrentWidget(target_tab)
        self._sync_tab_header_and_title(target_tab)
        if target_tab is self.current_tab:
            self._sync_mode_chrome(target_tab)
            self.find_bar.attach_editor(
                target_tab.active_editor(),
                read_only=(target_tab.mode == "read"),
            )
        self._refresh_toc_and_stats()
        self._sync_file_watcher()
        if self.toc_panel.current_folder() is None:
            self.toc_panel.set_folder(p.parent)
        self.toc_panel.highlight_active_file(p)
        if not preview:
            self.settings.add_recent_file(p)
            self._rebuild_recent_menu()
        enc_note = f" ({encoding_display_label(file_enc)})" if file_enc != "utf-8" else ""
        if preview:
            self.status_msg_label.setText(
                f"미리보기: {p.name} — '열기'·더블클릭·편집 시 탭에 고정됨{enc_note}"
            )
        else:
            self.status_msg_label.setText(f"열림: {p}{enc_note}")
        return True

    def open_office_viewer_tab(
        self,
        source_path: str | Path,
        pdf_path: str | Path,
        *,
        engine_label: str = "",
        initial_page: int = 0,
        activate: bool = True,
        preview: bool = False,
    ) -> bool:
        src = Path(source_path).resolve()
        rendered = Path(pdf_path).resolve()
        if not src.is_file() or not rendered.is_file():
            return False

        for idx, existing_tab in enumerate(self._tabs):
            if (
                existing_tab.is_pdf_tab
                and getattr(existing_tab, "is_read_only_viewer", False)
                and getattr(existing_tab, "source_office_path", None) == src
            ):
                was_preview = bool(getattr(existing_tab, "is_preview", False))
                if not preview and was_preview:
                    self.pin_preview_tab(existing_tab)
                if activate:
                    self.tab_bar.setCurrentIndex(idx)
                if initial_page > 0:
                    existing_tab.jump_to_page(initial_page)
                return True

        reusable_preview = self._find_reusable_preview_tab() if preview else None
        if preview and reusable_preview is not None and getattr(reusable_preview, "is_pdf_tab", False):
            try:
                reusable_preview.office_reload_callback = self._reload_office_source
                reusable_preview.load_office_pdf(
                    src, rendered, engine_label=engine_label, is_preview=True
                )
            except Exception as exc:
                QMessageBox.warning(self, "Office 뷰어 오류", f"변환된 PDF를 열 수 없습니다:\n{exc}")
                return False
            idx = self._index_of_tab(reusable_preview)
            if 0 < initial_page < reusable_preview.page_count():
                reusable_preview.jump_to_page(initial_page)
            self._sync_tab_header_and_title(reusable_preview)
            if activate and idx >= 0:
                if self.tab_bar.currentIndex() != idx:
                    self.tab_bar.setCurrentIndex(idx)
                else:
                    self._on_tab_bar_changed(idx)
            self._sync_file_watcher()
            if self.toc_panel.current_folder() is None:
                self.toc_panel.set_folder(src.parent)
            self.toc_panel.highlight_active_file(src)
            if activate:
                eng = f" · {engine_label}" if engine_label else ""
                self.status_msg_label.setText(
                    f"미리보기 (읽기 전용{eng}): {src.name} — '열기'·더블클릭·'탭에 고정' 시 유지됨"
                )
            return True

        pdf_tab = PdfTab(palette=self._palette, typo=self._typo)
        pdf_tab.default_save_dir_getter = self._default_save_directory
        pdf_tab.office_reload_callback = self._reload_office_source
        try:
            pdf_tab.load_office_pdf(src, rendered, engine_label=engine_label, is_preview=preview)
        except Exception as exc:
            pdf_tab.deleteLater()
            QMessageBox.warning(self, "Office 뷰어 오류", f"변환된 PDF를 열 수 없습니다:\n{exc}")
            return False

        pdf_tab.dirty_changed.connect(lambda _d, t=pdf_tab: self._on_tab_dirty_changed(t))
        pdf_tab.content_changed.connect(lambda t=pdf_tab: self._on_tab_content_changed(t))
        pdf_tab.zoom_step_requested.connect(self.adjust_zoom)
        pdf_tab.file_dropped.connect(self.open_file)
        pdf_tab.status_message.connect(self.status_msg_label.setText)
        pdf_tab.file_saved.connect(self._on_pdf_file_saved)
        pdf_tab.pdf_copy_saved.connect(lambda ps: self._refresh_sidebar_folder_if_matches(Path(ps)))
        pdf_tab.convert_to_markdown_requested.connect(
            lambda t=pdf_tab: self.convert_pdf_tab_to_markdown(t)
        )

        if preview and reusable_preview is not None:
            replace_idx = self._index_of_tab(reusable_preview)
        elif activate and self._tabs and self.current_tab.is_reusable_blank():
            replace_idx = self._index_of_tab(self.current_tab)
        else:
            replace_idx = -1

        if replace_idx >= 0:
            idx = self._replace_tab_widget(replace_idx, pdf_tab)
        else:
            self.tab_bar.blockSignals(True)
            self._tabs.append(pdf_tab)
            self.tabs_stack.addWidget(pdf_tab)
            idx = self.tab_bar.addTab(pdf_tab.tab_label())
            self.tab_bar.setTabToolTip(idx, pdf_tab.tooltip_text())
            self.tab_bar.blockSignals(False)
        self._sync_tab_header_and_title(pdf_tab)

        if 0 < initial_page < pdf_tab.page_count():
            pdf_tab.jump_to_page(initial_page)

        if activate:
            self.tab_bar.setCurrentIndex(idx)
            self._on_tab_bar_changed(idx)
        self._sync_file_watcher()
        if self.toc_panel.current_folder() is None:
            self.toc_panel.set_folder(src.parent)
        self.toc_panel.highlight_active_file(src)
        if not preview:
            self.settings.add_recent_file(src)
            self._rebuild_recent_menu()
        if activate:
            eng = f" · {engine_label}" if engine_label else ""
            if preview:
                self.status_msg_label.setText(
                    f"미리보기 (읽기 전용{eng}): {src.name} — '열기'·더블클릭·'탭에 고정' 시 유지됨"
                )
            else:
                self.status_msg_label.setText(
                    f"문서 뷰어 열림 (읽기 전용{eng}): {src} ({pdf_tab.page_count()}페이지)"
                )
        return True

    def open_pdf_tab(
        self,
        file_path: str | Path,
        initial_page: int = 0,
        activate: bool = True,
        preview: bool = False,
    ) -> bool:
        p = Path(file_path).resolve()
        if not p.exists() or not p.is_file():
            QMessageBox.warning(self, "PDF 열기 오류", f"파일을 찾을 수 없습니다:\n{p}")
            return False

        for idx, existing_tab in enumerate(self._tabs):
            if existing_tab.is_pdf_tab and not getattr(existing_tab, "is_read_only_viewer", False) and existing_tab.file_path == p:
                was_preview = bool(getattr(existing_tab, "is_preview", False))
                if not preview and was_preview:
                    self.pin_preview_tab(existing_tab)
                if activate:
                    self.tab_bar.setCurrentIndex(idx)
                if initial_page > 0:
                    existing_tab.jump_to_page(initial_page)
                if not preview and was_preview:
                    self.status_msg_label.setText(f"탭에 고정됨: {p.name}")
                elif preview:
                    self.status_msg_label.setText(f"미리보기 탭으로 이동: {p.name}")
                else:
                    self.status_msg_label.setText(f"열려 있는 PDF 탭으로 이동: {p.name}")
                return True

        reusable_preview = self._find_reusable_preview_tab() if preview else None
        if preview and reusable_preview is not None and getattr(reusable_preview, "is_pdf_tab", False):
            try:
                reusable_preview.load_pdf(p, is_preview=True)
            except Exception as exc:
                QMessageBox.warning(self, "PDF 열기 오류", f"PDF 파일을 열 수 없습니다:\n{exc}")
                return False
            idx = self._index_of_tab(reusable_preview)
            if 0 < initial_page < reusable_preview.page_count():
                reusable_preview.jump_to_page(initial_page)
            self._sync_tab_header_and_title(reusable_preview)
            if activate and idx >= 0:
                if self.tab_bar.currentIndex() != idx:
                    self.tab_bar.setCurrentIndex(idx)
                else:
                    self._on_tab_bar_changed(idx)
            self._sync_file_watcher()
            if self.toc_panel.current_folder() is None:
                self.toc_panel.set_folder(p.parent)
            self.toc_panel.highlight_active_file(p)
            if activate:
                self.status_msg_label.setText(
                    f"미리보기 (PDF): {p.name} — '열기'·더블클릭·편집 시 탭에 고정됨"
                )
            return True

        pdf_tab = PdfTab(palette=self._palette, typo=self._typo)
        pdf_tab.default_save_dir_getter = self._default_save_directory
        try:
            pdf_tab.load_pdf(p, is_preview=preview)
        except Exception as exc:
            pdf_tab.deleteLater()
            QMessageBox.warning(self, "PDF 열기 오류", f"PDF 파일을 열 수 없습니다:\n{exc}")
            return False

        pdf_tab.dirty_changed.connect(lambda _d, t=pdf_tab: self._on_tab_dirty_changed(t))
        pdf_tab.content_changed.connect(lambda t=pdf_tab: self._on_tab_content_changed(t))
        pdf_tab.zoom_step_requested.connect(self.adjust_zoom)
        pdf_tab.file_dropped.connect(self.open_file)
        pdf_tab.status_message.connect(self.status_msg_label.setText)
        pdf_tab.file_saved.connect(self._on_pdf_file_saved)
        pdf_tab.pdf_copy_saved.connect(lambda ps: self._refresh_sidebar_folder_if_matches(Path(ps)))
        pdf_tab.convert_to_markdown_requested.connect(
            lambda t=pdf_tab: self.convert_pdf_tab_to_markdown(t)
        )

        if preview and reusable_preview is not None:
            replace_idx = self._index_of_tab(reusable_preview)
        elif activate and self._tabs and self.current_tab.is_reusable_blank():
            replace_idx = self._index_of_tab(self.current_tab)
        else:
            replace_idx = -1

        if replace_idx >= 0:
            idx = self._replace_tab_widget(replace_idx, pdf_tab)
        else:
            self.tab_bar.blockSignals(True)
            self._tabs.append(pdf_tab)
            self.tabs_stack.addWidget(pdf_tab)
            idx = self.tab_bar.addTab(pdf_tab.tab_label())
            self.tab_bar.setTabToolTip(idx, pdf_tab.tooltip_text())
            self.tab_bar.blockSignals(False)
        self._sync_tab_header_and_title(pdf_tab)

        if 0 < initial_page < pdf_tab.page_count():
            pdf_tab.jump_to_page(initial_page)

        if activate:
            self.tab_bar.setCurrentIndex(idx)
            self._on_tab_bar_changed(idx)
        self._sync_file_watcher()
        if self.toc_panel.current_folder() is None:
            self.toc_panel.set_folder(p.parent)
        self.toc_panel.highlight_active_file(p)
        if not preview:
            self.settings.add_recent_file(p)
            self._rebuild_recent_menu()
        if activate:
            if preview:
                self.status_msg_label.setText(
                    f"미리보기 (PDF): {p.name} — '열기'·더블클릭·편집 시 탭에 고정됨"
                )
            else:
                self.status_msg_label.setText(
                    f"PDF 열림: {p} ({pdf_tab.page_count()}페이지 · 주석/페이지 편집 및 저장 가능)"
                )
        return True

    def _on_pdf_file_saved(self, path_str: str) -> None:
        p = Path(path_str).resolve()
        self._sync_file_watcher()
        self._refresh_sidebar_folder_if_matches(p)
        self.toc_panel.highlight_active_file(p)
        self.settings.add_recent_file(p)
        self._rebuild_recent_menu()
        for tab in self._tabs:
            if tab.is_pdf_tab and tab.file_path == p:
                self._sync_tab_header_and_title(tab)
        self._refresh_toc_and_stats()

    def convert_pdf_tab_to_markdown(self, tab: Optional[PdfTab] = None) -> bool:
        src_tab = tab or self.current_tab
        if not getattr(src_tab, "is_pdf_tab", False):
            return False

        office_src = getattr(src_tab, "source_office_path", None)
        if getattr(src_tab, "is_read_only_viewer", False) and office_src is not None and office_src.suffix.lower() in (".docx", ".pptx"):
            try:
                md_text, badge, summary = import_document_to_markdown(office_src)
            except Exception as exc:
                QMessageBox.warning(self, "MD 변환 오류", f"문서를 마크다운으로 변환하지 못했습니다:\n{exc}")
                return False
            stem = office_src.stem
            target_tab = self._create_tab(activate=True)
            target_tab.load_markdown(
                md_text,
                file_path=None,
                display_override=f"{stem}.md ({badge})",
                suggested_save_path=office_src.with_suffix(".md"),
                is_sample=False,
                mark_dirty=True,
                source_import_path=office_src,
            )
            self._sync_tab_header_and_title(target_tab)
            self._sync_mode_chrome(target_tab)
            self._refresh_toc_and_stats()
            self.status_msg_label.setText(
                f"{badge} → 마크다운 변환 완료 ({summary}): {stem}.md — Ctrl+S로 저장 가능"
            )
            return True

        try:
            md_text, pages = pdf_bytes_to_markdown(
                src_tab.export_current_bytes(),
                source_name=src_tab.display_title(),
            )
        except Exception as exc:
            QMessageBox.warning(self, "MD 변환 오류", f"PDF를 마크다운으로 변환하지 못했습니다:\n{exc}")
            return False

        src_path = src_tab.file_path
        stem = src_path.stem if src_path is not None else Path(src_tab.display_title()).stem
        target_tab = self._create_tab(activate=True)
        target_tab.load_markdown(
            md_text,
            file_path=None,
            display_override=f"{stem}.md (PDF)",
            suggested_save_path=src_path.with_suffix(".md") if src_path is not None else None,
            is_sample=False,
            mark_dirty=True,
        )
        self._sync_tab_header_and_title(target_tab)
        self._sync_mode_chrome(target_tab)
        self._refresh_toc_and_stats()
        self.status_msg_label.setText(
            f"PDF → 마크다운 변환 완료 ({pages}페이지): {stem}.md — Ctrl+S로 저장 가능"
        )
        return True

    def open_link(self, href: str) -> bool:
        """Open external URLs in browser, #heading within doc, or local .md/.doc in a new tab."""
        raw = (href or "").strip()
        if not raw:
            return False

        if raw.startswith("#"):
            target_slug = unquote(raw[1:]).strip().lower().replace("-", " ")
            entries, _, _ = self.current_tab.get_toc_and_stats()
            for entry in entries:
                norm_title = entry.title.strip().lower()
                if norm_title == target_slug or target_slug in norm_title:
                    self._active_editor().jump_to_block(entry.block_number)
                    return True
            return False

        if raw.startswith(("http://", "https://", "mailto:")):
            QDesktopServices.openUrl(QUrl(raw))
            return True

        # Local link resolution (supports file:// URLs and relative paths + #anchor)
        clean_path = unquote(raw.split("#", 1)[0])
        if clean_path.startswith("file://"):
            local_p = Path(QUrl(raw).toLocalFile())
        else:
            cand = Path(clean_path)
            if not cand.is_absolute():
                base_dir = self.current_tab.effective_base_dir()
                cand = (Path(base_dir) / cand) if base_dir else cand
            local_p = cand.resolve()

        if not local_p.exists():
            msg = f"링크 파일을 찾을 수 없습니다: {local_p}"
            self.status_msg_label.setText(msg)
            if self.isVisible() and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                QMessageBox.warning(self, "링크 열기 오류", msg)
            return False

        if local_p.is_file() and local_p.suffix.lower() in ALL_OPEN_EXTENSIONS:
            return self.open_file(local_p)

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(local_p)))
        return True

    def handle_external_open_requests(self, paths: list[str]) -> None:
        """Receive file paths from another Maru Note launch (single-instance)."""
        for p in paths:
            if p and Path(p).exists():
                self.open_file(p)
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------------
    # Side-by-Side File Comparison (Stage 2 CompareTab)
    # ------------------------------------------------------------------

    def open_compare_tab(
        self,
        left_path: Optional[Path] = None,
        right_path: Optional[Path] = None,
        left_text: Optional[str] = None,
        right_text: Optional[str] = None,
        left_label: str = "",
        right_label: str = "",
        left_read_only: bool = False,
        right_read_only: bool = False,
        left_encoding: str = "utf-8",
        right_encoding: str = "utf-8",
        left_eol: str = "\n",
        right_eol: str = "\n",
        left_dirty: bool = False,
        right_dirty: bool = False,
        ignore_whitespace: bool = False,
        draft_review_mode: bool = False,
        base_original_text: Optional[str] = None,
        left_staged_dirty: bool = False,
        space_br_applied_count: int = 0,
        activate: bool = True,
    ) -> CompareTab:
        l_p = Path(left_path).resolve() if left_path is not None else None
        r_p = Path(right_path).resolve() if right_path is not None else None

        if left_text is None:
            if l_p is not None and l_p.exists():
                left_text, left_encoding, left_eol = read_text_with_meta(l_p)
            else:
                left_text = ""
        if right_text is None:
            if r_p is not None and r_p.exists():
                right_text, right_encoding, right_eol = read_text_with_meta(r_p)
            else:
                right_text = ""

        cmp_tab = CompareTab(palette=self._palette, typo=self._typo, draft_store=self.draft_store)
        cmp_tab.default_save_dir_getter = self._default_save_directory
        cmp_tab.dirty_changed.connect(lambda _d, t=cmp_tab: self._on_tab_dirty_changed(t))
        cmp_tab.content_changed.connect(lambda t=cmp_tab: self._on_tab_content_changed(t))
        cmp_tab.zoom_step_requested.connect(self.adjust_zoom)
        cmp_tab.status_message.connect(self.status_msg_label.setText)
        cmp_tab.file_saved.connect(self._on_compare_file_saved)
        cmp_tab.original_committed.connect(self._on_compare_original_committed)

        cmp_tab.load_sides(
            left_text=left_text,
            right_text=right_text,
            left_path=l_p,
            right_path=r_p,
            left_label=left_label,
            right_label=right_label,
            left_encoding=left_encoding,
            right_encoding=right_encoding,
            left_eol=left_eol,
            right_eol=right_eol,
            left_read_only=left_read_only,
            right_read_only=right_read_only,
            left_dirty=left_dirty,
            right_dirty=right_dirty,
            ignore_whitespace=ignore_whitespace,
            draft_review_mode=draft_review_mode,
            base_original_text=base_original_text,
            left_staged_dirty=left_staged_dirty,
            space_br_applied_count=space_br_applied_count,
        )

        self._tabs.append(cmp_tab)
        self.tabs_stack.addWidget(cmp_tab)

        self.tab_bar.blockSignals(True)
        idx = self.tab_bar.addTab(cmp_tab.tab_label())
        self.tab_bar.setTabToolTip(idx, cmp_tab.tooltip_text())
        self.tab_bar.blockSignals(False)
        self._sync_tab_header_and_title(cmp_tab)

        if activate:
            self.tab_bar.setCurrentIndex(idx)
            self._on_tab_bar_changed(idx)
            prefix_msg = "원문 ↔ 수정본 비교 열림" if draft_review_mode else "비교 탭 열림"
            self.status_msg_label.setText(f"{prefix_msg}: {cmp_tab.display_title()}")
        if self.settings.get("restore_session", True):
            self._session_save_timer.start()
        return cmp_tab

    def _on_compare_original_committed(self, path_str: str, commit_source: str) -> None:
        p = Path(path_str).resolve()
        s_p = str(p)
        self._saving_paths.add(s_p)
        QTimer.singleShot(400, lambda target=s_p: self._saving_paths.discard(target))
        if commit_source == "draft_right":
            for t in list(self._tabs):
                if not t.is_compare_tab and not t.is_pdf_tab and t.file_path == p:
                    t.set_dirty(False)
                    self._reload_tab_from_disk(t)

    def _on_compare_file_saved(self, path_str: str) -> None:
        p = Path(path_str).resolve()
        s_p = str(p)
        self._saving_paths.add(s_p)
        QTimer.singleShot(400, lambda target=s_p: self._saving_paths.discard(target))
        self._sync_file_watcher()
        self._refresh_sidebar_folder_if_matches(p)
        self.settings.add_recent_file(p)
        self._rebuild_recent_menu()
        for t in list(self._tabs):
            if not t.is_compare_tab and not t.is_pdf_tab and t.file_path == p and not t.is_dirty:
                self._reload_tab_from_disk(t)

    def _resolve_compare_spec(self, spec: tuple[str, object]) -> Optional[dict]:
        kind, val = spec
        if kind == "tab":
            idx = int(val)
            if not (0 <= idx < len(self._tabs)) or self._tabs[idx].is_compare_tab or self._tabs[idx].is_pdf_tab:
                return None
            t = self._tabs[idx]
            return {
                "path": t.file_path,
                "text": t.current_markdown(),
                "label": t.display_title(),
                "encoding": t.file_encoding,
                "eol": t.file_line_ending,
                "read_only": False,
                "dirty": t.is_dirty,
            }
        p = Path(str(val)).resolve()
        if not p.exists() or not p.is_file():
            QMessageBox.warning(self, "파일 비교 오류", f"파일을 찾을 수 없습니다:\n{p}")
            return None
        try:
            text, enc, eol = read_text_with_meta(p)
        except OSError as exc:
            QMessageBox.warning(self, "파일 읽기 오류", f"파일을 읽을 수 없습니다:\n{exc}")
            return None
        is_orig = kind == "disk_original"
        return {
            "path": p,
            "text": text,
            "label": f"{p.name} (원본)" if is_orig else p.name,
            "encoding": enc,
            "eol": eol,
            "read_only": is_orig,
            "dirty": False,
        }

    def open_compare_dialog(
        self,
        prefill_left: Optional[Path] = None,
        prefill_right: Optional[Path] = None,
    ) -> Optional[CompareTab]:
        open_tabs = [
            (i, t.display_title(), t.file_path)
            for i, t in enumerate(self._tabs)
            if not t.is_compare_tab and not t.is_pdf_tab
        ]
        cur_idx = self.tab_bar.currentIndex()
        if not (0 <= cur_idx < len(self._tabs)) or self._tabs[cur_idx].is_compare_tab or self._tabs[cur_idx].is_pdf_tab:
            cur_idx_arg = open_tabs[0][0] if open_tabs else None
        else:
            cur_idx_arg = cur_idx

        base_dir = self.current_tab.effective_base_dir() or str(
            self.toc_panel.current_folder() or Path.home()
        )
        dlg = ComparePickerDialog(
            open_tabs=open_tabs,
            current_tab_index=cur_idx_arg,
            prefill_left=prefill_left,
            prefill_right=prefill_right,
            default_dir=base_dir,
            parent=self,
        )
        if dlg.exec() != ComparePickerDialog.DialogCode.Accepted:
            return None

        l_spec, r_spec, ignore_ws = dlg.selected_specs()
        if l_spec[0] == "disk_original" and r_spec[0] == "tab":
            t_idx = int(r_spec[1])
            if 0 <= t_idx < len(self._tabs):
                return self.compare_current_with_disk_original(self._tabs[t_idx])

        left_info = self._resolve_compare_spec(l_spec)
        right_info = self._resolve_compare_spec(r_spec)
        if left_info is None or right_info is None:
            return None

        return self.open_compare_tab(
            left_path=left_info["path"],
            right_path=right_info["path"],
            left_text=left_info["text"],
            right_text=right_info["text"],
            left_label=left_info["label"],
            right_label=right_info["label"],
            left_read_only=left_info["read_only"],
            right_read_only=right_info["read_only"],
            left_encoding=left_info["encoding"],
            right_encoding=right_info["encoding"],
            left_eol=left_info["eol"],
            right_eol=right_info["eol"],
            left_dirty=left_info["dirty"],
            right_dirty=right_info["dirty"],
            ignore_whitespace=ignore_ws,
        )

    def compare_current_with_disk_original(
        self, tab: Optional[DocumentTab] = None
    ) -> Optional[CompareTab]:
        target_tab = tab or self.current_tab
        if target_tab.is_compare_tab or target_tab.is_pdf_tab or target_tab.file_path is None:
            if target_tab.is_pdf_tab:
                self.status_msg_label.setText("텍스트·코드 문서에서 디스크 원본 비교를 사용할 수 있습니다")
            else:
                self.status_msg_label.setText("먼저 디스크에 저장된 문서를 열어 주세요")
            return self.open_compare_dialog()
        p = target_tab.file_path.resolve()
        if not p.exists():
            QMessageBox.warning(self, "파일 비교 오류", f"디스크에서 원본 파일을 찾을 수 없습니다:\n{p}")
            return None

        for idx, existing in enumerate(self._tabs):
            if (
                existing.is_compare_tab
                and getattr(existing, "draft_review_mode", False)
                and existing.left_path == p
            ):
                self.tab_bar.setCurrentIndex(idx)
                self.status_msg_label.setText(f"열려 있는 원문 ↔ 수정본 탭으로 이동: {p.name}")
                return existing

        try:
            orig_text, orig_enc, orig_eol = read_text_with_meta(p)
        except OSError as exc:
            QMessageBox.warning(self, "파일 읽기 오류", f"원본 파일을 읽을 수 없습니다:\n{exc}")
            return None

        existing_draft = self.draft_store.load_draft(p)
        if target_tab.is_dirty:
            left_text = orig_text
            right_text = target_tab.current_markdown()
            staged_dirty = False
            sb_count = 0
        elif existing_draft is not None:
            left_text = (
                existing_draft.staged_left_text
                if existing_draft.staged_left_text is not None
                else orig_text
            )
            right_text = existing_draft.draft_text
            staged_dirty = existing_draft.staged_left_text is not None
            sb_count = existing_draft.space_br_applied_count
        else:
            left_text = orig_text
            right_text = orig_text
            staged_dirty = False
            sb_count = 0

        orig_norm = orig_text.replace("\r\n", "\n").replace("\r", "\n")
        right_norm = right_text.replace("\r\n", "\n").replace("\r", "\n")
        right_dirty = bool(target_tab.is_dirty or (right_norm != orig_norm))

        cmp_tab = self.open_compare_tab(
            left_path=p,
            right_path=p,
            left_text=left_text,
            right_text=right_text,
            left_label=f"{p.name} (원본)",
            right_label=f"{p.name} (수정본)",
            left_read_only=True,
            right_read_only=False,
            left_encoding=orig_enc,
            right_encoding=target_tab.file_encoding or orig_enc,
            left_eol=orig_eol,
            right_eol=target_tab.file_line_ending or orig_eol,
            left_dirty=False,
            right_dirty=right_dirty,
            ignore_whitespace=False,
            draft_review_mode=True,
            base_original_text=orig_text,
            left_staged_dirty=staged_dirty,
            space_br_applied_count=sb_count,
        )
        if right_dirty or staged_dirty:
            cmp_tab.flush_draft_to_storage(quiet=True)
        return cmp_tab

    def _compare_two_tabs(self, idx_a: int, idx_b: int) -> Optional[CompareTab]:
        info_a = self._resolve_compare_spec(("tab", idx_a))
        info_b = self._resolve_compare_spec(("tab", idx_b))
        if info_a is None or info_b is None:
            return None
        return self.open_compare_tab(
            left_path=info_a["path"],
            right_path=info_b["path"],
            left_text=info_a["text"],
            right_text=info_b["text"],
            left_label=info_a["label"],
            right_label=info_b["label"],
            left_encoding=info_a["encoding"],
            right_encoding=info_b["encoding"],
            left_eol=info_a["eol"],
            right_eol=info_b["eol"],
            left_dirty=info_a["dirty"],
            right_dirty=info_b["dirty"],
        )

    def _compare_explorer_file_with_current(self, path_str: str) -> Optional[CompareTab]:
        p = Path(path_str).resolve()
        if not p.exists() or not p.is_file():
            return None
        cur = self.current_tab
        if cur.is_compare_tab or cur.is_pdf_tab or cur.is_reusable_blank():
            return self.open_compare_dialog(prefill_left=p)
        try:
            left_text, left_enc, left_eol = read_text_with_meta(p)
        except OSError as exc:
            QMessageBox.warning(self, "파일 읽기 오류", f"파일을 읽을 수 없습니다:\n{exc}")
            return None
        return self.open_compare_tab(
            left_path=p,
            right_path=cur.file_path,
            left_text=left_text,
            right_text=cur.current_markdown(),
            left_label=p.name,
            right_label=cur.display_title(),
            left_encoding=left_enc,
            right_encoding=cur.file_encoding,
            left_eol=left_eol,
            right_eol=cur.file_line_ending,
            left_dirty=False,
            right_dirty=cur.is_dirty,
        )

    def _compare_explorer_file_with_picker(self, path_str: str) -> Optional[CompareTab]:
        p = Path(path_str).resolve()
        return self.open_compare_dialog(prefill_left=p if p.exists() else None)

    def _collect_open_markdown_overrides(
        self,
    ) -> tuple[dict[Path, str], list[DocumentTagSummary]]:
        overrides: dict[Path, str] = {}
        tab_summaries: list[DocumentTagSummary] = []
        for tab in self._tabs:
            if tab.is_compare_tab or tab.is_pdf_tab or tab.is_non_markdown():
                continue
            md_text = tab.current_markdown()
            resolved = tab.file_path.resolve() if tab.file_path is not None else None
            if resolved is not None:
                overrides[resolved] = md_text
            tab_summaries.append(
                analyze_markdown_tags_and_hashes(
                    md_text,
                    display_name=tab.display_title(),
                    file_path=resolved,
                )
            )
        return overrides, tab_summaries

    def _refresh_sidebar_tags(self) -> list[DocumentTagSummary]:
        overrides, tab_summaries = self._collect_open_markdown_overrides()
        folder = self.toc_panel.current_folder()
        if folder is not None and folder.is_dir():
            summaries = scan_folder_markdown_summaries(
                folder,
                include_subfolders=True,
                open_overrides=overrides,
            )
            seen = {s.file_path.resolve() for s in summaries if s.file_path is not None}
            for ts in tab_summaries:
                if ts.file_path is None or ts.file_path.resolve() not in seen:
                    summaries.append(ts)
            scope_label = f"폴더: {folder.name}"
        else:
            summaries = tab_summaries
            scope_label = f"열린 탭 ({len(tab_summaries)})"
        self.toc_panel.update_tag_summaries(summaries, scope_label=scope_label)
        return summaries

    def _on_sidebar_tab_changed(self, tab_name: str) -> None:
        self.settings.set("sidebar_tab", tab_name)
        if tab_name == "tags":
            self._refresh_sidebar_tags()

    def _on_document_tag_clicked(self, tag: str) -> None:
        self._set_toc_visible(True)
        self._refresh_sidebar_tags()
        self.toc_panel.select_tag_filter(tag)
        self.settings.set("sidebar_tab", "tags")
        self.status_msg_label.setText(f"태그 필터 적용: #{tag}")

    def _on_document_tags_changed(self) -> None:
        if self.toc_panel.active_tab() == "tags":
            self._refresh_sidebar_tags()

    def _focus_open_tab_by_title(self, title: str) -> None:
        for idx, tab in enumerate(self._tabs):
            if not tab.is_compare_tab and not tab.is_pdf_tab and tab.display_title() == title:
                self.tab_bar.setCurrentIndex(idx)
                return

    def open_tag_hash_report_dialog(
        self,
        folder: Optional[Path] = None,
        initial_tag: Optional[str] = None,
    ) -> None:
        overrides, tab_summaries = self._collect_open_markdown_overrides()
        target_folder = folder
        if target_folder is None:
            cur_dir = self.toc_panel.current_folder()
            if cur_dir is not None and cur_dir.is_dir():
                target_folder = cur_dir
            elif self.current_file is not None and self.current_file.parent.is_dir():
                target_folder = self.current_file.parent
        dlg = TagHashReportDialog(
            folder=target_folder,
            open_tab_summaries=tab_summaries,
            open_overrides=overrides,
            initial_tag=initial_tag,
            parent=self,
        )
        if dlg.exec() != TagHashReportDialog.DialogCode.Accepted:
            return
        if dlg.selected_files_to_open or dlg.selected_titles_to_open:
            opened = 0
            for p_str in dlg.selected_files_to_open:
                p = Path(p_str)
                if p.is_file():
                    self.open_file(p)
                    opened += 1
            for title in dlg.selected_titles_to_open:
                self._focus_open_tab_by_title(title)
                opened += 1
            if opened:
                self.status_msg_label.setText(f"선택한 문서 {opened}개를 열었습니다")
            return
        if dlg.open_in_tab_markdown:
            target_tab = (
                self.current_tab
                if self.current_tab.is_reusable_blank()
                else self._create_tab(activate=True)
            )
            target_tab.load_markdown(
                dlg.open_in_tab_markdown,
                file_path=None,
                display_override=dlg.open_in_tab_title or "[태그·해시 요약].md",
                is_sample=False,
                mark_dirty=False,
            )
            self._sync_tab_header_and_title(target_tab)
            self._sync_mode_chrome(target_tab)
            self._refresh_toc_and_stats()
            self.status_msg_label.setText("문서별 태그 · 해시 요약 탭을 열었습니다")

    def save_file(self, tab: Optional[DocumentTab] = None) -> bool:
        target_tab = tab or self.current_tab
        if target_tab.is_compare_tab:
            return target_tab.save_active_or_modified()
        if target_tab.is_pdf_tab:
            pre_path = str(target_tab.file_path.resolve()) if target_tab.file_path else ""
            if pre_path:
                self._saving_paths.add(pre_path)
            ok = target_tab.save_pdf()
            if pre_path:
                QTimer.singleShot(400, lambda nt=pre_path: self._saving_paths.discard(nt))
            return ok
        if target_tab.file_path is None:
            return self.save_file_as(target_tab)
        return self._write_tab_to_path(target_tab, target_tab.file_path)

    def save_file_as(self, tab: Optional[DocumentTab] = None) -> bool:
        target_tab = tab or self.current_tab
        sidebar_dir = self._default_save_directory()
        if target_tab.is_compare_tab:
            return target_tab.save_active_side_as(default_dir=sidebar_dir)
        if target_tab.is_pdf_tab:
            return target_tab.save_pdf_as(default_dir=sidebar_dir)
        default_title = target_tab.display_title()
        for tag_suffix in (" (PDF)", " (Word)", " (PowerPoint)", " (HTML)", " (CSV)", " (TSV)"):
            default_title = default_title.replace(tag_suffix, "")
        if target_tab.file_path is not None:
            default_name = target_tab.file_path.name
        elif target_tab.suggested_save_path is not None:
            default_name = target_tab.suggested_save_path.name
        else:
            default_name = default_title
        if sidebar_dir is not None:
            default_path = sidebar_dir / default_name
        else:
            default_path = (
                target_tab.file_path
                or target_tab.suggested_save_path
                or (Path.home() / default_name)
            )
        path_str, selected_filter = QFileDialog.getSaveFileName(
            self,
            "다른 이름으로 저장 (MD · TXT · SQL · Python · BAT · JSON · PDF · Word)",
            str(default_path),
            "Markdown 파일 (*.md);;"
            "텍스트 파일 (*.txt);;"
            "SQL 스크립트 (*.sql);;"
            "Python 파일 (*.py);;"
            "배치 스크립트 (*.bat *.cmd);;"
            "JSON 파일 (*.json);;"
            "PDF 문서 (*.pdf);;"
            "Word 문서 (*.docx);;"
            "모든 파일 (*.*)",
        )
        if not path_str:
            return False

        target = Path(path_str)
        if not target.suffix:
            if "*.txt" in selected_filter:
                target = target.with_suffix(".txt")
            elif "*.sql" in selected_filter:
                target = target.with_suffix(".sql")
            elif "*.py" in selected_filter:
                target = target.with_suffix(".py")
            elif "*.bat" in selected_filter or "*.cmd" in selected_filter:
                target = target.with_suffix(".bat")
            elif "*.json" in selected_filter:
                target = target.with_suffix(".json")
            elif "*.pdf" in selected_filter:
                target = target.with_suffix(".pdf")
            elif "*.docx" in selected_filter:
                target = target.with_suffix(".docx")
            elif target_tab.code_language == "sql":
                target = target.with_suffix(".sql")
            elif target_tab.code_language == "python":
                target = target.with_suffix(".py")
            elif target_tab.code_language == "batch":
                target = target.with_suffix(".bat")
            elif target_tab.code_language == "json":
                target = target.with_suffix(".json")
            else:
                target = target.with_suffix(".md")
        return self._write_tab_to_path(target_tab, target)

    def _write_tab_to_path(
        self, tab: DocumentTab, target: Path, is_auto_save: bool = False
    ) -> bool:
        suffix = target.suffix.lower()
        norm_target = str(target.resolve())
        self._saving_paths.add(norm_target)
        try:
            if suffix == ".pdf":
                export_pdf(
                    md_text=tab.exportable_markdown(),
                    output_path=target,
                    title=tab.display_title(),
                    typo=self._typo,
                    base_dir=tab.effective_base_dir(),
                )
                self._refresh_sidebar_folder_if_matches(target)
                tab.set_dirty(False)
                self._sync_tab_header_and_title(tab)
                self.status_msg_label.setText(f"PDF 저장 완료: {target}")
                return True

            if suffix == ".docx":
                export_docx(
                    md_text=tab.exportable_markdown(),
                    output_path=target,
                    title=tab.display_title(),
                    typo=self._typo,
                    base_dir=tab.effective_base_dir(),
                )
                self._refresh_sidebar_folder_if_matches(target)
                tab.set_dirty(False)
                self._sync_tab_header_and_title(tab)
                self.status_msg_label.setText(f"Word 문서 저장 완료: {target}")
                return True

            out_enc = (
                tab.file_encoding
                if (tab.file_path is not None and suffix == tab.file_path.suffix.lower())
                else "utf-8"
            )
            out_eol = tab.file_line_ending if tab.file_path is not None else "\n"
            if suffix == ".txt" and tab.is_markdown_file():
                export_txt(tab.current_plain_text(), target)
                out_enc = "utf-8"
                out_eol = "\n"
            else:
                write_text_with_meta(target, tab.current_markdown(), out_enc, out_eol)
        except OSError as exc:
            if not is_auto_save:
                QMessageBox.critical(self, "저장 오류", f"파일 저장에 실패했습니다:\n{exc}")
            return False
        except Exception as exc:
            if not is_auto_save:
                QMessageBox.critical(self, "저장 오류", f"파일 저장 중 오류가 발생했습니다:\n{exc}")
            return False
        finally:
            QTimer.singleShot(400, lambda nt=norm_target: self._saving_paths.discard(nt))

        old_non_md = tab.is_non_markdown()
        old_lang = tab.code_language
        tab.file_path = target.resolve()
        tab.suggested_save_path = None
        tab.source_import_path = None
        tab.display_name_override = None
        tab.is_sample = False
        tab.is_preview = False
        tab.file_encoding = out_enc
        tab.file_line_ending = out_eol
        tab.sync_file_kind_from_path()
        tab.record_disk_signature()
        tab.wysiwyg_editor.set_base_dir(tab.effective_base_dir())
        tab.preview_editor.set_base_dir(tab.effective_base_dir())
        if tab is self.current_tab:
            self.external_change_banner.hide()
        self._sync_file_watcher()
        self._refresh_sidebar_folder_if_matches(tab.file_path)
        self.toc_panel.highlight_active_file(tab.file_path)
        self.settings.add_recent_file(tab.file_path)
        self._rebuild_recent_menu()
        tab.set_dirty(False)
        self._sync_tab_header_and_title(tab)
        if (tab.is_non_markdown() != old_non_md or tab.code_language != old_lang) and tab is self.current_tab:
            self._sync_mode_chrome(tab)
            self._refresh_toc_and_stats()
            self.find_bar.attach_editor(tab.active_editor(), read_only=(tab.mode == "read"))
        prefix = "자동 저장됨" if is_auto_save else "저장됨"
        self.status_msg_label.setText(f"{prefix}: {tab.file_path}")
        return True

    def set_mode(self, new_mode: str) -> None:
        tab = self.current_tab
        if tab.is_compare_tab or tab.is_pdf_tab:
            return
        if tab.is_non_markdown() and new_mode in ("wysiwyg", "split"):
            new_mode = "raw"
        if new_mode not in ("wysiwyg", "raw", "split", "read") or new_mode == tab.mode:
            return

        tab.set_mode(new_mode)
        self._sync_mode_chrome(tab)
        self.find_bar.attach_editor(tab.active_editor(), read_only=(tab.mode == "read"))
        self._refresh_toc_and_stats()
        self._sync_toolbar_states()
        tab.active_editor().setFocus()
        if self.settings.get("restore_session", True):
            self._session_save_timer.start()

    # ------------------------------------------------------------------
    # Recent Files, TOC & Stats
    # ------------------------------------------------------------------

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        recents = self.settings.get_recent_files(existing_only=False)
        if not recents:
            empty = self.recent_menu.addAction("최근 파일 없음")
            empty.setEnabled(False)
            return
        for path_str in recents:
            p = Path(path_str)
            label = f"{p.name}   ({p.parent})"
            act = self.recent_menu.addAction(label)
            act.triggered.connect(lambda _chk=False, target=path_str: self.open_file(target))
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("목록 지우기", self._clear_recent_files)

    def _clear_recent_files(self) -> None:
        self.settings.clear_recent_files()
        self._rebuild_recent_menu()

    def _on_find_replace_modified(self) -> None:
        if not self.current_tab.is_compare_tab and not self.current_tab.is_pdf_tab:
            self.current_tab.mark_modified_from_find_replace()
        self._update_timer.start()

    def _refresh_toc_and_stats(self) -> None:
        entries, cur_block, stats = self.current_tab.get_toc_and_stats()
        self.toc_panel.update_entries(entries)
        self.toc_panel.highlight_for_block(cur_block)
        if self.current_tab.is_pdf_tab:
            self.status_stats_label.setText(self.current_tab.status_summary_text())
        else:
            self.status_stats_label.setText(
                f"글자: {stats.chars_with_spaces:,} (공백 제외 {stats.chars_without_spaces:,})  |  "
                f"단어: {stats.words:,}  |  줄: {stats.lines:,}  |  읽기: {stats.reading_minutes_label}"
            )

    def _on_toc_heading_clicked(self, block_number: int) -> None:
        tab = self.current_tab
        if tab.is_compare_tab:
            tab.jump_to_diff_index(block_number)
            return
        if tab.is_pdf_tab:
            tab.jump_to_page(block_number)
            return
        self._active_editor().jump_to_block(block_number)

    def _on_toc_toggled(self, checked: bool) -> None:
        self._set_toc_visible(checked)

    def _set_toc_visible(self, visible: bool, save: bool = True) -> None:
        self.toc_panel.setVisible(visible)
        self.toc_toggle_btn.blockSignals(True)
        self.toc_toggle_btn.setChecked(visible)
        self.toc_toggle_btn.blockSignals(False)
        if save:
            self.settings.set("show_toc", visible)

    # ------------------------------------------------------------------
    # Toolbar Sync & Insert Prompts
    # ------------------------------------------------------------------

    def _sync_toolbar_states(self) -> None:
        tab = self.current_tab
        if tab.is_compare_tab or tab.is_pdf_tab or tab.mode != "wysiwyg":
            return
        state = tab.wysiwyg_editor.get_active_format_state()
        self.heading_combo.blockSignals(True)
        idx = self.heading_combo.findData(min(4, state["heading_level"]))
        self.heading_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.heading_combo.blockSignals(False)

        self.btn_bold.setChecked(state["bold"])
        self.btn_italic.setChecked(state["italic"])
        self.btn_underline.setChecked(state["underline"])
        self.btn_strike.setChecked(state["strike"])
        self.btn_highlight.setChecked(state["highlight"])
        self.btn_inline_code.setChecked(state["inline_code"])
        self.btn_bullet.setChecked(state["bullet_list"])
        self.btn_numbered.setChecked(state["numbered_list"])
        self.btn_checklist.setChecked(state["checklist"])
        self.btn_quote.setChecked(state["blockquote"])
        self.toc_panel.highlight_for_block(state["block_number"])

    def _on_heading_combo_activated(self, _index: int) -> None:
        level = self.heading_combo.currentData()
        if isinstance(level, int):
            self._active_editor().set_heading_level(level)
            self._active_editor().setFocus()

    def open_find_bar(self, replace: bool = False) -> None:
        if self.current_tab.is_pdf_tab:
            self.current_tab.open_pdf_find_bar()
            return
        editor = self._active_editor()
        is_ro = editor.isReadOnly() if self.current_tab.is_compare_tab else (self.mode == "read")
        self.find_bar.attach_editor(editor, read_only=is_ro)
        selected = editor.textCursor().selectedText().replace("\u2029", " ").strip()
        if "\n" in selected or len(selected) > 80:
            selected = ""
        if replace and not is_ro:
            self.find_bar.open_replace(prefill=selected)
        else:
            self.find_bar.open_find(prefill=selected)

    def prompt_insert_link(self) -> None:
        if self.current_tab.is_compare_tab or self.current_tab.is_pdf_tab or self.mode == "read":
            return
        selected = self._active_editor().textCursor().selectedText()
        dlg = LinkDialog(initial_text=selected, parent=self)
        if dlg.exec() == LinkDialog.DialogCode.Accepted:
            text, url = dlg.values()
            self._active_editor().insert_link(text, url)

    def prompt_insert_table(self) -> None:
        if self.current_tab.is_compare_tab or self.current_tab.is_pdf_tab or self.mode == "read":
            return
        dlg = TableDialog(parent=self)
        if dlg.exec() == TableDialog.DialogCode.Accepted:
            rows, cols = dlg.dimensions()
            self._active_editor().insert_table(rows, cols)

    def prompt_insert_image(self) -> None:
        if self.current_tab.is_compare_tab or self.current_tab.is_pdf_tab or self.mode == "read":
            return
        start_dir = self.current_tab.effective_base_dir() or str(Path.home())
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "이미지 파일 선택",
            start_dir,
            "이미지 파일 (*.png *.jpg *.jpeg *.gif *.webp *.bmp)",
        )
        if path_str:
            self._active_editor().insert_image(path_str)

    # ------------------------------------------------------------------
    # Export & Print
    # ------------------------------------------------------------------

    def _default_export_stem(self) -> Path:
        tab = self.current_tab
        sidebar_dir = self._default_save_directory()
        if sidebar_dir is not None:
            if tab.file_path is not None:
                return sidebar_dir / tab.file_path.stem
            if tab.suggested_save_path is not None:
                return sidebar_dir / tab.suggested_save_path.stem
            return sidebar_dir / "문서"
        if tab.file_path is not None:
            return tab.file_path.with_suffix("")
        if tab.suggested_save_path is not None:
            return tab.suggested_save_path.with_suffix("")
        return Path.home() / "문서"

    def export_to_html(self) -> None:
        tab = self.current_tab
        if tab.is_compare_tab:
            self.status_msg_label.setText("비교 탭은 왼쪽/오른쪽 저장 버튼을 이용해 저장할 수 있습니다")
            return
        if tab.is_pdf_tab:
            self.status_msg_label.setText("PDF 탭은 'MD로 변환' 후 HTML로 내보낼 수 있습니다")
            return
        default_path = str(self._default_export_stem().with_suffix(".html"))
        path_str, _ = QFileDialog.getSaveFileName(
            self, "HTML로 내보내기", default_path, "HTML 파일 (*.html)"
        )
        if not path_str:
            return
        target = Path(path_str)
        if not target.suffix:
            target = target.with_suffix(".html")
        export_html(
            md_text=tab.exportable_markdown(),
            output_path=target,
            title=tab.display_title(),
            palette=self._palette,
            typo=self._typo,
        )
        self.status_msg_label.setText(f"HTML 내보내기 완료: {target}")

    def print_current_document(self) -> None:
        tab = self.current_tab
        if tab.is_compare_tab:
            self.status_msg_label.setText("비교 탭은 인쇄를 지원하지 않습니다")
            return
        if tab.is_pdf_tab:
            if tab.print_pdf(self):
                self.status_msg_label.setText("PDF 인쇄 작업을 전송했습니다")
            return
        printed = print_document(
            parent=self,
            md_text=tab.exportable_markdown(),
            title=tab.display_title(),
            typo=self._typo,
            base_dir=tab.effective_base_dir(),
        )
        if printed:
            self.status_msg_label.setText("인쇄 작업을 전송했습니다")

    # ------------------------------------------------------------------
    # Help, Activation, Drag-and-Drop & Close
    # ------------------------------------------------------------------

    def show_shortcuts_dialog(self) -> None:
        dlg = ShortcutsDialog(self)
        dlg.exec()

    def check_for_updates(self, preloaded_release=None) -> None:
        if is_msix_package():
            QDesktopServices.openUrl(QUrl(__store_url__))
            self.statusBar().showMessage(
                "Microsoft Store 패키지에서는 Store 앱을 통해 업데이트가 제공됩니다.",
                5000,
            )
            return
        if not isinstance(preloaded_release, ReleaseInfo):
            preloaded_release = None
        dlg = UpdateDialog(
            current_version=__version__,
            repo=__github_repo__,
            preloaded_release=preloaded_release,
            auto_start=(preloaded_release is None),
            palette=self._palette,
            typo=self._typo,
            parent=self,
        )
        dlg.install_started.connect(lambda _path: QTimer.singleShot(250, self.close))
        dlg.exec()

    def _start_silent_update_check(self) -> None:
        if is_msix_package():
            return
        worker = UpdateCheckWorker(repo=__github_repo__, timeout=5.0, parent=self)
        worker.finished_ok.connect(self._on_silent_update_found)
        worker.finished.connect(worker.deleteLater)
        self._startup_update_worker = worker
        worker.start()

    def _on_silent_update_found(self, release) -> None:
        if isinstance(release, ReleaseInfo) and is_newer_version(__version__, release.version):
            self._pending_update_release = release
            size_text = format_file_size(release.asset_size)
            kind = "경량 업데이트" if "update" in release.asset_name.lower() else "새 설치 파일"
            detail = f" ({kind}{', ' + size_text if size_text else ''})"
            self.update_banner_label.setText(
                f"새 버전 v{release.version}이(가) 출시되었습니다!{detail}"
            )
            self.update_banner.show()
            self.status_msg_label.setText(
                f"새 버전 v{release.version} 출시됨 — 상단 알림 배너 또는 도움말 → 업데이트 확인에서 설치할 수 있습니다"
            )

    def _on_update_banner_clicked(self) -> None:
        self.update_banner.hide()
        self.check_for_updates(preloaded_release=self._pending_update_release)

    def show_licenses_dialog(self) -> None:
        third_party_path = PROJECT_ROOT / "THIRD_PARTY_LICENSES.txt"
        license_path = PROJECT_ROOT / "LICENSE"
        sections: list[str] = []
        if third_party_path.is_file():
            sections.append(third_party_path.read_text(encoding="utf-8", errors="replace").strip())
        if license_path.is_file():
            sections.append(
                "============================================================\n"
                "Maru Note License (GNU AGPL-3.0)\n"
                "============================================================\n\n"
                + license_path.read_text(encoding="utf-8", errors="replace").strip()
            )
        if not sections:
            sections.append(
                f"{__app_display_name__} v{__version__}\n"
                f"Publisher: {__publisher__}\n"
                f"License: {__license__}\n"
                f"Source: https://github.com/{__github_repo__}\n"
                f"Privacy: {__privacy_url__}"
            )

        dlg = QDialog(self)
        dlg.setObjectName("LicensesDialog")
        dlg.setWindowTitle("오픈소스 라이선스 정보")
        dlg.resize(760, 560)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QLabel(
            f"<b>{__app_display_name__} v{__version__}</b> · "
            f"제작사: {__publisher__} · 라이선스: <b>{__license__}</b><br>"
            f'소스 코드: <a href="https://github.com/{__github_repo__}">'
            f"https://github.com/{__github_repo__}</a> · "
            f'개인정보 처리방침: <a href="{__privacy_url__}">PRIVACY.md</a>'
        )
        header.setOpenExternalLinks(True)
        header.setWordWrap(True)
        layout.addWidget(header)

        viewer = QPlainTextEdit(dlg)
        viewer.setReadOnly(True)
        viewer.setPlainText("\n\n".join(sections))
        layout.addWidget(viewer, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("닫기", dlg)
        close_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        dlg.exec()

    def show_about_dialog(self) -> None:
        repo_url = f"https://github.com/{__github_repo__}"
        QMessageBox.about(
            self,
            f"{__app_display_name__} 정보",
            f"<h3>{__app_display_name__} v{__version__}</h3>"
            f"<p><b>제작사:</b> {__publisher__} · Copyright © 2026 {__publisher__}<br>"
            f"<b>라이선스:</b> {__license__} (오픈소스)</p>"
            "<p>일반 메모장처럼 가볍고 편하게 마크다운(.md)과 문서·스크립트를 읽고 작성할 수 있는 "
            "데스크톱 뷰어 & 에디터입니다.</p>"
            "<p>• 위지윅 편집 / 원문(MD) / 좌우 분할 / 읽기 전용 & 집중 모드(F11)<br>"
            "• 하단 멀티 탭, 태그 클릭 단일 미리보기·고정, 세션 복원, 외부 변경 감지<br>"
            "• 좌우 파일 비교 · 원문↔수정본 SSD 임시저장 · 공백/&lt;br&gt; 선택 적용<br>"
            "• PDF 직접 뷰어·주석·페이지 편집 · 변환(.md) 및 .sql · .py · .bat · .json · Word 지원</p>"
            f'<p>GitHub: <a href="{repo_url}">{repo_url}</a><br>'
            f'개인정보 처리방침: <a href="{__privacy_url__}">PRIVACY.md</a></p>',
        )

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._check_active_tab_external_change()
        super().changeEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in ALL_OPEN_EXTENSIONS:
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            dropped_paths = [
                url.toLocalFile()
                for url in event.mimeData().urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in ALL_OPEN_EXTENSIONS
            ]
            if dropped_paths:
                event.acceptProposedAction()
                for local_path in dropped_paths:
                    self.open_file(local_path)
                return
        super().dropEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.settings.get("restore_session", True):
            self._save_session()
        else:
            for tab in list(self._tabs):
                if not self._confirm_discard_tab(tab):
                    event.ignore()
                    return
            self.settings.clear_session()

        try:
            if self._startup_update_worker and self._startup_update_worker.isRunning():
                self._startup_update_worker.setParent(None)
        except RuntimeError:
            pass

        self.settings.set(
            "window_geometry", [self.width(), self.height()], auto_save=True
        )
        event.accept()
