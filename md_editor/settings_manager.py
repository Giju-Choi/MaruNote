"""Persistent settings and recent-files management for MD Note."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Optional

from md_editor.themes import resolve_default_fonts

DEFAULT_SETTINGS_DIR = Path.home() / ".maru_note"
DEFAULT_SETTINGS_FILE = DEFAULT_SETTINGS_DIR / "settings.json"
LEGACY_SETTINGS_FILE = Path.home() / ".md_viewer_editor" / "settings.json"
MAX_RECENT_FILES = 15
MAX_FAVORITES = 50
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

VALID_THEMES = ("light", "sepia", "dark")
VALID_CONTENT_WIDTHS = ("comfortable", "wide", "full")
VALID_SIDEBAR_TABS = ("toc", "folder", "tags")


def _norm_path_key(path: str | Path) -> str:
    """Normalize a file or folder path consistently for settings lookup."""
    try:
        return str(Path(path).resolve())
    except OSError:
        return str(Path(path))


def _default_settings() -> dict[str, Any]:
    ui_font, code_font = resolve_default_fonts()
    return {
        "theme": "light",
        "font_family": ui_font,
        "code_font_family": code_font,
        "font_size": 14,
        "line_height": 1.65,
        "zoom_percent": 100,
        "content_width": "comfortable",
        "show_toc": True,
        "auto_markdown": True,
        "auto_save": False,
        "restore_session": True,
        "check_updates_on_startup": True,
        "split_scroll_sync": False,
        "sidebar_tab": "toc",
        "last_folder": "",
        "recent_files": [],
        "favorites": [],
        "explorer_meta": {},
        "window_geometry": None,
    }


class SettingsManager:
    """Manages user preferences, recent files, and tab session state in JSON files."""

    def __init__(self, settings_path: Optional[Path | str] = None) -> None:
        self._is_default_location = settings_path is None
        self.settings_path = Path(settings_path) if settings_path else DEFAULT_SETTINGS_FILE
        self.session_path = self.settings_path.parent / "session.json"
        self._data: dict[str, Any] = _default_settings()
        self.load()

    def load(self) -> dict[str, Any]:
        """Load settings from disk, migrating legacy settings when appropriate."""
        defaults = _default_settings()
        source_path = self.settings_path
        if not source_path.exists():
            if self._is_default_location and LEGACY_SETTINGS_FILE.exists():
                source_path = LEGACY_SETTINGS_FILE
            else:
                self._data = defaults
                return self.as_dict()

        try:
            raw = json.loads(source_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._data = defaults
            return self.as_dict()

        if not isinstance(raw, dict):
            self._data = defaults
            return self.as_dict()

        merged = copy.deepcopy(defaults)
        for key, value in raw.items():
            if key in merged:
                merged[key] = value

        self._data = self._sanitize(merged)
        return self.as_dict()

    def _sanitize(self, data: dict[str, Any]) -> dict[str, Any]:
        defaults = _default_settings()

        if data.get("theme") not in VALID_THEMES:
            data["theme"] = defaults["theme"]

        if not isinstance(data.get("font_family"), str) or not data["font_family"].strip():
            data["font_family"] = defaults["font_family"]

        if not isinstance(data.get("code_font_family"), str) or not data["code_font_family"].strip():
            data["code_font_family"] = defaults["code_font_family"]

        try:
            font_size = int(data.get("font_size", defaults["font_size"]))
        except (TypeError, ValueError):
            font_size = defaults["font_size"]
        data["font_size"] = max(10, min(26, font_size))

        try:
            line_height = float(data.get("line_height", defaults["line_height"]))
        except (TypeError, ValueError):
            line_height = defaults["line_height"]
        data["line_height"] = round(max(1.2, min(2.2, line_height)), 2)

        try:
            zoom_percent = int(data.get("zoom_percent", defaults["zoom_percent"]))
        except (TypeError, ValueError):
            zoom_percent = defaults["zoom_percent"]
        data["zoom_percent"] = max(50, min(250, zoom_percent))

        if data.get("content_width") not in VALID_CONTENT_WIDTHS:
            data["content_width"] = defaults["content_width"]

        data["show_toc"] = bool(data.get("show_toc", defaults["show_toc"]))
        data["auto_markdown"] = bool(data.get("auto_markdown", defaults["auto_markdown"]))
        data["auto_save"] = bool(data.get("auto_save", defaults["auto_save"]))
        data["restore_session"] = bool(data.get("restore_session", defaults["restore_session"]))
        data["check_updates_on_startup"] = bool(
            data.get("check_updates_on_startup", defaults["check_updates_on_startup"])
        )
        data["split_scroll_sync"] = bool(data.get("split_scroll_sync", defaults["split_scroll_sync"]))

        if data.get("sidebar_tab") not in VALID_SIDEBAR_TABS:
            data["sidebar_tab"] = defaults["sidebar_tab"]

        last_folder = data.get("last_folder", "")
        data["last_folder"] = str(last_folder) if isinstance(last_folder, str) else ""

        recent = data.get("recent_files", [])
        if isinstance(recent, list):
            seen: set[str] = set()
            cleaned: list[str] = []
            for item in recent:
                if isinstance(item, str) and item.strip():
                    norm = str(Path(item))
                    if norm not in seen:
                        seen.add(norm)
                        cleaned.append(norm)
            data["recent_files"] = cleaned[:MAX_RECENT_FILES]
        else:
            data["recent_files"] = []

        raw_favs = data.get("favorites", [])
        if isinstance(raw_favs, list):
            seen_favs: set[str] = set()
            cleaned_favs: list[str] = []
            for item in raw_favs:
                if isinstance(item, str) and item.strip():
                    norm = _norm_path_key(item)
                    if norm not in seen_favs:
                        seen_favs.add(norm)
                        cleaned_favs.append(norm)
            data["favorites"] = cleaned_favs[:MAX_FAVORITES]
        else:
            data["favorites"] = []

        raw_meta = data.get("explorer_meta", {})
        cleaned_meta: dict[str, dict[str, str]] = {}
        if isinstance(raw_meta, dict):
            for k, v in raw_meta.items():
                if not isinstance(k, str) or not k.strip() or not isinstance(v, dict):
                    continue
                norm_k = _norm_path_key(k)
                entry: dict[str, str] = {}
                raw_col = v.get("color")
                if isinstance(raw_col, str) and _HEX_COLOR_RE.match(raw_col.strip()):
                    entry["color"] = raw_col.strip().upper()
                raw_rem = v.get("remark")
                if isinstance(raw_rem, str) and raw_rem.strip():
                    entry["remark"] = raw_rem.strip()[:80]
                if entry:
                    cleaned_meta[norm_k] = entry
        data["explorer_meta"] = cleaned_meta

        geom = data.get("window_geometry")
        if isinstance(geom, (list, tuple)) and len(geom) == 2:
            try:
                w, h = int(geom[0]), int(geom[1])
                data["window_geometry"] = [max(640, w), max(480, h)]
            except (TypeError, ValueError):
                data["window_geometry"] = None
        else:
            data["window_geometry"] = None

        return data

    def save(self) -> None:
        """Persist current settings to disk."""
        self._data = self._sanitize(self._data)
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any, auto_save: bool = True) -> None:
        self._data[key] = value
        self._data = self._sanitize(self._data)
        if auto_save:
            self.save()

    def update(self, values: dict[str, Any], auto_save: bool = True) -> None:
        self._data.update(values)
        self._data = self._sanitize(self._data)
        if auto_save:
            self.save()

    def add_recent_file(self, file_path: str | Path, auto_save: bool = True) -> None:
        """Insert a file path at the front of the recent files list."""
        resolved = str(Path(file_path).resolve())
        recent = [p for p in self._data.get("recent_files", []) if p != resolved]
        recent.insert(0, resolved)
        self._data["recent_files"] = recent[:MAX_RECENT_FILES]
        if auto_save:
            self.save()

    def remove_recent_file(self, file_path: str | Path, auto_save: bool = True) -> None:
        target = str(Path(file_path).resolve())
        raw = str(file_path)
        self._data["recent_files"] = [
            p for p in self._data.get("recent_files", []) if p not in (target, raw)
        ]
        if auto_save:
            self.save()

    def clear_recent_files(self, auto_save: bool = True) -> None:
        self._data["recent_files"] = []
        if auto_save:
            self.save()

    def get_recent_files(self, existing_only: bool = False) -> list[str]:
        files = list(self._data.get("recent_files", []))
        if existing_only:
            files = [p for p in files if Path(p).exists()]
        return files

    # ------------------------------------------------------------------
    # Favorites & Explorer Metadata (Colors / Remarks)
    # ------------------------------------------------------------------

    def get_favorites(self) -> list[str]:
        return list(self._data.get("favorites", []))

    def is_favorite(self, path: str | Path) -> bool:
        key = _norm_path_key(path)
        return key in self._data.get("favorites", [])

    def toggle_favorite(self, path: str | Path, auto_save: bool = True) -> bool:
        """Add or remove a file/folder favorite; returns True if added."""
        key = _norm_path_key(path)
        favs = list(self._data.get("favorites", []))
        if key in favs:
            favs = [f for f in favs if f != key]
            added = False
        else:
            favs.insert(0, key)
            favs = favs[:MAX_FAVORITES]
            added = True
        self._data["favorites"] = favs
        if auto_save:
            self.save()
        return added

    def remove_favorite(self, path: str | Path, auto_save: bool = True) -> None:
        key = _norm_path_key(path)
        raw = str(path)
        self._data["favorites"] = [
            f for f in self._data.get("favorites", []) if f not in (key, raw)
        ]
        if auto_save:
            self.save()

    def get_explorer_meta(self, path: str | Path) -> dict[str, str]:
        key = _norm_path_key(path)
        meta_map = self._data.get("explorer_meta", {})
        entry = meta_map.get(key)
        return dict(entry) if isinstance(entry, dict) else {}

    def set_explorer_color(
        self, path: str | Path, color: Optional[str], auto_save: bool = True
    ) -> None:
        key = _norm_path_key(path)
        meta_map = dict(self._data.get("explorer_meta", {}))
        entry = dict(meta_map.get(key, {}))
        if isinstance(color, str) and _HEX_COLOR_RE.match(color.strip()):
            entry["color"] = color.strip().upper()
        else:
            entry.pop("color", None)
        if entry:
            meta_map[key] = entry
        else:
            meta_map.pop(key, None)
        self._data["explorer_meta"] = meta_map
        if auto_save:
            self.save()

    def set_explorer_remark(
        self, path: str | Path, remark: str, auto_save: bool = True
    ) -> None:
        key = _norm_path_key(path)
        meta_map = dict(self._data.get("explorer_meta", {}))
        entry = dict(meta_map.get(key, {}))
        cleaned = (remark or "").strip()[:80]
        if cleaned:
            entry["remark"] = cleaned
        else:
            entry.pop("remark", None)
        if entry:
            meta_map[key] = entry
        else:
            meta_map.pop(key, None)
        self._data["explorer_meta"] = meta_map
        if auto_save:
            self.save()

    # ------------------------------------------------------------------
    # Tab Session Persistence
    # ------------------------------------------------------------------

    def save_session(self, session_data: dict[str, Any]) -> None:
        """Persist open tabs and unsaved drafts to session.json."""
        tabs = session_data.get("tabs", [])
        if not isinstance(tabs, list):
            tabs = []
        sanitized_tabs: list[dict[str, Any]] = []
        for entry in tabs:
            if not isinstance(entry, dict):
                continue
            if entry.get("kind") == "compare":
                sanitized_tabs.append(
                    {
                        "kind": "compare",
                        "draft_review_mode": bool(entry.get("draft_review_mode", False)),
                        "left_path": entry.get("left_path") or None,
                        "right_path": entry.get("right_path") or None,
                        "left_label": str(entry.get("left_label") or ""),
                        "right_label": str(entry.get("right_label") or ""),
                        "left_read_only": bool(entry.get("left_read_only", False)),
                        "right_read_only": bool(entry.get("right_read_only", False)),
                        "ignore_whitespace": bool(entry.get("ignore_whitespace", False)),
                        "left_draft": entry.get("left_draft"),
                        "right_draft": entry.get("right_draft"),
                        "left_dirty": bool(entry.get("left_dirty", False)),
                        "right_dirty": bool(entry.get("right_dirty", False)),
                    }
                )
                continue
            if entry.get("kind") == "pdf":
                try:
                    cur_pg = max(0, int(entry.get("current_page", 0) or 0))
                except (TypeError, ValueError):
                    cur_pg = 0
                sanitized_tabs.append(
                    {
                        "kind": "pdf",
                        "file_path": entry.get("file_path") or None,
                        "current_page": cur_pg,
                        "is_preview": bool(entry.get("is_preview", False)),
                    }
                )
                continue
            mode = entry.get("mode", "wysiwyg")
            if mode not in ("wysiwyg", "raw", "split", "read"):
                mode = "wysiwyg"
            sanitized_tabs.append(
                {
                    "file_path": entry.get("file_path") or None,
                    "display_name_override": entry.get("display_name_override") or None,
                    "suggested_save_path": entry.get("suggested_save_path") or None,
                    "mode": mode,
                    "is_dirty": bool(entry.get("is_dirty", False)),
                    "is_sample": bool(entry.get("is_sample", False)),
                    "is_preview": bool(entry.get("is_preview", False)),
                    "draft_content": entry.get("draft_content"),
                }
            )
        active_index = int(session_data.get("active_index", 0) or 0)
        if sanitized_tabs:
            active_index = max(0, min(len(sanitized_tabs) - 1, active_index))
        else:
            active_index = 0

        payload = {"active_index": active_index, "tabs": sanitized_tabs}
        try:
            self.session_path.parent.mkdir(parents=True, exist_ok=True)
            self.session_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def load_session(self) -> dict[str, Any]:
        """Load persisted tab session from session.json, or return empty structure."""
        empty: dict[str, Any] = {"active_index": 0, "tabs": []}
        if not self.session_path.exists():
            return empty
        try:
            raw = json.loads(self.session_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return empty
        if not isinstance(raw, dict):
            return empty
        tabs = raw.get("tabs")
        if not isinstance(tabs, list):
            return empty
        valid_tabs = [t for t in tabs if isinstance(t, dict)]
        if not valid_tabs:
            return empty
        try:
            active_idx = int(raw.get("active_index", 0))
        except (TypeError, ValueError):
            active_idx = 0
        active_idx = max(0, min(len(valid_tabs) - 1, active_idx))
        return {"active_index": active_idx, "tabs": valid_tabs}

    def clear_session(self) -> None:
        """Delete stored session file if it exists."""
        try:
            if self.session_path.exists():
                self.session_path.unlink()
        except OSError:
            pass
