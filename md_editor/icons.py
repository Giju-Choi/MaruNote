"""Pure-SVG vector icon engine and application logo generator for Maru Note."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

APP_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="maruBg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#2563EB"/>
      <stop offset="100%" stop-color="#0EA5E9"/>
    </linearGradient>
    <linearGradient id="maruFold" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#E0F2FE"/>
      <stop offset="100%" stop-color="#BAE6FD"/>
    </linearGradient>
  </defs>
  <rect x="8" y="8" width="112" height="112" rx="28" fill="url(#maruBg)"/>
  <path d="M32 28h46l18 18v54a8 8 0 0 1-8 8H32a8 8 0 0 1-8-8V36a8 8 0 0 1 8-8z" fill="#FFFFFF"/>
  <path d="M78 28v14a4 4 0 0 0 4 4h14z" fill="url(#maruFold)"/>
  <path d="M40 84V54l16 18 16-18v30" fill="none" stroke="#1D4ED8" stroke-width="7.5" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M40 94h44" fill="none" stroke="#38BDF8" stroke-width="5" stroke-linecap="round"/>
</svg>
"""

ICONS: dict[str, str] = {
    # Header / Navigation
    "sidebar": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<line x1="9" y1="4" x2="9" y2="20"/>'
    ),
    "file_plus": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<line x1="12" y1="18" x2="12" y2="12"/>'
        '<line x1="9" y1="15" x2="15" y2="15"/>'
    ),
    "folder_open": (
        '<path d="M3 7v11a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-7l-2-2H5a2 2 0 0 0-2 2z"/>'
        '<path d="M3 11h18"/>'
    ),
    "save": (
        '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/>'
        '<polyline points="17 21 17 13 7 13 7 21"/>'
        '<polyline points="7 3 7 8 15 8"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7"/>'
        '<line x1="21" y1="21" x2="16.2" y2="16.2"/>'
    ),
    "download": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<polyline points="7 10 12 15 17 10"/>'
        '<line x1="12" y1="15" x2="12" y2="3"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<line x1="12" y1="2" x2="12" y2="5"/>'
        '<line x1="12" y1="19" x2="12" y2="22"/>'
        '<line x1="4.93" y1="4.93" x2="7.05" y2="7.05"/>'
        '<line x1="16.95" y1="16.95" x2="19.07" y2="19.07"/>'
        '<line x1="2" y1="12" x2="5" y2="12"/>'
        '<line x1="19" y1="12" x2="22" y2="12"/>'
        '<line x1="4.93" y1="19.07" x2="7.05" y2="16.95"/>'
        '<line x1="16.95" y1="7.05" x2="19.07" y2="4.93"/>'
    ),
    "book_open": (
        '<path d="M2 4h6a4 4 0 0 1 4 4v12a3 3 0 0 0-3-3H2z"/>'
        '<path d="M22 4h-6a4 4 0 0 0-4 4v12a3 3 0 0 1 3-3h7z"/>'
    ),
    "moon": (
        '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
    ),
    "maximize": (
        '<polyline points="15 3 21 3 21 9"/>'
        '<polyline points="9 21 3 21 3 15"/>'
        '<line x1="21" y1="3" x2="14" y2="10"/>'
        '<line x1="3" y1="21" x2="10" y2="14"/>'
    ),
    "minimize": (
        '<polyline points="4 14 10 14 10 20"/>'
        '<polyline points="20 10 14 10 14 4"/>'
        '<line x1="14" y1="10" x2="21" y2="3"/>'
        '<line x1="3" y1="21" x2="10" y2="14"/>'
    ),
    # Formatting Toolbar
    "undo": (
        '<path d="M9 14L4 9l5-5"/>'
        '<path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5v0a5.5 5.5 0 0 1-5.5 5.5H11"/>'
    ),
    "redo": (
        '<path d="M15 14l5-5-5-5"/>'
        '<path d="M20 9H9.5A5.5 5.5 0 0 0 4 14.5v0A5.5 5.5 0 0 0 9.5 20H13"/>'
    ),
    "bold": (
        '<path d="M7 5h6a3.5 3.5 0 0 1 0 7H7z"/>'
        '<path d="M7 12h7a3.5 3.5 0 0 1 0 7H7z"/>'
    ),
    "italic": (
        '<line x1="19" y1="5" x2="10" y2="5"/>'
        '<line x1="14" y1="19" x2="5" y2="19"/>'
        '<line x1="15" y1="5" x2="9" y2="19"/>'
    ),
    "underline": (
        '<path d="M6 4v7a6 6 0 0 0 12 0V4"/>'
        '<line x1="4" y1="20" x2="20" y2="20"/>'
    ),
    "strikethrough": (
        '<line x1="4" y1="12" x2="20" y2="12"/>'
        '<path d="M16 7.5C16 5.6 14.3 4.5 12 4.5S8 5.6 8 7.5c0 1.4.8 2.2 2.4 2.7"/>'
        '<path d="M8 16.5c0 1.9 1.7 3 4 3s4-1.1 4-3c0-1.1-.5-1.8-1.5-2.3"/>'
    ),
    "highlighter": (
        '<path d="M9 11l-6 6v3h9l3-3"/>'
        '<path d="M22 12l-4.6 4.6a2 2 0 0 1-2.8 0l-5.2-5.2a2 2 0 0 1 0-2.8L14 4"/>'
    ),
    "code": (
        '<polyline points="8 7 3 12 8 17"/>'
        '<polyline points="16 7 21 12 16 17"/>'
        '<line x1="14" y1="5" x2="10" y2="19"/>'
    ),
    "remove_format": (
        '<path d="M20 20H7L3 16a1.5 1.5 0 0 1 0-2.1L13.1 3.8a1.5 1.5 0 0 1 2.1 0l5 5a1.5 1.5 0 0 1 0 2.1L11 20"/>'
        '<path d="M9.5 7.5l7 7"/>'
    ),
    "list": (
        '<line x1="9" y1="6" x2="20" y2="6"/>'
        '<line x1="9" y1="12" x2="20" y2="12"/>'
        '<line x1="9" y1="18" x2="20" y2="18"/>'
        '<circle cx="4.5" cy="6" r="1.2" fill="{color}" stroke="none"/>'
        '<circle cx="4.5" cy="12" r="1.2" fill="{color}" stroke="none"/>'
        '<circle cx="4.5" cy="18" r="1.2" fill="{color}" stroke="none"/>'
    ),
    "list_ordered": (
        '<line x1="10" y1="6" x2="20" y2="6"/>'
        '<line x1="10" y1="12" x2="20" y2="12"/>'
        '<line x1="10" y1="18" x2="20" y2="18"/>'
        '<path d="M4 5h1.5v4"/>'
        '<path d="M3.5 11.5a1.5 1.5 0 0 1 2.6 1c0 1-2.6 2-2.6 3h3"/>'
        '<path d="M3.5 17.5h2l-1 1.5a1.2 1.2 0 0 1 1 2h-2"/>'
    ),
    "check_square": (
        '<polyline points="9 11 12 14 20 6"/>'
        '<path d="M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/>'
    ),
    "quote": (
        '<path d="M10 8H6a2 2 0 0 0-2 2v3a2 2 0 0 0 2 2h3v2a3 3 0 0 1-3 3"/>'
        '<path d="M20 8h-4a2 2 0 0 0-2 2v3a2 2 0 0 0 2 2h3v2a3 3 0 0 1-3 3"/>'
    ),
    "code_block": (
        '<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
        '<polyline points="9 9 6 12 9 15"/>'
        '<polyline points="15 9 18 12 15 15"/>'
    ),
    "table": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<line x1="3" y1="10" x2="21" y2="10"/>'
        '<line x1="3" y1="15" x2="21" y2="15"/>'
        '<line x1="9.5" y1="4" x2="9.5" y2="20"/>'
        '<line x1="15" y1="4" x2="15" y2="20"/>'
    ),
    "minus": '<line x1="4" y1="12" x2="20" y2="12"/>',
    "link": (
        '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
        '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
    ),
    "image": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<circle cx="8.5" cy="9.5" r="1.5"/>'
        '<polyline points="21 16 15.5 10.5 6 20"/>'
    ),
    # Sidebar & Misc
    "toc": (
        '<line x1="4" y1="6" x2="20" y2="6"/>'
        '<line x1="7" y1="11" x2="19" y2="11"/>'
        '<line x1="10" y1="16" x2="19" y2="16"/>'
    ),
    "folder": (
        '<path d="M3 6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
    ),
    "folder_up": (
        '<path d="M3 6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
        '<polyline points="12 16 12 10"/>'
        '<polyline points="9 13 12 10 15 13"/>'
    ),
    "file_text": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<line x1="8" y1="13" x2="16" y2="13"/>'
        '<line x1="8" y1="17" x2="14" y2="17"/>'
    ),
    "refresh": (
        '<polyline points="23 4 23 10 17 10"/>'
        '<path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>'
    ),
    "plus": (
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
    ),
    "close": (
        '<line x1="18" y1="6" x2="6" y2="18"/>'
        '<line x1="6" y1="6" x2="18" y2="18"/>'
    ),
    "copy": (
        '<rect x="9" y="9" width="12" height="12" rx="2"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'
    ),
    "check": '<polyline points="20 6 9 17 4 12"/>',
    "star": (
        '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 '
        '5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>'
    ),
    "star_filled": (
        '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 '
        '5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" fill="{color}"/>'
    ),
    "computer": (
        '<rect x="2" y="3" width="20" height="14" rx="2"/>'
        '<line x1="8" y1="21" x2="16" y2="21"/>'
        '<line x1="12" y1="17" x2="12" y2="21"/>'
    ),
    "hard_drive": (
        '<line x1="22" y1="12" x2="2" y2="12"/>'
        '<path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>'
        '<circle cx="6.5" cy="16" r="1" fill="{color}" stroke="none"/>'
        '<circle cx="10.5" cy="16" r="1" fill="{color}" stroke="none"/>'
    ),
    "cloud": '<path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/>',
    "network": (
        '<circle cx="12" cy="12" r="10"/>'
        '<line x1="2" y1="12" x2="22" y2="12"/>'
        '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>'
    ),
    "link_scroll": (
        '<polyline points="7 8 12 3 17 8"/>'
        '<line x1="12" y1="3" x2="12" y2="10"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
        '<polyline points="7 16 12 21 17 16"/>'
        '<line x1="12" y1="21" x2="12" y2="14"/>'
    ),
    "palette": (
        '<circle cx="12" cy="12" r="9"/>'
        '<circle cx="9" cy="10" r="1.2" fill="{color}" stroke="none"/>'
        '<circle cx="14.5" cy="9.5" r="1.2" fill="{color}" stroke="none"/>'
        '<circle cx="15" cy="14.5" r="1.2" fill="{color}" stroke="none"/>'
        '<circle cx="9.5" cy="15" r="1.2" fill="{color}" stroke="none"/>'
    ),
    "tag_note": (
        '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/>'
        '<circle cx="7" cy="7" r="1.2" fill="{color}" stroke="none"/>'
    ),
    "file_md": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<polyline points="8 17 8 12 12 15.5 16 12 16 17"/>'
    ),
    "file_mdx": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<polyline points="10 12.5 7.5 15 10 17.5"/>'
        '<polyline points="14 12.5 16.5 15 14 17.5"/>'
    ),
    "file_pdf": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<rect x="7" y="12" width="10" height="5" rx="1" fill="{color}" fill-opacity="0.22"/>'
        '<line x1="9" y1="14.5" x2="15" y2="14.5"/>'
    ),
    "file_word": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<polyline points="7.5 12 9.5 17.5 12 13.5 14.5 17.5 16.5 12"/>'
    ),
    "file_code": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<polyline points="9.5 12.5 7 15 9.5 17.5"/>'
        '<polyline points="14.5 12.5 17 15 14.5 17.5"/>'
        '<line x1="12.8" y1="12" x2="11.2" y2="18"/>'
    ),
    "file_table": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<rect x="7.5" y="11.5" width="9" height="6.5" rx="0.8"/>'
        '<line x1="7.5" y1="14.75" x2="16.5" y2="14.75"/>'
        '<line x1="12" y1="11.5" x2="12" y2="18"/>'
    ),
    "file_sql": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<ellipse cx="12" cy="12.5" rx="4" ry="1.4"/>'
        '<path d="M8 12.5v4c0 .8 1.8 1.4 4 1.4s4-.6 4-1.4v-4"/>'
    ),
    "file_py": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<path d="M9 17.5v-5h2.4a1.6 1.6 0 0 1 0 3.2H9"/>'
        '<polyline points="13.5 13 15 15.3 16.5 13"/>'
        '<line x1="15" y1="15.3" x2="15" y2="17.5"/>'
    ),
    "compare": (
        '<rect x="2.5" y="4" width="7.5" height="16" rx="1.4"/>'
        '<rect x="14" y="4" width="7.5" height="16" rx="1.4"/>'
        '<polyline points="8.5 9.5 11.5 9.5"/>'
        '<polyline points="12.5 14.5 15.5 14.5"/>'
        '<line x1="4.5" y1="8.5" x2="7.5" y2="8.5"/>'
        '<line x1="16.5" y1="10.5" x2="19.5" y2="10.5"/>'
        '<line x1="4.5" y1="14.5" x2="7.5" y2="14.5"/>'
        '<line x1="16.5" y1="16" x2="19.5" y2="16"/>'
    ),
    "arrow_left": (
        '<line x1="19" y1="12" x2="5" y2="12"/>'
        '<polyline points="12 19 5 12 12 5"/>'
    ),
    "arrow_right": (
        '<line x1="5" y1="12" x2="19" y2="12"/>'
        '<polyline points="12 5 19 12 12 19"/>'
    ),
    "arrow_up": (
        '<line x1="12" y1="19" x2="12" y2="5"/>'
        '<polyline points="5 12 12 5 19 12"/>'
    ),
    "arrow_down": (
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<polyline points="19 12 12 19 5 12"/>'
    ),
    "swap": (
        '<polyline points="17 2 21 6 17 10"/>'
        '<path d="M3 6h18"/>'
        '<polyline points="7 22 3 18 7 14"/>'
        '<path d="M21 18H3"/>'
    ),
    "tag": (
        '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/>'
        '<circle cx="7" cy="7" r="1.4" fill="{color}" stroke="none"/>'
    ),
    "hash": (
        '<line x1="4" y1="9" x2="20" y2="9"/>'
        '<line x1="4" y1="15" x2="20" y2="15"/>'
        '<line x1="10" y1="3" x2="8" y2="21"/>'
        '<line x1="16" y1="3" x2="14" y2="21"/>'
    ),
    "file_bat": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<polyline points="7.5 13 10.5 15.2 7.5 17.5"/>'
        '<line x1="12" y1="17.5" x2="16.5" y2="17.5"/>'
    ),
    "file_json": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<path d="M10.2 11.5c-1 0-1.2.6-1.2 1.3v.9c0 .5-.4.9-.9.9.5 0 .9.4.9.9v.9c0 .7.2 1.3 1.2 1.3"/>'
        '<path d="M13.8 11.5c1 0 1.2.6 1.2 1.3v.9c0 .5.4.9.9.9-.5 0-.9.4-.9.9v.9c0 .7-.2 1.3-1.2 1.3"/>'
    ),
    "file_pptx": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<path d="M9.5 17.5v-5.5h3a1.8 1.8 0 0 1 0 3.6h-3"/>'
        '<line x1="8" y1="17.5" x2="11" y2="17.5"/>'
    ),
    "pointer": (
        '<path d="M5 3l14 9-6.2 1.8L10 20 5 3z"/>'
    ),
    "sticky_note": (
        '<path d="M4 4h16v11l-5 5H4V4z"/>'
        '<polyline points="15 20 15 15 20 15"/>'
        '<line x1="8" y1="9" x2="16" y2="9"/>'
        '<line x1="8" y1="13" x2="12" y2="13"/>'
    ),
    "text_box": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<line x1="8" y1="9" x2="16" y2="9"/>'
        '<line x1="12" y1="9" x2="12" y2="16"/>'
    ),
    "eraser": (
        '<path d="M7 21h13"/>'
        '<path d="M5.5 15.5l8.5-8.5a2.1 2.1 0 0 1 3 0l3 3a2.1 2.1 0 0 1 0 3L12.5 20.5H8L5.5 18a1.8 1.8 0 0 1 0-2.5z"/>'
    ),
    "rotate_cw": (
        '<polyline points="21 4 21 10 15 10"/>'
        '<path d="M19.5 14a8 8 0 1 1-2.2-7.8L21 10"/>'
    ),
    "rotate_ccw": (
        '<polyline points="3 4 3 10 9 10"/>'
        '<path d="M4.5 14a8 8 0 1 0 2.2-7.8L3 10"/>'
    ),
    "pages": (
        '<rect x="7" y="6" width="13" height="15" rx="1.8"/>'
        '<path d="M4 17V5a2 2 0 0 1 2-2h10"/>'
    ),
    "eyedropper": (
        '<path d="M14.5 5.5l4 4"/>'
        '<path d="M16 4l4 4-2.1 2.1-4-4L16 4z"/>'
        '<path d="M13.9 6.1L5.2 14.8 4 20l5.2-1.2 8.7-8.7"/>'
    ),
    "text_replace": (
        '<path d="M4 6h10"/>'
        '<path d="M9 6v12"/>'
        '<path d="M14.5 19.5l1.1-4.1 4.6-4.6a1.4 1.4 0 0 1 2 2l-4.6 4.6-3.1 2.1z"/>'
    ),
    "stamp": (
        '<path d="M5 20h14"/>'
        '<path d="M6 17h12v-2.2a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2V17z"/>'
        '<path d="M10.2 12.8l-.6-4.6a2.4 2.4 0 1 1 4.8 0l-.6 4.6"/>'
    ),
    "external_link": (
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
        '<polyline points="15 3 21 3 21 9"/>'
        '<line x1="10" y1="14" x2="21" y2="3"/>'
    ),
}

EXPLORER_COLOR_PRESETS: tuple[tuple[str, str], ...] = (
    ("빨강", "#EF4444"),
    ("주황", "#F97316"),
    ("노랑", "#EAB308"),
    ("초록", "#22C55E"),
    ("하늘", "#0EA5E9"),
    ("파랑", "#3B82F6"),
    ("보라", "#A855F7"),
    ("분홍", "#EC4899"),
)

_ICON_CACHE: dict[tuple[str, str, Optional[str], int], QIcon] = {}
_APP_ICON_CACHE: Optional[QIcon] = None


def _render_svg_pixmap(svg_markup: str, logical_size: int, scale: int = 2) -> QPixmap:
    px_size = max(16, logical_size * scale)
    renderer = QSvgRenderer(QByteArray(svg_markup.encode("utf-8")))
    img = QImage(px_size, px_size, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter)
    painter.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(float(scale))
    return pm


def _build_stroked_svg(body: str, color: str) -> str:
    resolved_body = body.replace("{color}", color)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f"{resolved_body}</svg>"
    )


def make_icon(
    name: str,
    color: str,
    active_color: Optional[str] = None,
    size: int = 18,
) -> QIcon:
    """Render a crisp 2x HiDPI QIcon from the built-in pure-SVG library."""
    key = (name, color, active_color, size)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    body = ICONS.get(name, ICONS["file_text"])
    icon = QIcon()
    normal_pm = _render_svg_pixmap(_build_stroked_svg(body, color), size, scale=2)
    icon.addPixmap(normal_pm, QIcon.Mode.Normal, QIcon.State.Off)
    if active_color:
        active_pm = _render_svg_pixmap(_build_stroked_svg(body, active_color), size, scale=2)
        icon.addPixmap(active_pm, QIcon.Mode.Normal, QIcon.State.On)
        icon.addPixmap(active_pm, QIcon.Mode.Active, QIcon.State.On)

    _ICON_CACHE[key] = icon
    return icon


def file_ext_icon_spec(path_or_ext: str | Path, is_dark: bool = False) -> tuple[str, str]:
    """Return (icon_name, hex_color) distinguishing supported file extensions."""
    raw = str(path_or_ext or "").strip().lower()
    if "." in raw:
        suffix = Path(raw).suffix.lower() or raw
    elif raw:
        suffix = f".{raw}"
    else:
        suffix = ".md"

    if suffix in (".md", ".markdown", ".mdown", ".mkd"):
        return "file_md", "#60A5FA" if is_dark else "#2563EB"
    if suffix == ".mdx":
        return "file_mdx", "#A78BFA" if is_dark else "#7C3AED"
    if suffix == ".txt":
        return "file_text", "#94A3B8" if is_dark else "#64748B"
    if suffix == ".pdf":
        return "file_pdf", "#F87171" if is_dark else "#DC2626"
    if suffix in (".docx", ".doc"):
        return "file_word", "#3B82F6" if is_dark else "#1D4ED8"
    if suffix in (".pptx", ".ppt"):
        return "file_pptx", "#FB923C" if is_dark else "#D24726"
    if suffix in (".html", ".htm"):
        return "file_code", "#FB923C" if is_dark else "#EA580C"
    if suffix in (".csv", ".tsv"):
        return "file_table", "#4ADE80" if is_dark else "#16A34A"
    if suffix == ".sql":
        return "file_sql", "#2DD4BF" if is_dark else "#0D9488"
    if suffix == ".py":
        return "file_py", "#FACC15" if is_dark else "#CA8A04"
    if suffix in (".bat", ".cmd"):
        return "file_bat", "#34D399" if is_dark else "#059669"
    if suffix == ".json":
        return "file_json", "#F59E0B" if is_dark else "#D97706"
    return "file_text", "#60A5FA" if is_dark else "#2563EB"


def make_file_ext_icon(
    path_or_ext: str | Path,
    is_dark: bool = False,
    custom_color: Optional[str] = None,
    size: int = 16,
) -> QIcon:
    """Build a crisp extension-distinct QIcon, tinted if user assigned a custom color."""
    icon_name, default_color = file_ext_icon_spec(path_or_ext, is_dark=is_dark)
    color = custom_color.strip() if isinstance(custom_color, str) and custom_color.strip() else default_color
    if not custom_color:
        return make_icon(icon_name, color, size=size)

    cache_key = (f"{icon_name}:tinted", color, None, size)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    tint_bg = (
        f'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" '
        f'fill="{color}" fill-opacity="0.24" stroke="none"/>'
    )
    body = tint_bg + ICONS.get(icon_name, ICONS["file_text"]).replace("{color}", color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.9" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )
    ico = QIcon(_render_svg_pixmap(svg, size, scale=2))
    _ICON_CACHE[cache_key] = ico
    return ico


def make_folder_icon(
    default_color: str,
    custom_color: Optional[str] = None,
    size: int = 16,
) -> QIcon:
    """Build a folder icon filled with a user-selected tint when custom_color is set."""
    if not isinstance(custom_color, str) or not custom_color.strip():
        return make_icon("folder", default_color, size=size)
    color = custom_color.strip()
    cache_key = ("folder:tinted", color, None, size)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="{color}" fill-opacity="0.30" stroke="{color}" stroke-width="2.0" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f'{ICONS["folder"]}</svg>'
    )
    ico = QIcon(_render_svg_pixmap(svg, size, scale=2))
    _ICON_CACHE[cache_key] = ico
    return ico


def make_color_swatch_icon(hex_color: Optional[str], size: int = 14) -> QIcon:
    """Render a circular color swatch QIcon (or neutral clear indicator when None)."""
    col = hex_color.strip() if isinstance(hex_color, str) and hex_color.strip() else "none"
    cache_key = ("swatch", col, None, size)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if col == "none":
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            'fill="none" stroke="#94A3B8" stroke-width="2" stroke-linecap="round">'
            '<circle cx="12" cy="12" r="8"/><line x1="6.5" y1="6.5" x2="17.5" y2="17.5"/></svg>'
        )
    else:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            f'<circle cx="12" cy="12" r="8.5" fill="{col}" stroke="#FFFFFF" stroke-width="1.5"/></svg>'
        )
    ico = QIcon(_render_svg_pixmap(svg, size, scale=2))
    _ICON_CACHE[cache_key] = ico
    return ico


def get_app_ico_path() -> Optional[Path]:
    """Return path to assets/maru_note.ico (or MSIX Assets/maru_note.ico) if present."""
    root = Path(__file__).resolve().parent.parent
    for folder in ("assets", "Assets"):
        ico = root / folder / "maru_note.ico"
        if ico.is_file():
            return ico
    return None


def make_app_icon() -> QIcon:
    """Return multi-resolution application window icon for Maru Note."""
    global _APP_ICON_CACHE
    if _APP_ICON_CACHE is not None:
        return _APP_ICON_CACHE
    ico_path = get_app_ico_path()
    if ico_path is not None:
        ico = QIcon(str(ico_path))
        if not ico.isNull() and ico.availableSizes():
            _APP_ICON_CACHE = ico
            return _APP_ICON_CACHE
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        pm = _render_svg_pixmap(APP_LOGO_SVG, sz, scale=1)
        pm.setDevicePixelRatio(1.0)
        icon.addPixmap(pm)
    _APP_ICON_CACHE = icon
    return icon


def set_windows_app_user_model_id(app_id: str = "MaruNote.MarkdownEditor") -> None:
    """Set explicit Windows AppUserModelID before QApplication unless MSIX package identity owns it."""
    if not sys.platform.startswith("win"):
        return
    try:
        from md_editor.updater import is_msix_package

        if is_msix_package():
            return
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def apply_windows_window_icon(widget, ico_path: Optional[Path] = None) -> None:
    """Explicitly apply 48px and 16px HICONs via Win32 WM_SETICON for crisp taskbar icons."""
    if not sys.platform.startswith("win"):
        return
    ico = Path(ico_path) if ico_path else get_app_ico_path()
    if ico is None or not ico.is_file():
        return
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(widget.winId())
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1

        hicon_big = user32.LoadImageW(None, str(ico), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        hicon_small = user32.LoadImageW(None, str(ico), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
        widget._win32_hicons = (hicon_big, hicon_small)
    except Exception:
        pass


def export_app_icons(assets_dir: str | Path) -> tuple[Path, Path]:
    """Write assets/maru_note.svg and multi-resolution Windows assets/maru_note.ico."""
    from PIL import Image

    out_dir = Path(assets_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = out_dir / "maru_note.svg"
    ico_path = out_dir / "maru_note.ico"

    svg_path.write_text(APP_LOGO_SVG, encoding="utf-8")

    renderer = QSvgRenderer(QByteArray(APP_LOGO_SVG.encode("utf-8")))
    sizes = [256, 128, 64, 48, 32, 24, 16]
    images: list[Image.Image] = []
    for sz in sizes:
        qimg = QImage(sz, sz, QImage.Format.Format_RGBA8888)
        qimg.fill(Qt.GlobalColor.transparent)
        p = QPainter(qimg)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(p)
        p.end()
        raw = bytes(qimg.bits())
        pil_img = Image.frombytes("RGBA", (sz, sz), raw)
        images.append(pil_img)

    images[0].save(
        ico_path,
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=images[1:],
        bitmap_format="bmp",
    )
    return svg_path, ico_path
