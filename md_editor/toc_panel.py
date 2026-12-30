"""Collapsible Sidebar with Table of Contents (TOC), Favorites, and Folder Explorer."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QDir, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from md_editor.doc_importer import ALL_OPEN_EXTENSIONS
from md_editor.icons import (
    EXPLORER_COLOR_PRESETS,
    make_color_swatch_icon,
    make_file_ext_icon,
    make_folder_icon,
    make_icon,
)
from md_editor.md_codec import TocEntry
from md_editor.md_tags import (
    DocumentTagSummary,
    aggregate_tag_counts,
    filter_summaries_by_query,
    parse_tag_query,
)
from md_editor.themes import LIGHT_PALETTE, ThemePalette

_CLOUD_KEYWORDS = (
    "google drive",
    "googledrive",
    "onedrive",
    "dropbox",
    "icloud",
    "mybox",
    "naver mybox",
    "box",
    "mega",
    "pcloud",
    "nextcloud",
    "owncloud",
)

_CLOUD_HOME_NAMES = (
    "OneDrive",
    "Google Drive",
    "내 드라이브",
    "My Drive",
    "Dropbox",
    "iCloudDrive",
    "iCloud Drive",
    "Naver MYBOX",
    "MYBOX",
    "Box",
    "Nextcloud",
    "ownCloud",
    "MEGA",
    "pCloudDrive",
)


@dataclass(frozen=True)
class ComputerLocation:
    """Represents a drive, cloud storage folder, or user shortcut shown under '내 컴퓨터'."""

    label: str
    path: str
    kind: str  # "drive" | "cloud" | "network" | "shortcut"
    detail: str = ""


def _windows_drive_info(root_path: str) -> tuple[str, str]:
    """Return (kind, volume_label) for a Windows drive root such as 'C:\\'."""
    if not sys.platform.startswith("win"):
        return "drive", ""
    try:
        import ctypes

        drive = root_path.replace("/", "\\")
        if not drive.endswith("\\"):
            drive += "\\"
        kernel32 = ctypes.windll.kernel32
        dtype = kernel32.GetDriveTypeW(drive)
        kind = "network" if dtype == 4 else "drive"  # DRIVE_REMOTE == 4
        vol_buf = ctypes.create_unicode_buffer(261)
        ok = kernel32.GetVolumeInformationW(
            drive, vol_buf, 260, None, None, None, None, 0
        )
        vol_name = vol_buf.value.strip() if ok else ""
        if vol_name and any(kw in vol_name.lower() for kw in _CLOUD_KEYWORDS):
            kind = "cloud"
        return kind, vol_name
    except Exception:
        return "drive", ""


def enumerate_computer_locations(
    home_dir: Optional[Path] = None,
    env: Optional[dict[str, str]] = None,
) -> list[ComputerLocation]:
    """Discover local drives, cloud sync roots, and quick user folders for '내 컴퓨터'."""
    locations: list[ComputerLocation] = []
    seen_paths: set[str] = set()
    home = home_dir or Path.home()
    env_map = env if env is not None else os.environ

    def _add(label: str, path_obj: Path, kind: str, detail: str = "") -> None:
        raw = str(path_obj)
        try:
            key = os.path.normcase(str(path_obj.resolve()))
        except OSError:
            key = os.path.normcase(raw)
        if key in seen_paths:
            return
        seen_paths.add(key)
        locations.append(ComputerLocation(label=label, path=raw, kind=kind, detail=detail or raw))

    # 1. System / virtual drives
    try:
        drives = QDir.drives()
    except Exception:
        drives = []

    for qf in drives:
        raw = qf.absoluteFilePath()
        if not raw:
            continue
        if sys.platform.startswith("win"):
            win_root = raw.replace("/", "\\")
            if not win_root.endswith("\\"):
                win_root += "\\"
            kind, vol_name = _windows_drive_info(win_root)
            disp_root = win_root.rstrip("\\")
            label = f"{disp_root} ({vol_name})" if vol_name else f"로컬 디스크 ({disp_root})"
            _add(label, Path(win_root), kind, win_root)
        else:
            label = "루트 (/)" if raw == "/" else f"드라이브 ({raw})"
            _add(label, Path(raw), "drive", raw)

    # Extra Unix mount points under /mnt or /media
    if not sys.platform.startswith("win"):
        for mount_base in (Path("/mnt"), Path("/media")):
            if not mount_base.is_dir():
                continue
            try:
                for child in sorted(mount_base.iterdir(), key=lambda p: p.name.lower()):
                    if child.name.startswith(".") or not child.is_dir():
                        continue
                    try:
                        if any(child.iterdir()):
                            _add(f"{child.name} ({child})", child, "drive", str(child))
                    except OSError:
                        continue
            except OSError:
                continue

    # 2. Cloud drives / sync folders via environment variables & well-known paths
    for var_name in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        val = (env_map.get(var_name) or "").strip()
        if val:
            p = Path(val)
            if p.is_dir():
                _add(f"{p.name} (클라우드)", p, "cloud", str(p))

    if home.is_dir():
        for cname in _CLOUD_HOME_NAMES:
            candidate = home / cname
            if candidate.is_dir():
                _add(f"{candidate.name} (클라우드)", candidate, "cloud", str(candidate))
        try:
            for child in sorted(home.iterdir(), key=lambda p: p.name.lower()):
                if child.name.startswith(".") or not child.is_dir():
                    continue
                low = child.name.lower()
                if any(kw in low for kw in _CLOUD_KEYWORDS):
                    _add(f"{child.name} (클라우드)", child, "cloud", str(child))
        except OSError:
            pass

        cloud_storage = home / "Library" / "CloudStorage"
        if cloud_storage.is_dir():
            try:
                for child in sorted(cloud_storage.iterdir(), key=lambda p: p.name.lower()):
                    if child.is_dir() and not child.name.startswith("."):
                        _add(f"{child.name} (클라우드)", child, "cloud", str(child))
            except OSError:
                pass

    # 3. Quick user shortcuts
    for folder_path, label in (
        (home, "사용자 홈"),
        (home / "Desktop", "바탕 화면"),
        (home / "Documents", "문서"),
    ):
        if folder_path.is_dir():
            _add(label, folder_path, "shortcut", str(folder_path))

    return locations


def reveal_in_file_manager(path: str | Path) -> None:
    """Open the OS file manager highlighting or showing the target file/folder."""
    p = Path(path)
    target = p if p.exists() else p.parent
    try:
        if sys.platform.startswith("win"):
            if p.exists() and p.is_file():
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            if p.exists() and p.is_file():
                subprocess.Popen(["open", "-R", str(p)])
            else:
                subprocess.Popen(["open", str(target)])
        else:
            folder = p.parent if p.is_file() else target
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass


class _ExplorerItemDelegate(QStyledItemDelegate):
    """Paints folder/file color accent bar, subtle row tint, icon, title, and muted remark."""

    def __init__(self, palette_getter: Callable[[], ThemePalette], parent=None) -> None:
        super().__init__(parent)
        self._get_palette = palette_getter

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        sz = super().sizeHint(option, index)
        return QSize(sz.width(), max(26, sz.height()))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        palette = self._get_palette()
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()

        display_text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        color_hex = str(index.data(TocPanel.ROLE_COLOR) or "").strip()
        remark = str(index.data(TocPanel.ROLE_REMARK) or "").strip()
        is_selected = bool(opt.state & QStyle.StateFlag.State_Selected)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        accent_qcolor = QColor(color_hex) if color_hex else QColor()
        has_color = accent_qcolor.isValid()

        if has_color and not is_selected:
            tint = QColor(accent_qcolor)
            tint.setAlpha(46 if palette.name == "dark" else 30)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(QRectF(opt.rect.adjusted(2, 1, -2, -1)), 6.0, 6.0)

        # Draw QSS background/hover/selection chrome without default icon/text
        opt_bg = QStyleOptionViewItem(opt)
        opt_bg.text = ""
        opt_bg.icon = QIcon()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt_bg, painter, widget)

        if has_color:
            bar_h = max(10, opt.rect.height() - 10)
            bar_rect = QRectF(opt.rect.left() + 3, opt.rect.top() + 5, 3.5, bar_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent_qcolor)
            painter.drawRoundedRect(bar_rect, 1.75, 1.75)

        x = opt.rect.left() + 10
        if not opt.icon.isNull():
            ico_sz = 16
            ico_y = opt.rect.top() + (opt.rect.height() - ico_sz) // 2
            ico_rect = QRect(x, ico_y, ico_sz, ico_sz)
            opt.icon.paint(painter, ico_rect, Qt.AlignmentFlag.AlignCenter, QIcon.Mode.Normal, QIcon.State.Off)
            x += ico_sz + 7

        right_edge = opt.rect.right() - 8
        avail = max(12, right_edge - x)

        text_font = QFont(opt.font)
        if is_selected:
            text_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(text_font)
        fm = painter.fontMetrics()
        name_w = fm.horizontalAdvance(display_text)

        draw_remark = ""
        if remark:
            if avail - name_w >= 28:
                draw_name = display_text
                used_w = name_w
                draw_remark = remark
            elif avail >= 120:
                max_name_w = max(68, int(avail * 0.56))
                draw_name = fm.elidedText(display_text, Qt.TextElideMode.ElideRight, max_name_w)
                used_w = fm.horizontalAdvance(draw_name)
                if avail - used_w >= 24:
                    draw_remark = remark
            else:
                draw_name = fm.elidedText(display_text, Qt.TextElideMode.ElideRight, avail)
                used_w = avail
        else:
            draw_name = fm.elidedText(display_text, Qt.TextElideMode.ElideRight, avail)
            used_w = avail

        text_color = QColor(palette.accent) if is_selected else QColor(palette.text)
        painter.setPen(text_color)
        name_rect = QRect(x, opt.rect.top(), avail, opt.rect.height())
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, draw_name)

        if draw_remark:
            rem_left = x + used_w + 6
            rem_avail = right_edge - rem_left
            if rem_avail >= 18:
                rem_font = QFont(opt.font)
                if rem_font.pointSizeF() > 0:
                    rem_font.setPointSizeF(max(8.5, rem_font.pointSizeF() - 1.0))
                elif rem_font.pixelSize() > 0:
                    rem_font.setPixelSize(max(10, rem_font.pixelSize() - 1))
                painter.setFont(rem_font)
                painter.setPen(QColor(palette.muted))
                rem_text = painter.fontMetrics().elidedText(
                    f"· {draw_remark}", Qt.TextElideMode.ElideRight, rem_avail
                )
                rem_rect = QRect(rem_left, opt.rect.top(), rem_avail, opt.rect.height())
                painter.drawText(rem_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, rem_text)

        painter.restore()


class _ExplorerListWidget(QListWidget):
    """QListWidget that opens folders/files on Enter without single-click activation."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.enter_pressed_cb: Optional[Callable[[QListWidgetItem], None]] = None

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cur = self.currentItem()
            if cur is not None and self.enter_pressed_cb is not None:
                self.enter_pressed_cb(cur)
                event.accept()
                return
        super().keyPressEvent(event)


class TocPanel(QWidget):
    """Collapsible sidebar housing document TOC, Favorites, and local/cloud Folder Explorer."""

    heading_clicked = Signal(int)
    close_requested = Signal()
    file_selected = Signal(str)
    file_preview_requested = Signal(str)
    folder_open_requested = Signal()
    sidebar_tab_changed = Signal(str)
    explorer_meta_changed = Signal()
    favorites_changed = Signal()
    compare_with_current_requested = Signal(str)
    compare_file_requested = Signal(str)
    tag_report_requested = Signal()
    folder_tag_report_requested = Signal(str)
    tag_refresh_requested = Signal()
    open_tab_focus_requested = Signal(str)
    files_compare_requested = Signal(str, str)

    ROLE_KIND = Qt.ItemDataRole.UserRole + 1
    ROLE_PATH = Qt.ItemDataRole.UserRole + 2
    ROLE_COLOR = Qt.ItemDataRole.UserRole + 3
    ROLE_REMARK = Qt.ItemDataRole.UserRole + 4
    ROLE_ICON_KIND = Qt.ItemDataRole.UserRole + 5

    def __init__(self, parent=None, settings=None) -> None:
        super().__init__(parent)
        self.setObjectName("TocPanel")
        self.setMinimumWidth(200)
        self.setMaximumWidth(480)

        self._palette: ThemePalette = LIGHT_PALETTE
        self._settings = settings
        self._entries: list[TocEntry] = []
        self._has_populated = False
        self._current_folder: Optional[Path] = None
        self._is_computer_view: bool = False
        self._active_file: Optional[Path] = None
        self._active_tab: str = "toc"
        self._fav_expanded: bool = True
        self._tag_summaries: list[DocumentTagSummary] = []
        self._selected_tag_filter: str = ""
        self._tag_search_query: str = ""
        self._tag_match_all: bool = True
        self._tag_exact_from_click: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header with segmented tab switch [목차 | 폴더 | 태그] + Close button
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(8, 8, 6, 6)
        header_layout.setSpacing(4)

        tab_bar = QFrame()
        tab_bar.setObjectName("SidebarTabBar")
        tb_layout = QHBoxLayout(tab_bar)
        tb_layout.setContentsMargins(2, 2, 2, 2)
        tb_layout.setSpacing(2)

        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)

        self.btn_tab_toc = QPushButton("목차")
        self.btn_tab_toc.setObjectName("SidebarTabBtn")
        self.btn_tab_toc.setCheckable(True)
        self.btn_tab_toc.setChecked(True)
        self.btn_tab_toc.setToolTip("문서 제목 목차 보기")
        self.btn_tab_toc.clicked.connect(lambda: self.set_active_tab("toc", emit_signal=True))

        self.btn_tab_folder = QPushButton("폴더")
        self.btn_tab_folder.setObjectName("SidebarTabBtn")
        self.btn_tab_folder.setCheckable(True)
        self.btn_tab_folder.setToolTip("같은 폴더·즐겨찾기·드라이브 탐색")
        self.btn_tab_folder.clicked.connect(lambda: self.set_active_tab("folder", emit_signal=True))

        self.btn_tab_tags = QPushButton("태그")
        self.btn_tab_tags.setObjectName("SidebarTabBtn")
        self.btn_tab_tags.setCheckable(True)
        self.btn_tab_tags.setToolTip("문서 태그 모아보기 및 태그·해시 출력")
        self.btn_tab_tags.clicked.connect(lambda: self.set_active_tab("tags", emit_signal=True))

        self.tab_group.addButton(self.btn_tab_toc)
        self.tab_group.addButton(self.btn_tab_folder)
        self.tab_group.addButton(self.btn_tab_tags)
        tb_layout.addWidget(self.btn_tab_toc)
        tb_layout.addWidget(self.btn_tab_folder)
        tb_layout.addWidget(self.btn_tab_tags)

        self.close_btn = QToolButton()
        self.close_btn.setObjectName("FolderIconBtn")
        self.close_btn.setToolTip("사이드바 닫기 (Ctrl+Shift+O)")
        self.close_btn.setIconSize(QSize(14, 14))
        self.close_btn.clicked.connect(self.close_requested)

        header_layout.addWidget(tab_bar)
        header_layout.addStretch(1)
        header_layout.addWidget(self.close_btn)
        root.addWidget(header)

        # Stacked body: Page 0 = TOC, Page 1 = Folder Explorer
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # --- Page 0: TOC ---
        toc_page = QWidget()
        toc_layout = QVBoxLayout(toc_page)
        toc_layout.setContentsMargins(0, 0, 0, 0)
        toc_layout.setSpacing(0)

        self.empty_label = QLabel("제목(#)을 추가하면\n목차가 여기에 표시됩니다.")
        self.empty_label.setObjectName("TocEmptyLabel")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        toc_layout.addWidget(self.empty_label)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("TocList")
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        toc_layout.addWidget(self.list_widget, 1)
        self.stack.addWidget(toc_page)

        # --- Page 1: Folder Explorer ---
        folder_page = QWidget()
        folder_layout = QVBoxLayout(folder_page)
        folder_layout.setContentsMargins(0, 0, 0, 0)
        folder_layout.setSpacing(2)

        f_toolbar = QWidget()
        ft_layout = QHBoxLayout(f_toolbar)
        ft_layout.setContentsMargins(10, 2, 8, 4)
        ft_layout.setSpacing(2)

        self.folder_path_label = QLabel("폴더를 선택하세요")
        self.folder_path_label.setObjectName("FolderPathLabel")

        self.btn_folder_fav = QToolButton()
        self.btn_folder_fav.setObjectName("FolderIconBtn")
        self.btn_folder_fav.setToolTip("현재 폴더 즐겨찾기 추가/해제")
        self.btn_folder_fav.setIconSize(QSize(14, 14))
        self.btn_folder_fav.clicked.connect(self._toggle_current_folder_favorite)

        self.btn_folder_computer = QToolButton()
        self.btn_folder_computer.setObjectName("FolderIconBtn")
        self.btn_folder_computer.setToolTip("내 컴퓨터 (드라이브 · 클라우드)")
        self.btn_folder_computer.setIconSize(QSize(15, 15))
        self.btn_folder_computer.clicked.connect(self.show_computer_view)

        self.btn_folder_up = QToolButton()
        self.btn_folder_up.setObjectName("FolderIconBtn")
        self.btn_folder_up.setToolTip("상위 폴더로 이동 (드라이브 루트에서는 내 컴퓨터)")
        self.btn_folder_up.setIconSize(QSize(15, 15))
        self.btn_folder_up.clicked.connect(self._go_parent_folder)

        self.btn_folder_open = QToolButton()
        self.btn_folder_open.setObjectName("FolderIconBtn")
        self.btn_folder_open.setToolTip("폴더 선택...")
        self.btn_folder_open.setIconSize(QSize(15, 15))
        self.btn_folder_open.clicked.connect(self.folder_open_requested)

        self.btn_folder_refresh = QToolButton()
        self.btn_folder_refresh.setObjectName("FolderIconBtn")
        self.btn_folder_refresh.setToolTip("목록 새로고침")
        self.btn_folder_refresh.setIconSize(QSize(15, 15))
        self.btn_folder_refresh.clicked.connect(self.refresh_folder)

        ft_layout.addWidget(self.folder_path_label, 1)
        ft_layout.addWidget(self.btn_folder_fav)
        ft_layout.addWidget(self.btn_folder_computer)
        ft_layout.addWidget(self.btn_folder_up)
        ft_layout.addWidget(self.btn_folder_open)
        ft_layout.addWidget(self.btn_folder_refresh)
        folder_layout.addWidget(f_toolbar)

        # Collapsible Favorites Section
        self.favorites_section = QWidget()
        fav_layout = QVBoxLayout(self.favorites_section)
        fav_layout.setContentsMargins(0, 0, 0, 0)
        fav_layout.setSpacing(2)

        self.btn_fav_toggle = QPushButton("▾ ★ 즐겨찾기 (0)")
        self.btn_fav_toggle.setObjectName("FavSectionHeader")
        self.btn_fav_toggle.clicked.connect(self._toggle_favorites_section)
        fav_layout.addWidget(self.btn_fav_toggle)

        self.favorites_list = _ExplorerListWidget()
        self.favorites_list.setObjectName("FavoritesList")
        self.favorites_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.favorites_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.favorites_list.setItemDelegate(_ExplorerItemDelegate(lambda: self._palette, self.favorites_list))
        self.favorites_list.itemClicked.connect(self._on_explorer_item_clicked)
        self.favorites_list.itemDoubleClicked.connect(self._on_folder_item_activated)
        self.favorites_list.itemSelectionChanged.connect(self._on_favorites_selection_changed)
        self.favorites_list.enter_pressed_cb = self._on_folder_item_activated
        self.favorites_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.favorites_list.customContextMenuRequested.connect(self._show_favorites_context_menu)
        fav_layout.addWidget(self.favorites_list)

        fav_div = QFrame()
        fav_div.setObjectName("FavoritesDivider")
        fav_layout.addWidget(fav_div)
        self.favorites_section.hide()
        folder_layout.addWidget(self.favorites_section)

        folder_hdr_row = QWidget()
        folder_hdr_layout = QHBoxLayout(folder_hdr_row)
        folder_hdr_layout.setContentsMargins(0, 2, 8, 0)
        folder_hdr_layout.setSpacing(4)

        self.folder_files_header = QLabel("클릭: 미리보기 · 더블클릭: 열기")
        self.folder_files_header.setObjectName("TagSectionLabel")

        self.btn_folder_open_selected = QToolButton()
        self.btn_folder_open_selected.setObjectName("TagMiniBtn")
        self.btn_folder_open_selected.setText("열기")
        self.btn_folder_open_selected.setToolTip(
            "선택한 문서를 탭에 고정하여 열기 (Ctrl/Shift+클릭으로 여러 파일 선택 후 열기)"
        )
        self.btn_folder_open_selected.setEnabled(False)
        self.btn_folder_open_selected.clicked.connect(self.open_selected_folder_items)

        folder_hdr_layout.addWidget(self.folder_files_header, 1)
        folder_hdr_layout.addWidget(self.btn_folder_open_selected)
        folder_layout.addWidget(folder_hdr_row)

        self.folder_empty_label = QLabel("폴더가 선택되지 않았거나\n지원 문서가 없습니다.")
        self.folder_empty_label.setObjectName("TocEmptyLabel")
        self.folder_empty_label.setWordWrap(True)
        self.folder_empty_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        folder_layout.addWidget(self.folder_empty_label)

        self.folder_list = _ExplorerListWidget()
        self.folder_list.setObjectName("FolderList")
        self.folder_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.folder_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.folder_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.folder_list.setItemDelegate(_ExplorerItemDelegate(lambda: self._palette, self.folder_list))
        self.folder_list.itemClicked.connect(self._on_explorer_item_clicked)
        self.folder_list.itemDoubleClicked.connect(self._on_folder_item_activated)
        self.folder_list.itemSelectionChanged.connect(self._on_folder_selection_changed)
        self.folder_list.enter_pressed_cb = self._on_folder_enter_pressed
        self.folder_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_list.customContextMenuRequested.connect(self._show_folder_context_menu)
        folder_layout.addWidget(self.folder_list, 1)

        self.stack.addWidget(folder_page)

        # --- Page 2: Tag Explorer ---
        tags_page = QWidget()
        tags_layout = QVBoxLayout(tags_page)
        tags_layout.setContentsMargins(0, 0, 0, 0)
        tags_layout.setSpacing(2)

        t_toolbar = QWidget()
        tt_layout = QHBoxLayout(t_toolbar)
        tt_layout.setContentsMargins(10, 2, 8, 4)
        tt_layout.setSpacing(4)

        self.tag_scope_label = QLabel("문서 태그")
        self.tag_scope_label.setObjectName("FolderPathLabel")
        self.tag_scope_label.setMinimumWidth(0)
        self.tag_scope_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )

        self.btn_tag_report = QToolButton()
        self.btn_tag_report.setObjectName("TagBarActionBtn")
        self.btn_tag_report.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self.btn_tag_report.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_tag_report.setText("요약 출력")
        self.btn_tag_report.setToolTip("본문 제외 문서별 태그 · #제목 · 파일 해시 목록 출력 (Ctrl+Shift+G)")
        self.btn_tag_report.setIconSize(QSize(13, 13))
        self.btn_tag_report.clicked.connect(self.tag_report_requested)

        self.btn_tag_refresh = QToolButton()
        self.btn_tag_refresh.setObjectName("FolderIconBtn")
        self.btn_tag_refresh.setToolTip("태그 목록 새로고침")
        self.btn_tag_refresh.setIconSize(QSize(14, 14))
        self.btn_tag_refresh.clicked.connect(self._on_tag_refresh_clicked)

        tt_layout.addWidget(self.tag_scope_label, 1)
        tt_layout.addWidget(self.btn_tag_report)
        tt_layout.addWidget(self.btn_tag_refresh)
        tags_layout.addWidget(t_toolbar)

        self.tag_search_edit = QLineEdit()
        self.tag_search_edit.setObjectName("TagSearchEdit")
        self.tag_search_edit.setClearButtonEnabled(True)
        self.tag_search_edit.setPlaceholderText("태그 검색 (예: 기획, 우선순위)...")
        self.tag_search_edit.setToolTip(
            "태그 이름 일부 또는 여러 태그를 공백·쉼표로 구분해 검색 (Enter: 문서 열기)"
        )
        self.tag_search_edit.textChanged.connect(self._on_tag_search_changed)
        self.tag_search_edit.returnPressed.connect(self._on_tag_search_return)
        tags_layout.addWidget(self.tag_search_edit)

        lbl_tags_hdr = QLabel("태그 목록")
        lbl_tags_hdr.setObjectName("TagSectionLabel")
        tags_layout.addWidget(lbl_tags_hdr)

        self.tag_list = QListWidget()
        self.tag_list.setObjectName("TagFilterList")
        self.tag_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tag_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tag_list.setMaximumHeight(170)
        self.tag_list.itemClicked.connect(self._on_tag_filter_clicked)
        tags_layout.addWidget(self.tag_list)

        docs_hdr_row = QWidget()
        docs_hdr_layout = QHBoxLayout(docs_hdr_row)
        docs_hdr_layout.setContentsMargins(0, 2, 8, 0)
        docs_hdr_layout.setSpacing(4)

        self.tag_docs_header = QLabel("해당 문서")
        self.tag_docs_header.setObjectName("TagSectionLabel")

        self.btn_tag_open_selected = QToolButton()
        self.btn_tag_open_selected.setObjectName("TagMiniBtn")
        self.btn_tag_open_selected.setText("열기")
        self.btn_tag_open_selected.setToolTip(
            "선택한 문서를 탭에 고정하여 열기 (Ctrl/Shift+클릭으로 여러 파일 선택 후 열기)"
        )
        self.btn_tag_open_selected.setEnabled(False)
        self.btn_tag_open_selected.clicked.connect(self.open_selected_tag_docs)

        docs_hdr_layout.addWidget(self.tag_docs_header, 1)
        docs_hdr_layout.addWidget(self.btn_tag_open_selected)
        tags_layout.addWidget(docs_hdr_row)

        self.tag_empty_label = QLabel(
            "태그가 달린 마크다운 문서가 없습니다.\n상단 '+ 태그' 또는 본문에 #태그를 입력해 보세요."
        )
        self.tag_empty_label.setObjectName("TocEmptyLabel")
        self.tag_empty_label.setWordWrap(True)
        self.tag_empty_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        tags_layout.addWidget(self.tag_empty_label)

        self.tag_doc_list = _ExplorerListWidget()
        self.tag_doc_list.setObjectName("TagDocList")
        self.tag_doc_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tag_doc_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tag_doc_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tag_doc_list.enter_pressed_cb = lambda _it: self.open_selected_tag_docs()
        self.tag_doc_list.itemSelectionChanged.connect(self._update_tag_open_btn_state)
        self.tag_doc_list.itemClicked.connect(self._on_tag_doc_clicked)
        self.tag_doc_list.itemDoubleClicked.connect(self._open_tag_doc_item)
        self.tag_doc_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tag_doc_list.customContextMenuRequested.connect(self._show_tag_doc_context_menu)
        tags_layout.addWidget(self.tag_doc_list, 1)

        self.stack.addWidget(tags_page)

        self.apply_palette(self._palette)
        self.update_entries([])
        self.refresh_folder()

    def set_settings(self, settings) -> None:
        self._settings = settings
        self.refresh_folder()

    def apply_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.close_btn.setIcon(make_icon("close", palette.muted, size=14))
        self.btn_folder_computer.setIcon(make_icon("computer", palette.text, size=15))
        self.btn_folder_up.setIcon(make_icon("folder_up", palette.text, size=15))
        self.btn_folder_open.setIcon(make_icon("folder_open", palette.text, size=15))
        self.btn_folder_refresh.setIcon(make_icon("refresh", palette.text, size=15))
        if hasattr(self, "btn_tag_report"):
            self.btn_tag_report.setIcon(make_icon("hash", palette.accent, size=13))
        if hasattr(self, "btn_tag_refresh"):
            self.btn_tag_refresh.setIcon(make_icon("refresh", palette.text, size=14))
        self.refresh_folder()

    # ------------------------------------------------------------------
    # Tab Switching
    # ------------------------------------------------------------------

    def active_tab(self) -> str:
        return self._active_tab

    def set_active_tab(self, tab_name: str, emit_signal: bool = False) -> None:
        if tab_name in ("folder", "tags"):
            norm = tab_name
        else:
            norm = "toc"
        changed = norm != self._active_tab
        self._active_tab = norm
        if norm == "folder":
            self.btn_tab_folder.setChecked(True)
            self.stack.setCurrentIndex(1)
            self.refresh_folder()
        elif norm == "tags":
            self.btn_tab_tags.setChecked(True)
            self.stack.setCurrentIndex(2)
        else:
            self.btn_tab_toc.setChecked(True)
            self.stack.setCurrentIndex(0)
        if emit_signal and changed:
            self.sidebar_tab_changed.emit(norm)

    # ------------------------------------------------------------------
    # TOC API (compatible with existing tests)
    # ------------------------------------------------------------------

    def update_entries(self, entries: list[TocEntry]) -> None:
        if self._has_populated and entries == self._entries:
            return
        self._has_populated = True
        self._entries = list(entries)
        self.list_widget.blockSignals(True)
        self.list_widget.clear()

        if not entries:
            self.empty_label.show()
            self.list_widget.hide()
            self.list_widget.blockSignals(False)
            return

        self.empty_label.hide()
        self.list_widget.show()

        for entry in entries:
            indent = "  " * max(0, entry.level - 1)
            prefix = "• " if entry.level >= 3 else ""
            item = QListWidgetItem(f"{indent}{prefix}{entry.title}")
            item.setData(Qt.ItemDataRole.UserRole, entry.block_number)
            item.setToolTip(entry.title)
            if entry.level == 1:
                f = item.font()
                f.setWeight(QFont.Weight.DemiBold)
                item.setFont(f)
            self.list_widget.addItem(item)

        self.list_widget.blockSignals(False)

    def highlight_for_block(self, current_block: int) -> None:
        if not self._entries:
            return
        active_row = -1
        for idx, entry in enumerate(self._entries):
            if entry.block_number <= current_block:
                active_row = idx
            else:
                break
        if active_row >= 0 and self.list_widget.currentRow() != active_row:
            self.list_widget.blockSignals(True)
            self.list_widget.setCurrentRow(active_row)
            self.list_widget.blockSignals(False)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        block_num = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(block_num, int):
            self.heading_clicked.emit(block_num)

    # ------------------------------------------------------------------
    # Tag Explorer API
    # ------------------------------------------------------------------

    def _on_tag_refresh_clicked(self) -> None:
        self.tag_refresh_requested.emit()

    def _on_tag_search_changed(self, text: str) -> None:
        self._tag_search_query = (text or "").strip()
        self._tag_exact_from_click = False
        if not self._tag_search_query:
            self._selected_tag_filter = ""
        self._rebuild_tag_list()
        self._rebuild_tag_doc_list()

    def _on_tag_search_return(self) -> None:
        if self.tag_doc_list.count() > 0 and self.tag_doc_list.isVisible():
            first = self.tag_doc_list.item(0)
            if first is not None:
                self._open_tag_doc_item(first)

    def _rebuild_tag_list(self) -> None:
        counts = aggregate_tag_counts(self._tag_summaries)
        valid_keys = {t.lower() for t, _ in counts}
        if self._selected_tag_filter and self._selected_tag_filter.lower() not in valid_keys:
            self._selected_tag_filter = ""

        tokens = [] if self._tag_exact_from_click else parse_tag_query(self._tag_search_query)
        needles = [t.lower() for t in tokens]

        self.tag_list.blockSignals(True)
        self.tag_list.clear()

        if not needles:
            all_item = QListWidgetItem(f"전체 문서 ({len(self._tag_summaries)})")
            all_item.setData(Qt.ItemDataRole.UserRole, "")
            self.tag_list.addItem(all_item)

        selected_row = 0 if not needles else -1
        for tag, cnt in counts:
            if needles and not any(n in tag.lower() for n in needles):
                continue
            it = QListWidgetItem(f"#{tag} ({cnt})")
            it.setData(Qt.ItemDataRole.UserRole, tag)
            it.setToolTip(f"#{tag} 태그가 포함된 문서 {cnt}개")
            self.tag_list.addItem(it)
            if self._selected_tag_filter and tag.lower() == self._selected_tag_filter.lower():
                selected_row = self.tag_list.count() - 1

        if selected_row >= 0:
            self.tag_list.setCurrentRow(selected_row)
        self.tag_list.blockSignals(False)

    def update_tag_summaries(
        self,
        summaries: list[DocumentTagSummary],
        scope_label: str = "",
    ) -> None:
        self._tag_summaries = list(summaries)
        if scope_label:
            self.tag_scope_label.setText(scope_label)
            self.tag_scope_label.setToolTip(scope_label)
        self._rebuild_tag_list()
        self._rebuild_tag_doc_list()

    def select_tag_filter(self, tag: str) -> None:
        clean = (tag or "").strip().lstrip("#")
        self._selected_tag_filter = clean
        self._tag_search_query = clean
        self._tag_exact_from_click = bool(clean)
        self.set_active_tab("tags", emit_signal=True)

        self.tag_search_edit.blockSignals(True)
        self.tag_search_edit.setText(f"#{clean}" if clean else "")
        self.tag_search_edit.blockSignals(False)

        self._rebuild_tag_list()
        self._rebuild_tag_doc_list()

    def _rebuild_tag_doc_list(self) -> None:
        self.tag_doc_list.clear()
        query = self._tag_search_query if self._tag_search_query else self._selected_tag_filter
        docs = filter_summaries_by_query(
            self._tag_summaries,
            query,
            match_all=self._tag_match_all,
            exact=self._tag_exact_from_click,
        )
        tokens = parse_tag_query(query)
        if tokens:
            lbl = " ".join(f"#{t}" for t in tokens)
            self.tag_docs_header.setText(f"{lbl} ({len(docs)})")
        else:
            self.tag_docs_header.setText(f"문서 ({len(docs)})")

        if not docs:
            if tokens:
                self.tag_empty_label.setText(
                    f"'{query}' 태그와 일치하는 문서가 없습니다.\n"
                    "검색어를 지우거나 다른 태그를 입력해 보세요."
                )
            else:
                self.tag_empty_label.setText(
                    "태그가 달린 마크다운 문서가 없습니다.\n"
                    "상단 '+ 태그' 또는 본문에 #태그를 입력해 보세요."
                )
            self.tag_empty_label.show()
            self.tag_doc_list.hide()
            self._update_tag_open_btn_state()
            return

        self.tag_empty_label.hide()
        self.tag_doc_list.show()

        for s in docs:
            tags_preview = " ".join(f"#{t}" for t in s.all_tags[:4])
            if len(s.all_tags) > 4:
                tags_preview += f" +{len(s.all_tags) - 4}"
            label = f"{s.display_name}   [{tags_preview}]" if tags_preview else f"{s.display_name}   [태그 없음]"
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, str(s.file_path) if s.file_path else "")
            it.setData(self.ROLE_KIND, s.display_name)
            it.setToolTip(
                f"{s.display_name}\n"
                f"태그: {', '.join(f'#{t}' for t in s.all_tags) or '-'}\n"
                f"# 제목: {len(s.headings)}개\n"
                f"SHA-256: {s.sha256_short}\n"
                "클릭하여 열기 · Ctrl/Shift+클릭으로 여러 파일 선택"
            )
            self.tag_doc_list.addItem(it)

        self._update_tag_open_btn_state()

    def _update_tag_open_btn_state(self) -> None:
        if not hasattr(self, "btn_tag_open_selected"):
            return
        sel = self.tag_doc_list.selectedItems()
        n = len(sel)
        self.btn_tag_open_selected.setEnabled(n > 0)
        self.btn_tag_open_selected.setText(f"열기 ({n})" if n > 1 else "열기")

    def _on_tag_filter_clicked(self, item: QListWidgetItem) -> None:
        tag = str(item.data(Qt.ItemDataRole.UserRole) or "")
        self._selected_tag_filter = tag
        self._tag_search_query = tag
        self._tag_exact_from_click = bool(tag)
        self.tag_search_edit.blockSignals(True)
        self.tag_search_edit.setText(f"#{tag}" if tag else "")
        self.tag_search_edit.blockSignals(False)
        self._rebuild_tag_list()
        self._rebuild_tag_doc_list()

    def _open_tag_doc_item(self, item: QListWidgetItem) -> None:
        path_str = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if path_str:
            self.file_selected.emit(path_str)
        else:
            name = str(item.data(self.ROLE_KIND) or "")
            if name:
                self.open_tab_focus_requested.emit(name)

    def _preview_tag_doc_item(self, item: QListWidgetItem) -> None:
        path_str = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if path_str:
            self.file_preview_requested.emit(path_str)
        else:
            name = str(item.data(self.ROLE_KIND) or "")
            if name:
                self.open_tab_focus_requested.emit(name)

    def _on_tag_doc_clicked(self, item: QListWidgetItem) -> None:
        mods = QApplication.keyboardModifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        self._preview_tag_doc_item(item)

    def open_selected_tag_docs(self) -> int:
        selected = self.tag_doc_list.selectedItems()
        if not selected and self.tag_doc_list.count() == 1:
            selected = [self.tag_doc_list.item(0)]
        opened = 0
        for it in selected:
            if it is not None:
                self._open_tag_doc_item(it)
                opened += 1
        return opened

    def _show_tag_doc_context_menu(self, pos: QPoint) -> None:
        item = self.tag_doc_list.itemAt(pos)
        if item is not None and not item.isSelected():
            self.tag_doc_list.setCurrentItem(item)
        selected = self.tag_doc_list.selectedItems()
        if not selected:
            return

        menu = QMenu(self)
        n = len(selected)
        if n == 1:
            single_path = str(selected[0].data(Qt.ItemDataRole.UserRole) or "")
            if single_path:
                menu.addAction(
                    "미리보기로 보기",
                    lambda p=single_path: self.file_preview_requested.emit(p),
                )
        open_label = (
            f"선택한 {n}개 문서 모두 탭에 고정하여 열기" if n > 1 else "탭에 고정하여 열기"
        )
        menu.addAction(open_label, self.open_selected_tag_docs)

        disk_paths = [
            str(it.data(Qt.ItemDataRole.UserRole) or "")
            for it in selected
            if it.data(Qt.ItemDataRole.UserRole)
        ]
        if len(disk_paths) == 2:
            menu.addAction(
                make_icon("compare", self._palette.text, size=14),
                "선택한 2개 문서 비교",
                lambda p1=disk_paths[0], p2=disk_paths[1]: self.files_compare_requested.emit(p1, p2),
            )
        elif len(disk_paths) == 1:
            p0 = disk_paths[0]
            menu.addAction(
                make_icon("compare", self._palette.text, size=14),
                "현재 문서와 비교",
                lambda p=p0: self.compare_with_current_requested.emit(p),
            )
            menu.addAction(
                make_icon("compare", self._palette.text, size=14),
                "다른 파일과 비교...",
                lambda p=p0: self.compare_file_requested.emit(p),
            )
            menu.addSeparator()
            menu.addAction("경로 복사", lambda p=p0: self._copy_path(p))
            menu.addAction("탐색기에서 폴더 열기", lambda p=p0: reveal_in_file_manager(p))

        menu.exec(self.tag_doc_list.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------
    # Explorer Metadata & Favorites Helpers
    # ------------------------------------------------------------------

    def _get_meta(self, path: str | Path) -> dict[str, str]:
        if self._settings is None:
            return {}
        return self._settings.get_explorer_meta(path)

    def _is_fav(self, path: str | Path) -> bool:
        if self._settings is None:
            return False
        return self._settings.is_favorite(path)

    def set_item_color(self, path_str: str, color: Optional[str]) -> None:
        if self._settings is None or not path_str:
            return
        self._settings.set_explorer_color(path_str, color)
        self.refresh_folder()
        self.explorer_meta_changed.emit()

    def set_item_remark(self, path_str: str, remark: str) -> None:
        if self._settings is None or not path_str:
            return
        self._settings.set_explorer_remark(path_str, remark)
        self.refresh_folder()
        self.explorer_meta_changed.emit()

    def toggle_item_favorite(self, path_str: str) -> bool:
        if self._settings is None or not path_str:
            return False
        added = self._settings.toggle_favorite(path_str)
        self.refresh_folder()
        self.favorites_changed.emit()
        return added

    def _toggle_current_folder_favorite(self) -> None:
        if self._current_folder is None or self._is_computer_view:
            return
        self.toggle_item_favorite(str(self._current_folder))

    def _toggle_favorites_section(self) -> None:
        self._fav_expanded = not self._fav_expanded
        self._refresh_favorites()

    def _update_folder_fav_btn(self) -> None:
        if self._current_folder is None or self._is_computer_view or self._settings is None:
            self.btn_folder_fav.setEnabled(False)
            self.btn_folder_fav.setIcon(make_icon("star", self._palette.muted, size=14))
            return
        self.btn_folder_fav.setEnabled(True)
        if self._is_fav(self._current_folder):
            self.btn_folder_fav.setIcon(make_icon("star_filled", "#F59E0B", size=14))
            self.btn_folder_fav.setToolTip("현재 폴더 즐겨찾기 해제")
        else:
            self.btn_folder_fav.setIcon(make_icon("star", self._palette.muted, size=14))
            self.btn_folder_fav.setToolTip("현재 폴더 즐겨찾기 추가")

    def _refresh_favorites(self) -> None:
        self.favorites_list.blockSignals(True)
        self.favorites_list.clear()
        favs = self._settings.get_favorites() if self._settings is not None else []
        if not favs:
            self.favorites_section.hide()
            self.favorites_list.blockSignals(False)
            return

        is_dark = self._palette.name == "dark"
        for p_str in favs:
            p = Path(p_str)
            meta = self._get_meta(p_str)
            color_hex = meta.get("color", "")
            remark = meta.get("remark", "")
            exists = False
            is_dir = False
            try:
                exists = p.exists()
                is_dir = p.is_dir() if exists else (not p.suffix)
            except OSError:
                is_dir = not p.suffix

            if is_dir:
                ico = make_folder_icon(self._palette.muted, custom_color=color_hex or None, size=16)
                kind = "dir"
            else:
                ico = make_file_ext_icon(p, is_dark=is_dark, custom_color=color_hex or None, size=16)
                kind = "file"

            label = p.name or str(p)
            item = QListWidgetItem(ico, label)
            item.setData(self.ROLE_KIND, kind)
            item.setData(self.ROLE_PATH, str(p))
            item.setData(self.ROLE_COLOR, color_hex)
            item.setData(self.ROLE_REMARK, remark)
            tip = str(p)
            if remark:
                tip += f"\n메모: {remark}"
            if not exists:
                tip += "\n(현재 경로에 접근할 수 없음)"
            elif kind == "file":
                tip += "\n클릭: 미리보기 · 더블클릭 또는 '열기': 탭 고정"
            item.setToolTip(tip)
            self.favorites_list.addItem(item)

        arrow = "▾" if self._fav_expanded else "▸"
        self.btn_fav_toggle.setText(f"{arrow} ★ 즐겨찾기 ({len(favs)})")
        self.favorites_list.setVisible(self._fav_expanded)
        if self._fav_expanded:
            vis_rows = min(len(favs), 5)
            row_h = max(30, self.favorites_list.sizeHintForRow(0) + 4)
            self.favorites_list.setFixedHeight(vis_rows * row_h + 12)
        self.favorites_section.show()
        self.favorites_list.blockSignals(False)

    # ------------------------------------------------------------------
    # Folder Explorer & This PC API
    # ------------------------------------------------------------------

    def current_folder(self) -> Optional[Path]:
        return self._current_folder

    def show_computer_view(self) -> None:
        """Switch folder explorer to top-level '내 컴퓨터' view (drives + cloud roots)."""
        self._is_computer_view = True
        self._current_folder = None
        self.refresh_folder()

    def set_folder(self, folder_path: Optional[str | Path]) -> None:
        if folder_path:
            p = Path(folder_path)
            if p.is_file():
                p = p.parent
            if p.exists() and p.is_dir():
                self._is_computer_view = False
                self._current_folder = p.resolve()
        self.refresh_folder()

    def highlight_active_file(self, file_path: Optional[str | Path]) -> None:
        self._active_file = Path(file_path).resolve() if file_path else None
        if self._active_tab == "folder":
            self._sync_active_file_selection()

    def _sync_active_file_selection(self) -> None:
        if self._active_file is None or self._is_computer_view:
            self._update_folder_open_btn_state()
            return
        target_str = str(self._active_file)
        for i in range(self.folder_list.count()):
            item = self.folder_list.item(i)
            if item.data(self.ROLE_PATH) == target_str:
                self.folder_list.blockSignals(True)
                self.folder_list.setCurrentRow(i)
                self.folder_list.blockSignals(False)
                self._update_folder_open_btn_state()
                return
        self._update_folder_open_btn_state()

    def _go_parent_folder(self) -> None:
        if self._is_computer_view:
            return
        if self._current_folder is None:
            self.show_computer_view()
            return
        parent = self._current_folder.parent
        if parent == self._current_folder:
            # At filesystem or drive root (C:\, D:\, /): ascend to '내 컴퓨터'
            self.show_computer_view()
        elif parent.exists():
            self.set_folder(parent)

    def refresh_folder(self) -> None:
        self._refresh_favorites()
        self._update_folder_fav_btn()

        self.folder_list.blockSignals(True)
        self.folder_list.clear()

        if self._is_computer_view:
            self.folder_files_header.setText("드라이브 · 클라우드")
            self.folder_path_label.setText("내 컴퓨터")
            self.folder_path_label.setToolTip("로컬 드라이브 · 클라우드 드라이브 · 기본 폴더")
            locs = enumerate_computer_locations()
            for loc in locs:
                meta = self._get_meta(loc.path)
                color_hex = meta.get("color", "")
                remark = meta.get("remark", "")
                icon_col = color_hex or (
                    self._palette.accent if loc.kind == "cloud" else self._palette.muted
                )
                if loc.kind == "cloud":
                    ico = make_icon("cloud", icon_col, size=16)
                elif loc.kind == "network":
                    ico = make_icon("network", icon_col, size=16)
                elif loc.kind == "drive":
                    ico = make_icon("hard_drive", icon_col, size=16)
                else:
                    ico = make_folder_icon(self._palette.muted, custom_color=color_hex or None, size=16)

                item = QListWidgetItem(ico, loc.label)
                item.setData(self.ROLE_KIND, "dir")
                item.setData(self.ROLE_PATH, loc.path)
                item.setData(self.ROLE_COLOR, color_hex)
                item.setData(self.ROLE_REMARK, remark)
                item.setData(self.ROLE_ICON_KIND, loc.kind)
                tip = loc.detail
                if remark:
                    tip += f"\n메모: {remark}"
                item.setToolTip(tip)
                self.folder_list.addItem(item)

            if self.folder_list.count() == 0:
                self.folder_empty_label.setText("표시할 드라이브나 클라우드 폴더가 없습니다.")
                self.folder_empty_label.show()
                self.folder_list.hide()
            else:
                self.folder_empty_label.hide()
                self.folder_list.show()

            self.folder_list.blockSignals(False)
            self._update_folder_open_btn_state()
            return

        self.folder_files_header.setText("클릭: 미리보기 · 더블클릭: 열기")
        folder = self._current_folder
        if folder is None or not folder.exists() or not folder.is_dir():
            self.folder_path_label.setText("폴더를 선택하세요")
            self.folder_path_label.setToolTip("")
            self.folder_empty_label.setText("폴더가 선택되지 않았거나\n지원 문서가 없습니다.")
            self.folder_empty_label.show()
            self.folder_list.hide()
            self.folder_list.blockSignals(False)
            self._update_folder_open_btn_state()
            return

        display_name = folder.name or str(folder)
        self.folder_path_label.setText(display_name)
        self.folder_path_label.setToolTip(str(folder))

        dirs: list[Path] = []
        files: list[Path] = []
        try:
            for entry in folder.iterdir():
                if entry.name.startswith("."):
                    continue
                if entry.is_dir():
                    dirs.append(entry)
                elif entry.is_file() and entry.suffix.lower() in ALL_OPEN_EXTENSIONS:
                    files.append(entry)
        except OSError:
            pass

        dirs.sort(key=lambda p: p.name.lower())
        files.sort(key=lambda p: p.name.lower())

        is_dark = self._palette.name == "dark"

        for d in dirs[:100]:
            meta = self._get_meta(d)
            color_hex = meta.get("color", "")
            remark = meta.get("remark", "")
            folder_icon = make_folder_icon(
                self._palette.muted, custom_color=color_hex or None, size=16
            )
            item = QListWidgetItem(folder_icon, d.name)
            item.setData(self.ROLE_KIND, "dir")
            item.setData(self.ROLE_PATH, str(d))
            item.setData(self.ROLE_COLOR, color_hex)
            item.setData(self.ROLE_REMARK, remark)
            tip = str(d)
            if remark:
                tip += f"\n메모: {remark}"
            item.setToolTip(tip)
            self.folder_list.addItem(item)

        for f in files[:300]:
            meta = self._get_meta(f)
            color_hex = meta.get("color", "")
            remark = meta.get("remark", "")
            ext_icon = make_file_ext_icon(
                f, is_dark=is_dark, custom_color=color_hex or None, size=16
            )
            item = QListWidgetItem(ext_icon, f.name)
            item.setData(self.ROLE_KIND, "file")
            item.setData(self.ROLE_PATH, str(f))
            item.setData(self.ROLE_COLOR, color_hex)
            item.setData(self.ROLE_REMARK, remark)
            tip = str(f)
            if remark:
                tip += f"\n메모: {remark}"
            tip += "\n클릭: 미리보기 · 더블클릭 또는 '열기': 탭 고정"
            item.setToolTip(tip)
            self.folder_list.addItem(item)

        if self.folder_list.count() == 0:
            self.folder_empty_label.setText(
                "지원 문서(.md·txt·sql·py·bat·json·pdf·doc·docx·ppt·pptx·html·csv·tsv)가 없습니다."
            )
            self.folder_empty_label.show()
            self.folder_list.hide()
        else:
            self.folder_empty_label.hide()
            self.folder_list.show()

        self.folder_list.blockSignals(False)
        self._sync_active_file_selection()

    def _on_folder_selection_changed(self) -> None:
        if self.folder_list.selectedItems():
            self.favorites_list.blockSignals(True)
            self.favorites_list.clearSelection()
            self.favorites_list.blockSignals(False)
        self._update_folder_open_btn_state()

    def _on_favorites_selection_changed(self) -> None:
        if self.favorites_list.selectedItems():
            self.folder_list.blockSignals(True)
            self.folder_list.clearSelection()
            self.folder_list.blockSignals(False)
        self._update_folder_open_btn_state()

    def _selected_explorer_items(self) -> list[QListWidgetItem]:
        selected = self.folder_list.selectedItems()
        if selected:
            return selected
        return self.favorites_list.selectedItems()

    def _update_folder_open_btn_state(self) -> None:
        if not hasattr(self, "btn_folder_open_selected"):
            return
        items = self._selected_explorer_items()
        files = [it for it in items if it.data(self.ROLE_KIND) == "file" and it.data(self.ROLE_PATH)]
        dirs = [it for it in items if it.data(self.ROLE_KIND) == "dir" and it.data(self.ROLE_PATH)]
        if files:
            self.btn_folder_open_selected.setEnabled(True)
            self.btn_folder_open_selected.setText(f"열기 ({len(files)})" if len(files) > 1 else "열기")
            self.btn_folder_open_selected.setToolTip(
                "선택한 문서를 탭에 고정하여 열기 (Ctrl/Shift+클릭으로 여러 파일 선택 후 열기)"
            )
        elif len(dirs) == 1:
            self.btn_folder_open_selected.setEnabled(True)
            self.btn_folder_open_selected.setText("열기")
            self.btn_folder_open_selected.setToolTip("선택한 폴더 열기")
        else:
            self.btn_folder_open_selected.setEnabled(False)
            self.btn_folder_open_selected.setText("열기")
            self.btn_folder_open_selected.setToolTip(
                "선택한 문서를 탭에 고정하여 열기 (Ctrl/Shift+클릭으로 여러 파일 선택 후 열기)"
            )

    def _on_explorer_item_clicked(self, item: QListWidgetItem) -> None:
        lw = item.listWidget()
        if lw is self.favorites_list:
            self.folder_list.blockSignals(True)
            self.folder_list.clearSelection()
            self.folder_list.blockSignals(False)
        elif lw is self.folder_list:
            self.favorites_list.blockSignals(True)
            self.favorites_list.clearSelection()
            self.favorites_list.blockSignals(False)
        self._update_folder_open_btn_state()
        mods = QApplication.keyboardModifiers()
        if lw is self.folder_list and (
            mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        ):
            return
        kind = item.data(self.ROLE_KIND)
        path_str = item.data(self.ROLE_PATH)
        if not path_str:
            return
        if kind == "file":
            self.file_preview_requested.emit(str(path_str))

    def _on_folder_enter_pressed(self, item: QListWidgetItem) -> None:
        selected_files = [
            it for it in self.folder_list.selectedItems()
            if it.data(self.ROLE_KIND) == "file" and it.data(self.ROLE_PATH)
        ]
        if len(selected_files) >= 2:
            self.open_selected_folder_items()
            return
        self._on_folder_item_activated(item)

    def open_selected_folder_items(self) -> int:
        # Snapshot before emitting because open_file() updates folder_list selection
        items = list(self._selected_explorer_items())
        file_paths = [
            str(it.data(self.ROLE_PATH))
            for it in items
            if it.data(self.ROLE_KIND) == "file" and it.data(self.ROLE_PATH)
        ]
        if file_paths:
            for p in file_paths:
                self.file_selected.emit(p)
            return len(file_paths)
        if len(items) == 1 and items[0].data(self.ROLE_KIND) == "dir":
            path_str = str(items[0].data(self.ROLE_PATH) or "")
            if path_str:
                self.set_folder(Path(path_str))
                return 1
        return 0

    open_selected_folder_files = open_selected_folder_items

    def _on_folder_item_activated(self, item: QListWidgetItem) -> None:
        kind = item.data(self.ROLE_KIND)
        path_str = item.data(self.ROLE_PATH)
        if not path_str:
            return
        if kind == "dir":
            self.set_folder(Path(path_str))
        elif kind == "file":
            self.file_selected.emit(str(path_str))

    def _build_color_submenu(self, menu: QMenu, path_str: str) -> QMenu:
        sub = menu.addMenu(make_icon("palette", self._palette.text, size=14), "색상 지정")
        cur_color = self._get_meta(path_str).get("color", "")
        for cname, hex_code in EXPLORER_COLOR_PRESETS:
            label = f"✓ {cname}" if cur_color == hex_code else cname
            act = sub.addAction(make_color_swatch_icon(hex_code), label)
            act.triggered.connect(lambda _c=False, p=path_str, col=hex_code: self.set_item_color(p, col))
        sub.addSeparator()
        act_pick = sub.addAction("직접 색상 선택...")
        act_pick.triggered.connect(lambda _c=False, p=path_str: self._prompt_custom_color(p))
        act_clear = sub.addAction(make_color_swatch_icon(None), "색상 해제")
        act_clear.setEnabled(bool(cur_color))
        act_clear.triggered.connect(lambda _c=False, p=path_str: self.set_item_color(p, None))
        return sub

    def _prompt_custom_color(self, path_str: str) -> None:
        cur = self._get_meta(path_str).get("color", "#3B82F6")
        chosen = QColorDialog.getColor(QColor(cur), self, "폴더/파일 색상 선택")
        if chosen.isValid():
            self.set_item_color(path_str, chosen.name())

    def _prompt_edit_remark(self, path_str: str) -> None:
        cur = self._get_meta(path_str).get("remark", "")
        name = Path(path_str).name or path_str
        text, ok = QInputDialog.getText(
            self,
            "메모(Remark) 편집",
            f"'{name}' 옆에 표시할 메모 (비우면 삭제):",
            text=cur,
        )
        if ok:
            self.set_item_remark(path_str, text)

    def _populate_item_context_actions(
        self,
        menu: QMenu,
        item: QListWidgetItem,
        from_list: Optional[QListWidget] = None,
    ) -> None:
        path_str = str(item.data(self.ROLE_PATH) or "")
        kind = str(item.data(self.ROLE_KIND) or "")
        selected_files: list[str] = []
        if from_list is self.folder_list:
            selected_files = [
                str(it.data(self.ROLE_PATH))
                for it in self.folder_list.selectedItems()
                if it.data(self.ROLE_KIND) == "file" and it.data(self.ROLE_PATH)
            ]

        if kind == "file" and len(selected_files) > 1:
            menu.addAction(
                f"선택한 {len(selected_files)}개 문서 모두 탭에 고정하여 열기",
                self.open_selected_folder_items,
            )
            if len(selected_files) == 2:
                menu.addAction(
                    make_icon("compare", self._palette.text, size=14),
                    "선택한 2개 문서 비교",
                    lambda p1=selected_files[0], p2=selected_files[1]: self.files_compare_requested.emit(p1, p2),
                )
            return

        if kind == "file" and path_str:
            menu.addAction(
                "미리보기로 보기",
                lambda _c=False, p=path_str: self.file_preview_requested.emit(p),
            )
            act_open = menu.addAction("탭에 고정하여 열기")
            act_open.triggered.connect(lambda: self._on_folder_item_activated(item))
            cmp_icon = make_icon("compare", self._palette.text, size=14)
            menu.addAction(
                cmp_icon,
                "현재 문서와 비교",
                lambda _c=False, p=path_str: self.compare_with_current_requested.emit(p),
            )
            menu.addAction(
                cmp_icon,
                "다른 파일과 비교...",
                lambda _c=False, p=path_str: self.compare_file_requested.emit(p),
            )
        else:
            act_open = menu.addAction("폴더 열기" if kind == "dir" else "문서 열기")
            act_open.triggered.connect(lambda: self._on_folder_item_activated(item))

        if kind == "dir" and path_str:
            menu.addAction(
                make_icon("hash", self._palette.accent, size=14),
                "이 폴더 문서 태그·해시 출력...",
                lambda _c=False, p=path_str: self.folder_tag_report_requested.emit(p),
            )

        if self._settings is not None and path_str:
            is_fav = self._is_fav(path_str)
            fav_icon = make_icon(
                "star_filled" if is_fav else "star",
                "#F59E0B" if is_fav else self._palette.text,
                size=14,
            )
            fav_label = "★ 즐겨찾기에서 제거" if is_fav else "★ 즐겨찾기에 추가"
            menu.addAction(fav_icon, fav_label, lambda _c=False, p=path_str: self.toggle_item_favorite(p))
            self._build_color_submenu(menu, path_str)
            menu.addAction(
                make_icon("tag_note", self._palette.text, size=14),
                "메모(Remark) 편집...",
                lambda _c=False, p=path_str: self._prompt_edit_remark(p),
            )

        menu.addSeparator()
        act_copy = menu.addAction("경로 복사")
        act_copy.triggered.connect(lambda: self._copy_path(path_str))
        act_reveal = menu.addAction("탐색기에서 폴더 열기")
        act_reveal.triggered.connect(lambda: reveal_in_file_manager(path_str))

    def _show_folder_context_menu(self, pos: QPoint) -> None:
        item = self.folder_list.itemAt(pos)
        menu = QMenu(self)
        if item is not None:
            if not item.isSelected():
                self.folder_list.setCurrentItem(item)
            self._populate_item_context_actions(menu, item, from_list=self.folder_list)
            menu.addSeparator()
        if self._current_folder is not None and not self._is_computer_view:
            cur_dir = str(self._current_folder)
            menu.addAction(
                make_icon("hash", self._palette.accent, size=14),
                "현재 폴더 태그·해시 출력...",
                lambda _c=False, p=cur_dir: self.folder_tag_report_requested.emit(p),
            )
        menu.addAction(
            make_icon("computer", self._palette.text, size=14),
            "내 컴퓨터로 이동",
            self.show_computer_view,
        )
        menu.addAction("새로고침", self.refresh_folder)
        menu.exec(self.folder_list.viewport().mapToGlobal(pos))

    def _show_favorites_context_menu(self, pos: QPoint) -> None:
        item = self.favorites_list.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.favorites_list.setCurrentItem(item)
        menu = QMenu(self)
        self._populate_item_context_actions(menu, item, from_list=self.favorites_list)
        menu.exec(self.favorites_list.viewport().mapToGlobal(pos))

    @staticmethod
    def _copy_path(path_str: str) -> None:
        cb = QApplication.clipboard()
        if cb and path_str:
            cb.setText(path_str)
