"""Themes, color palettes, typography font resolution, and Qt stylesheets."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class ThemePalette:
    name: str
    chrome: str
    chrome_alt: str
    canvas: str
    border: str
    text: str
    muted: str
    accent: str
    accent_hover: str
    accent_soft: str
    code_bg: str
    inline_code_bg: str
    inline_code_fg: str
    quote_bar: str
    quote_bg: str
    table_header_bg: str
    table_border: str
    selection_bg: str
    find_match_bg: str
    find_current_bg: str
    line_number_bg: str
    line_number_fg: str
    current_line_bg: str
    gutter_border: str
    scrollbar_handle: str
    scrollbar_hover: str
    hover_bg: str
    checked_bg: str
    danger: str
    highlight_bg: str
    highlight_fg: str
    syn_keyword: str
    syn_string: str
    syn_comment: str
    syn_number: str
    syn_func: str


LIGHT_PALETTE = ThemePalette(
    name="light",
    chrome="#F7F6F3",
    chrome_alt="#EFECE6",
    canvas="#FFFFFF",
    border="#E5E3DC",
    text="#1F2328",
    muted="#656D76",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    accent_soft="#EFF6FF",
    code_bg="#F3F4F6",
    inline_code_bg="#F1EFEA",
    inline_code_fg="#B42318",
    quote_bar="#94A3B8",
    quote_bg="#F8FAFC",
    table_header_bg="#F3F4F6",
    table_border="#D8DCE3",
    selection_bg="#DBEAFE",
    find_match_bg="#FEF08A",
    find_current_bg="#FB923C",
    line_number_bg="#F7F6F3",
    line_number_fg="#8C959F",
    current_line_bg="#F6F8FA",
    gutter_border="#E5E3DC",
    scrollbar_handle="#D0CEC7",
    scrollbar_hover="#B5B2A8",
    hover_bg="#EAE7E0",
    checked_bg="#E0EAFF",
    danger="#DC2626",
    highlight_bg="#FEF08A",
    highlight_fg="#1F2328",
    syn_keyword="#CF222E",
    syn_string="#0A3069",
    syn_comment="#6E7781",
    syn_number="#0550AE",
    syn_func="#8250DF",
)

SEPIA_PALETTE = ThemePalette(
    name="sepia",
    chrome="#EFE6D5",
    chrome_alt="#E6DAC5",
    canvas="#FBF5E9",
    border="#DDD0BA",
    text="#3B2F23",
    muted="#7A6A58",
    accent="#B45309",
    accent_hover="#92400E",
    accent_soft="#FEF3C7",
    code_bg="#F2E9D8",
    inline_code_bg="#EDE2CE",
    inline_code_fg="#9A3412",
    quote_bar="#C2A378",
    quote_bg="#F5ECDC",
    table_header_bg="#EFE5D2",
    table_border="#D5C5AA",
    selection_bg="#FDE68A",
    find_match_bg="#FDE047",
    find_current_bg="#EA580C",
    line_number_bg="#EFE6D5",
    line_number_fg="#8C7A65",
    current_line_bg="#F5ECDC",
    gutter_border="#DDD0BA",
    scrollbar_handle="#CBBBA2",
    scrollbar_hover="#B09D82",
    hover_bg="#E5D8C1",
    checked_bg="#FDE68A",
    danger="#B91C1C",
    highlight_bg="#FDE047",
    highlight_fg="#3B2F23",
    syn_keyword="#9A3412",
    syn_string="#166534",
    syn_comment="#8C7A65",
    syn_number="#0369A1",
    syn_func="#6D28D9",
)

DARK_PALETTE = ThemePalette(
    name="dark",
    chrome="#181A1F",
    chrome_alt="#21242B",
    canvas="#1E2026",
    border="#2D313B",
    text="#E6EDF3",
    muted="#8B949E",
    accent="#60A5FA",
    accent_hover="#3B82F6",
    accent_soft="#1E293B",
    code_bg="#15171C",
    inline_code_bg="#282C34",
    inline_code_fg="#F59E0B",
    quote_bar="#4B5563",
    quote_bg="#23262F",
    table_header_bg="#252830",
    table_border="#353B48",
    selection_bg="#1E3A5F",
    find_match_bg="#664D03",
    find_current_bg="#D97706",
    line_number_bg="#181A1F",
    line_number_fg="#6E7681",
    current_line_bg="#242730",
    gutter_border="#2D313B",
    scrollbar_handle="#3A3F4B",
    scrollbar_hover="#525866",
    hover_bg="#292D36",
    checked_bg="#1E3A5F",
    danger="#F87171",
    highlight_bg="#854D0E",
    highlight_fg="#FEF9C3",
    syn_keyword="#FF7B72",
    syn_string="#A5D6FF",
    syn_comment="#8B949E",
    syn_number="#79C0FF",
    syn_func="#D2A8FF",
)


def get_palette(theme_name: str) -> ThemePalette:
    if theme_name == "dark":
        return DARK_PALETTE
    if theme_name == "sepia":
        return SEPIA_PALETTE
    return LIGHT_PALETTE


def resolve_default_fonts() -> tuple[str, str]:
    """Return OS-appropriate (ui_font, code_font) matched against available system fonts."""
    if sys.platform.startswith("win"):
        ui_candidates = ["Malgun Gothic", "Pretendard", "Noto Sans KR", "Segoe UI", "Arial"]
        code_candidates = ["D2Coding", "Consolas", "Cascadia Mono", "Courier New"]
    elif sys.platform == "darwin":
        ui_candidates = ["Apple SD Gothic Neo", "Pretendard", "Noto Sans KR", "Helvetica Neue"]
        code_candidates = ["D2Coding", "Menlo", "SF Mono", "Monaco"]
    else:
        ui_candidates = [
            "Noto Sans CJK KR",
            "Noto Sans KR",
            "NanumGothic",
            "Malgun Gothic",
            "DejaVu Sans",
        ]
        code_candidates = [
            "D2Coding",
            "Noto Sans Mono CJK KR",
            "DejaVu Sans Mono",
            "Ubuntu Mono",
            "Liberation Mono",
        ]

    available: set[str] = set()
    if QApplication.instance() is not None:
        try:
            available = set(QFontDatabase.families())
        except Exception:
            available = set()

    if available:
        ui_font = next((f for f in ui_candidates if f in available), ui_candidates[0])
        code_font = next((f for f in code_candidates if f in available), code_candidates[-1])
    else:
        ui_font = ui_candidates[0]
        code_font = code_candidates[0]

    return ui_font, code_font


def build_app_qss(p: ThemePalette, ui_font: str = "") -> str:
    """Build a crisp, modern stylesheet tailored to the active ThemePalette."""
    font_rule = f'font-family: "{ui_font}", "Noto Sans CJK KR", "Malgun Gothic", sans-serif;' if ui_font else ""
    return f"""
    QMainWindow, QDialog {{
        background-color: {p.chrome};
        color: {p.text};
        {font_rule}
    }}

    QWidget {{
        color: {p.text};
    }}

    /* Menu Bar & Menus */
    QMenuBar {{
        background-color: {p.chrome};
        color: {p.text};
        border-bottom: 1px solid {p.border};
        padding: 2px 8px;
        font-size: 13px;
    }}
    QMenuBar::item {{
        background: transparent;
        padding: 5px 10px;
        border-radius: 5px;
        margin: 1px 2px;
    }}
    QMenuBar::item:selected, QMenuBar::item:pressed {{
        background-color: {p.hover_bg};
    }}
    QMenu {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 5px;
        font-size: 13px;
    }}
    QMenu::item {{
        padding: 6px 24px 6px 12px;
        border-radius: 5px;
        margin: 1px 2px;
    }}
    QMenu::item:selected {{
        background-color: {p.accent_soft};
        color: {p.accent};
    }}
    QMenu::item:disabled {{
        color: {p.muted};
    }}
    QMenu::separator {{
        height: 1px;
        background: {p.border};
        margin: 4px 8px;
    }}

    /* Header & Formatting Toolbars */
    QWidget#HeaderBar {{
        background-color: {p.chrome};
        border-bottom: 1px solid {p.border};
    }}
    QWidget#FormatBar {{
        background-color: {p.chrome};
        border-bottom: 1px solid {p.border};
    }}
    QLabel#FileTitleLabel {{
        color: {p.text};
        font-size: 13px;
        font-weight: 600;
        padding: 0 6px;
    }}
    QLabel#DirtyBadge {{
        color: {p.accent};
        font-size: 12px;
        font-weight: 700;
    }}

    QToolButton, QPushButton#ChromeBtn {{
        background-color: transparent;
        color: {p.text};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 9px;
        font-size: 12.5px;
        font-weight: 500;
    }}
    QToolButton:hover, QPushButton#ChromeBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}
    QToolButton:pressed, QPushButton#ChromeBtn:pressed {{
        background-color: {p.chrome_alt};
    }}
    QToolButton:checked {{
        background-color: {p.checked_bg};
        color: {p.accent};
        border-color: {p.accent};
    }}
    QToolButton:disabled {{
        color: {p.muted};
    }}
    QToolButton::menu-indicator {{
        subcontrol-position: right center;
        padding-right: 4px;
    }}
    QToolButton#HeaderIconBtn {{
        background-color: transparent;
        color: {p.text};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 5px 8px;
        min-height: 20px;
    }}
    QToolButton#HeaderIconBtn[popupMode="2"] {{
        padding: 5px 18px 5px 8px;
    }}
    QToolButton#HeaderIconBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}
    QToolButton#HeaderIconBtn:checked {{
        background-color: {p.checked_bg};
        color: {p.accent};
        border-color: {p.accent};
    }}
    QToolButton#FormatIconBtn {{
        background-color: transparent;
        color: {p.text};
        border: 1px solid transparent;
        border-radius: 6px;
        min-width: 28px;
        min-height: 28px;
        max-width: 30px;
        max-height: 30px;
        padding: 4px;
    }}
    QToolButton#FormatIconBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}
    QToolButton#FormatIconBtn:pressed {{
        background-color: {p.chrome_alt};
    }}
    QToolButton#FormatIconBtn:checked {{
        background-color: {p.checked_bg};
        color: {p.accent};
        border-color: {p.accent};
    }}
    QToolButton#FolderIconBtn {{
        background-color: transparent;
        color: {p.text};
        border: 1px solid transparent;
        border-radius: 5px;
        padding: 3px;
        min-width: 24px;
        min-height: 24px;
    }}
    QToolButton#FolderIconBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}
    QFrame#ToolbarDivider {{
        background-color: {p.border};
        border: none;
        min-width: 1px;
        max-width: 1px;
        min-height: 18px;
        max-height: 18px;
        margin: 4px 4px;
    }}

    /* External File Change Banner */
    QFrame#ExternalChangeBanner {{
        background-color: {p.accent_soft};
        border-bottom: 1px solid {p.border};
        padding: 2px 6px;
    }}
    QLabel#ExternalChangeLabel {{
        color: {p.text};
        font-size: 12.5px;
        font-weight: 500;
    }}
    QFrame#UpdateBanner {{
        background-color: {p.accent_soft};
        border-bottom: 1px solid {p.accent};
        padding: 2px 6px;
    }}
    QLabel#UpdateBannerLabel {{
        color: {p.text};
        font-size: 12.5px;
        font-weight: 600;
    }}

    /* Segmented Mode Switcher */
    QFrame#ModeSwitcher {{
        background-color: {p.chrome_alt};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 2px;
    }}
    QPushButton#ModePill {{
        background-color: transparent;
        color: {p.muted};
        border: none;
        border-radius: 6px;
        padding: 4px 11px;
        font-size: 12.5px;
        font-weight: 600;
    }}
    QPushButton#ModePill:hover {{
        color: {p.text};
    }}
    QPushButton#ModePill:checked {{
        background-color: {p.canvas};
        color: {p.accent};
        border: 1px solid {p.border};
    }}

    /* Combobox inside Format Bar & Dialogs */
    QComboBox {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 3px 10px;
        font-size: 12.5px;
        min-height: 22px;
    }}
    QComboBox:hover {{
        border-color: {p.accent};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        selection-background-color: {p.accent_soft};
        selection-color: {p.accent};
        outline: none;
    }}

    /* TOC & Folder Sidebar */
    QWidget#TocPanel {{
        background-color: {p.chrome};
        border-right: 1px solid {p.border};
    }}
    QFrame#SidebarTabBar {{
        background-color: {p.chrome_alt};
        border: 1px solid {p.border};
        border-radius: 7px;
        padding: 2px;
    }}
    QPushButton#SidebarTabBtn {{
        background-color: transparent;
        color: {p.muted};
        border: none;
        border-radius: 5px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton#SidebarTabBtn:hover {{
        color: {p.text};
    }}
    QPushButton#SidebarTabBtn:checked {{
        background-color: {p.canvas};
        color: {p.accent};
        border: 1px solid {p.border};
    }}
    QLabel#TocTitle {{
        color: {p.muted};
        font-size: 11.5px;
        font-weight: 700;
        letter-spacing: 0.5px;
    }}
    QLabel#FolderPathLabel {{
        color: {p.muted};
        font-size: 11.5px;
        font-weight: 600;
        padding: 2px 4px;
    }}
    QLabel#TocEmptyLabel {{
        color: {p.muted};
        font-size: 12.5px;
        padding: 16px 12px;
    }}
    QPushButton#FavSectionHeader {{
        background-color: transparent;
        color: {p.muted};
        border: none;
        text-align: left;
        padding: 4px 10px 3px 10px;
        font-size: 11.5px;
        font-weight: 700;
    }}
    QPushButton#FavSectionHeader:hover {{
        color: {p.text};
        background-color: {p.hover_bg};
    }}
    QFrame#FavoritesDivider {{
        background-color: {p.border};
        border: none;
        min-height: 1px;
        max-height: 1px;
        margin: 2px 8px;
    }}
    QListWidget#TocList, QListWidget#FolderList, QListWidget#FavoritesList {{
        background-color: transparent;
        border: none;
        outline: none;
        padding: 4px 6px;
        font-size: 12.5px;
    }}
    QListWidget#TocList::item, QListWidget#FolderList::item, QListWidget#FavoritesList::item {{
        color: {p.text};
        padding: 5px 8px;
        border-radius: 6px;
        margin: 1px 0;
    }}
    QListWidget#FavoritesList::item {{
        padding: 4px 8px;
    }}
    QListWidget#TocList::item:hover, QListWidget#FolderList::item:hover, QListWidget#FavoritesList::item:hover {{
        background-color: {p.hover_bg};
    }}
    QListWidget#TocList::item:selected, QListWidget#FolderList::item:selected, QListWidget#FavoritesList::item:selected {{
        background-color: {p.accent_soft};
        color: {p.accent};
        font-weight: 600;
    }}
    QToolButton#SplitSyncBtn {{
        background-color: {p.chrome_alt};
        color: {p.muted};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 4px 9px;
        font-size: 12px;
        font-weight: 600;
    }}
    QToolButton#SplitSyncBtn:hover {{
        background-color: {p.hover_bg};
        color: {p.text};
    }}
    QToolButton#SplitSyncBtn:checked {{
        background-color: {p.checked_bg};
        color: {p.accent};
        border-color: {p.accent};
    }}
    QToolButton#FavStarBtn {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px;
    }}
    QToolButton#FavStarBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}
    QToolButton#FavStarBtn:checked {{
        background-color: transparent;
        border-color: transparent;
    }}
    QToolButton#FavStarBtn:checked:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}

    /* Splitter Handle */
    QSplitter::handle {{
        background-color: {p.border};
        width: 1px;
    }}

    /* Editors */
    QTextEdit#WysiwygEditor, QPlainTextEdit#RawEditor {{
        background-color: {p.canvas};
        color: {p.text};
        border: none;
        selection-background-color: {p.selection_bg};
        selection-color: {p.text};
    }}
    QTextBrowser#ReleaseNotesView {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 8px;
        selection-background-color: {p.selection_bg};
        selection-color: {p.text};
    }}

    /* Find & Replace Bar */
    QFrame#FindReplaceBar {{
        background-color: {p.chrome};
        border-bottom: 1px solid {p.border};
    }}
    QLineEdit {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 4px 9px;
        font-size: 12.5px;
        selection-background-color: {p.selection_bg};
    }}
    QLineEdit:focus {{
        border-color: {p.accent};
    }}
    QLabel#FindCountLabel {{
        color: {p.muted};
        font-size: 12px;
        min-width: 56px;
    }}

    /* Buttons in Dialogs & Find Bar */
    QPushButton {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 5px 12px;
        font-size: 12.5px;
        font-weight: 500;
    }}
    QPushButton:hover {{
        background-color: {p.hover_bg};
    }}
    QPushButton:default, QPushButton#AccentButton {{
        background-color: {p.accent};
        color: #FFFFFF;
        border-color: {p.accent};
        font-weight: 600;
    }}
    QPushButton:default:hover, QPushButton#AccentButton:hover {{
        background-color: {p.accent_hover};
        border-color: {p.accent_hover};
    }}

    /* Bottom Document Tab Strip */
    QFrame#BottomTabStrip {{
        background-color: {p.chrome_alt};
        border-top: 1px solid {p.border};
    }}
    QTabBar#DocumentTabBar {{
        background-color: transparent;
        border: none;
        qproperty-drawBase: 0;
    }}
    QTabBar#DocumentTabBar::tab {{
        background-color: transparent;
        color: {p.muted};
        border: none;
        border-right: 1px solid {p.border};
        border-top: 2px solid transparent;
        padding: 6px 10px 6px 14px;
        min-width: 100px;
        max-width: 220px;
        font-size: 12px;
        font-weight: 500;
    }}
    QTabBar#DocumentTabBar::tab:hover {{
        background-color: {p.hover_bg};
        color: {p.text};
    }}
    QTabBar#DocumentTabBar::tab:selected {{
        background-color: {p.canvas};
        color: {p.text};
        font-weight: 600;
        border-top: 2px solid {p.accent};
    }}
    QToolButton#NewTabBtn {{
        background-color: transparent;
        color: {p.muted};
        border: 1px solid transparent;
        border-radius: 5px;
        padding: 3px 9px;
        margin: 2px 6px;
        font-size: 14px;
        font-weight: 700;
    }}
    QToolButton#NewTabBtn:hover {{
        background-color: {p.hover_bg};
        color: {p.text};
        border-color: {p.border};
    }}

    /* Status Bar */
    QStatusBar {{
        background-color: {p.chrome};
        color: {p.muted};
        border-top: 1px solid {p.border};
        font-size: 12px;
        padding: 2px 10px;
    }}
    QStatusBar::item {{
        border: none;
    }}
    QStatusBar QLabel {{
        color: {p.muted};
        font-size: 12px;
        padding: 0 6px;
    }}
    QToolButton#ZoomBtn {{
        background-color: transparent;
        color: {p.muted};
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 1px 6px;
        font-size: 12px;
        font-weight: 700;
    }}
    QToolButton#ZoomBtn:hover {{
        background-color: {p.hover_bg};
        color: {p.text};
        border-color: {p.border};
    }}
    QToolButton#ZoomLabelBtn {{
        background-color: transparent;
        color: {p.text};
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 1px 14px 1px 6px;
        font-size: 12px;
        font-weight: 600;
        min-width: 44px;
    }}
    QToolButton#ZoomLabelBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}

    /* Scrollbars */
    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px 1px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.scrollbar_handle};
        min-height: 28px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {p.scrollbar_hover};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        height: 0px;
        background: transparent;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 1px 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {p.scrollbar_handle};
        min-width: 28px;
        border-radius: 4px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {p.scrollbar_hover};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        width: 0px;
        background: transparent;
    }}

    /* SpinBox & Sliders */
    QSpinBox {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 3px 8px;
    }}
    QGroupBox {{
        border: 1px solid {p.border};
        border-radius: 8px;
        margin-top: 10px;
        padding-top: 12px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 10px;
        padding: 0 6px;
        color: {p.muted};
    }}

    /* Side-by-Side File Compare Tab */
    QFrame#CompareToolBar {{
        background-color: {p.chrome};
        border-bottom: 1px solid {p.border};
    }}
    QLabel#CompareBadge {{
        background-color: {"#3B1F5E" if p.name == "dark" else "#F3E8FF"};
        color: {"#E9D5FF" if p.name == "dark" else "#6D28D9"};
        border: 1px solid {"#7E22CE" if p.name == "dark" else "#C4B5FD"};
        border-radius: 5px;
        padding: 2px 8px;
        font-size: 11.5px;
        font-weight: 700;
    }}
    QLabel#CompareSummaryLabel {{
        color: {p.text};
        font-size: 12px;
        font-weight: 600;
        padding: 0 4px;
    }}
    QLabel#CompareIndexLabel {{
        color: {p.muted};
        font-size: 12px;
        font-weight: 600;
        min-width: 44px;
    }}
    QPushButton#CompareActionBtn {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 5px;
        padding: 3px 9px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#CompareActionBtn:hover {{
        background-color: {p.hover_bg};
    }}
    QPushButton#CompareActionBtn:disabled {{
        color: {p.muted};
        opacity: 0.55;
    }}
    QPushButton#CompareMergeBtn {{
        background-color: {"#2E1065" if p.name == "dark" else "#EDE9FE"};
        color: {"#DDD6FE" if p.name == "dark" else "#5B21B6"};
        border: 1px solid {"#7C3AED" if p.name == "dark" else "#C4B5FD"};
        border-radius: 5px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton#CompareMergeBtn:hover {{
        background-color: {"#4C1D95" if p.name == "dark" else "#DDD6FE"};
    }}
    QPushButton#CompareMergeBtn:disabled {{
        background-color: {p.chrome_alt};
        color: {p.muted};
        border-color: {p.border};
    }}
    QLabel#CompareBadge[draftMode="true"] {{
        background-color: {"#134E4A" if p.name == "dark" else "#CCFBF1"};
        color: {"#99F6E4" if p.name == "dark" else "#0F766E"};
        border: 1px solid {"#14B8A6" if p.name == "dark" else "#5EEAD4"};
    }}
    QPushButton#CompareSpaceBrBtn {{
        background-color: {"#1E3A8A" if p.name == "dark" else "#DBEAFE"};
        color: {"#BFDBFE" if p.name == "dark" else "#1D4ED8"};
        border: 1px solid {"#3B82F6" if p.name == "dark" else "#93C5FD"};
        border-radius: 5px;
        padding: 3px 9px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton#CompareSpaceBrBtn:hover {{
        background-color: {"#1D4ED8" if p.name == "dark" else "#BFDBFE"};
    }}
    QPushButton#CompareSpaceBrBtn:disabled {{
        background-color: {p.chrome_alt};
        color: {p.muted};
        border-color: {p.border};
    }}
    QPushButton#CompareCommitBtn {{
        background-color: {"#065F46" if p.name == "dark" else "#D1FAE5"};
        color: {"#A7F3D0" if p.name == "dark" else "#047857"};
        border: 1px solid {"#10B981" if p.name == "dark" else "#6EE7B7"};
        border-radius: 5px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 700;
    }}
    QPushButton#CompareCommitBtn:hover {{
        background-color: {"#047857" if p.name == "dark" else "#A7F3D0"};
    }}
    QPushButton#CompareCommitBtn:disabled {{
        background-color: {p.chrome_alt};
        color: {p.muted};
        border-color: {p.border};
    }}
    QLabel#CompareDraftPill {{
        color: {"#6EE7B7" if p.name == "dark" else "#0F766E"};
        background-color: {"#064E3B" if p.name == "dark" else "#ECFDF5"};
        border: 1px solid {"#10B981" if p.name == "dark" else "#A7F3D4"};
        border-radius: 4px;
        padding: 1px 6px;
        font-size: 11px;
        font-weight: 600;
    }}
    QFrame#ComparePaneHeader {{
        background-color: {p.chrome_alt};
        border-bottom: 1px solid {p.border};
    }}
    QLabel#CompareSideTag {{
        background-color: {p.accent_soft};
        color: {p.accent};
        border-radius: 4px;
        padding: 1px 6px;
        font-size: 11px;
        font-weight: 700;
    }}
    QLabel#ComparePaneName {{
        color: {p.text};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#CompareEncTag {{
        color: {p.muted};
        background-color: {p.canvas};
        border: 1px solid {p.border};
        border-radius: 4px;
        padding: 1px 5px;
        font-size: 11px;
    }}
    QToolButton#CompareMiniBtn {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 4px;
        padding: 2px 8px;
        font-size: 11.5px;
    }}
    QToolButton#CompareMiniBtn:hover {{
        background-color: {p.hover_bg};
    }}
    QToolButton#CompareMiniBtn:disabled {{
        color: {p.muted};
    }}

    /* --- Markdown Tag Bar & Sidebar Tag Explorer --- */
    QFrame#DocumentTagBar {{
        background-color: {p.chrome_alt};
        border-bottom: 1px solid {p.border};
    }}
    QLabel#TagBarTitle {{
        color: {p.muted};
        font-size: 11.5px;
        font-weight: 700;
        padding-right: 2px;
    }}
    QFrame#TagChip {{
        background-color: {"#2E1065" if p.name == "dark" else "#F3E8FF"};
        border: 1px solid {"#6D28D9" if p.name == "dark" else "#D8B4FE"};
        border-radius: 10px;
    }}
    QFrame#TagChipInline {{
        background-color: {p.canvas};
        border: 1px dashed {"#8B5CF6" if p.name == "dark" else "#A78BFA"};
        border-radius: 10px;
    }}
    QPushButton#TagChipBtn {{
        background: transparent;
        border: none;
        color: {"#E9D5FF" if p.name == "dark" else "#5B21B6"};
        font-size: 11.5px;
        font-weight: 600;
        padding: 1px 6px;
    }}
    QPushButton#TagChipBtn:hover {{
        text-decoration: underline;
    }}
    QToolButton#TagChipCloseBtn {{
        background: transparent;
        border: none;
        color: {"#C4B5FD" if p.name == "dark" else "#7C3AED"};
        font-size: 12px;
        font-weight: 700;
        padding: 0px 5px 1px 1px;
        border-radius: 8px;
    }}
    QToolButton#TagChipCloseBtn:hover {{
        background-color: {"#5B21B6" if p.name == "dark" else "#E9D5FF"};
    }}
    QPushButton#TagAddBtn {{
        background-color: {p.canvas};
        color: {p.muted};
        border: 1px dashed {p.border};
        border-radius: 10px;
        padding: 1px 8px;
        font-size: 11.5px;
        font-weight: 600;
    }}
    QPushButton#TagAddBtn:hover {{
        color: {p.accent};
        border-color: {p.accent};
        background-color: {p.hover_bg};
    }}
    QLineEdit#TagInputEdit {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.accent};
        border-radius: 10px;
        padding: 1px 8px;
        font-size: 11.5px;
        min-width: 140px;
        max-width: 240px;
    }}
    QToolButton#TagBarActionBtn {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 5px;
        padding: 2px 8px;
        font-size: 11.5px;
        font-weight: 600;
    }}
    QToolButton#TagBarActionBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.accent};
    }}
    QLabel#TagSectionLabel {{
        color: {p.muted};
        font-size: 11px;
        font-weight: 700;
        padding: 4px 12px 2px 12px;
    }}
    QListWidget#TagFilterList, QListWidget#TagDocList {{
        background-color: transparent;
        border: none;
        outline: none;
        padding: 2px 6px;
        font-size: 12.5px;
    }}
    QListWidget#TagFilterList::item, QListWidget#TagDocList::item {{
        padding: 5px 8px;
        border-radius: 5px;
        color: {p.text};
        margin: 1px 0;
    }}
    QListWidget#TagFilterList::item:hover, QListWidget#TagDocList::item:hover {{
        background-color: {p.hover_bg};
    }}
    QListWidget#TagFilterList::item:selected, QListWidget#TagDocList::item:selected {{
        background-color: {p.accent_soft};
        color: {p.accent};
        font-weight: 600;
    }}
    QLineEdit#TagSearchEdit {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
        margin: 2px 8px 4px 8px;
    }}
    QLineEdit#TagSearchEdit:focus {{
        border-color: {p.accent};
    }}
    QToolButton#TagMiniBtn {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 4px;
        padding: 1px 8px;
        font-size: 11px;
        font-weight: 600;
    }}
    QToolButton#TagMiniBtn:hover:enabled {{
        background-color: {p.hover_bg};
        border-color: {p.accent};
        color: {p.accent};
    }}
    QToolButton#TagMiniBtn:disabled {{
        color: {p.muted};
        background-color: transparent;
    }}
    QFrame#PdfToolbar {{
        background-color: {p.chrome};
        border-bottom: 1px solid {p.border};
    }}
    QSpinBox#PdfPageSpin {{
        background-color: {p.canvas};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 5px;
        padding: 2px 4px;
        font-size: 12px;
        font-weight: 600;
    }}
    QSpinBox#PdfPageSpin:focus {{
        border-color: {p.accent};
    }}
    QToolButton#PdfToolBtn, QToolButton#PdfActionBtn {{
        background-color: transparent;
        color: {p.text};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 5px;
        font-size: 11.5px;
        font-weight: 500;
    }}
    QToolButton#PdfToolBtn:hover, QToolButton#PdfActionBtn:hover {{
        background-color: {p.hover_bg};
        border-color: {p.border};
    }}
    QToolButton#PdfToolBtn:checked {{
        background-color: {p.accent_soft};
        color: {p.accent};
        border-color: {p.accent};
        font-weight: 600;
    }}
    QToolButton#PdfToolBtn:disabled, QToolButton#PdfActionBtn:disabled {{
        color: {p.muted};
    }}
    QToolButton#PdfConvertBtn {{
        background-color: {p.accent_soft};
        color: {p.accent};
        border: 1px solid {p.accent};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 11.5px;
        font-weight: 600;
    }}
    QToolButton#PdfConvertBtn:hover {{
        background-color: {p.accent};
        color: #FFFFFF;
    }}
    QFrame#PdfFindBar {{
        background-color: {p.chrome_alt};
        border-bottom: 1px solid {p.border};
    }}
    QScrollArea#PdfScrollArea {{
        background-color: {p.chrome_alt};
        border: none;
    }}
    QToolButton#PreviewPinBtn {{
        background-color: {p.accent_soft};
        color: {p.accent};
        border: 1px solid {p.accent};
        border-radius: 5px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}
    QToolButton#PreviewPinBtn:hover {{
        background-color: {p.accent};
        color: #FFFFFF;
    }}
    """
