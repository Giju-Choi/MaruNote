"""SSD-backed temporary draft storage for Original-vs-Draft compare sessions."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from md_editor.doc_importer import read_text_with_meta, write_text_with_meta


def normalize_text(text: str) -> str:
    """Normalize line endings to LF while preserving every space and <br> token."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def text_sha256(text: str) -> str:
    """Compute SHA-256 hex digest of normalized text."""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def commit_text_atomic(
    target_path: Path,
    text: str,
    encoding: str = "utf-8",
    line_ending: str = "\n",
) -> None:
    """Atomically write final text to original file preserving BOM/encoding/EOL."""
    target = Path(target_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        write_text_with_meta(tmp_path, text, encoding=encoding, line_ending=line_ending)
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


@dataclass
class DraftRecord:
    """Metadata and buffered contents persisted for one Original-vs-Draft workflow."""

    original_path: Path
    draft_path: Path
    staged_path: Path
    meta_path: Path
    draft_text: str
    staged_left_text: Optional[str]
    original_sha256: str
    original_mtime_ns: int
    original_size: int
    encoding: str
    eol: str
    space_br_applied_count: int
    updated_at: str


class DraftStore:
    """Manages temporary draft files on local storage under ~/.maru_note/drafts/."""

    def __init__(self, drafts_dir: Path | str) -> None:
        self.drafts_dir = Path(drafts_dir)

    def _key_for(self, original_path: Path) -> str:
        resolved = Path(original_path).resolve()
        raw = str(resolved)
        if os.name == "nt":
            raw = raw.lower()
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def paths_for(self, original_path: Path) -> tuple[Path, Path, Path]:
        key = self._key_for(original_path)
        return (
            self.drafts_dir / f"{key}.draft",
            self.drafts_dir / f"{key}.staged.draft",
            self.drafts_dir / f"{key}.meta.json",
        )

    def save_draft(
        self,
        original_path: Path,
        draft_text: str,
        *,
        base_original_text: str,
        encoding: str = "utf-8",
        eol: str = "\n",
        staged_left_text: Optional[str] = None,
        space_br_applied_count: int = 0,
    ) -> DraftRecord:
        orig = Path(original_path).resolve()
        draft_path, staged_path, meta_path = self.paths_for(orig)
        norm_draft = normalize_text(draft_text)
        norm_base = normalize_text(base_original_text)

        _atomic_write_bytes(draft_path, norm_draft.encode("utf-8"))

        has_staged_left = False
        norm_staged: Optional[str] = None
        if staged_left_text is not None:
            cand = normalize_text(staged_left_text)
            if cand != norm_base:
                _atomic_write_bytes(staged_path, cand.encode("utf-8"))
                norm_staged = cand
                has_staged_left = True
        if not has_staged_left:
            try:
                if staged_path.exists():
                    staged_path.unlink()
            except OSError:
                pass

        mtime_ns = 0
        file_size = 0
        try:
            st = orig.stat()
            mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
            file_size = int(st.st_size)
        except OSError:
            pass

        orig_sha = text_sha256(norm_base)
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        meta = {
            "original_path": str(orig),
            "original_sha256": orig_sha,
            "original_mtime_ns": mtime_ns,
            "original_size": file_size,
            "encoding": (encoding or "utf-8").lower(),
            "eol": "\r\n" if eol == "\r\n" else "\n",
            "has_staged_left": has_staged_left,
            "space_br_applied_count": int(space_br_applied_count),
            "updated_at": now_iso,
        }
        _atomic_write_bytes(
            meta_path, json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
        )
        return DraftRecord(
            original_path=orig,
            draft_path=draft_path,
            staged_path=staged_path,
            meta_path=meta_path,
            draft_text=norm_draft,
            staged_left_text=norm_staged,
            original_sha256=orig_sha,
            original_mtime_ns=mtime_ns,
            original_size=file_size,
            encoding=meta["encoding"],
            eol=meta["eol"],
            space_br_applied_count=meta["space_br_applied_count"],
            updated_at=now_iso,
        )

    def load_draft(self, original_path: Path) -> Optional[DraftRecord]:
        orig = Path(original_path).resolve()
        draft_path, staged_path, meta_path = self.paths_for(orig)
        return self._load_from_paths(orig, draft_path, staged_path, meta_path)

    def _load_from_paths(
        self,
        expected_original: Optional[Path],
        draft_path: Path,
        staged_path: Path,
        meta_path: Path,
    ) -> Optional[DraftRecord]:
        if not meta_path.exists() or not draft_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            draft_text = draft_path.read_text(encoding="utf-8")
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        if not isinstance(meta, dict):
            return None

        orig_str = meta.get("original_path")
        orig = Path(orig_str) if isinstance(orig_str, str) and orig_str else expected_original
        if orig is None:
            return None

        staged_left: Optional[str] = None
        if meta.get("has_staged_left") and staged_path.exists():
            try:
                staged_left = staged_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                staged_left = None

        return DraftRecord(
            original_path=orig,
            draft_path=draft_path,
            staged_path=staged_path,
            meta_path=meta_path,
            draft_text=draft_text,
            staged_left_text=staged_left,
            original_sha256=str(meta.get("original_sha256") or ""),
            original_mtime_ns=int(meta.get("original_mtime_ns", 0) or 0),
            original_size=int(meta.get("original_size", 0) or 0),
            encoding=str(meta.get("encoding") or "utf-8").lower(),
            eol="\r\n" if meta.get("eol") == "\r\n" else "\n",
            space_br_applied_count=int(meta.get("space_br_applied_count", 0) or 0),
            updated_at=str(meta.get("updated_at") or ""),
        )

    def has_draft(self, original_path: Path) -> bool:
        draft_path, _staged_path, meta_path = self.paths_for(original_path)
        return meta_path.exists() and draft_path.exists()

    def delete_draft(self, original_path: Path) -> None:
        draft_path, staged_path, meta_path = self.paths_for(original_path)
        for p in (draft_path, staged_path, meta_path):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass

    def list_drafts(self) -> list[DraftRecord]:
        if not self.drafts_dir.is_dir():
            return []
        records: list[DraftRecord] = []
        for meta_path in sorted(self.drafts_dir.glob("*.meta.json")):
            key = meta_path.name[: -len(".meta.json")]
            rec = self._load_from_paths(
                None,
                self.drafts_dir / f"{key}.draft",
                self.drafts_dir / f"{key}.staged.draft",
                meta_path,
            )
            if rec is not None:
                records.append(rec)
        return records

    @staticmethod
    def is_original_modified_on_disk(original_path: Path, base_original_sha256: str) -> bool:
        orig = Path(original_path)
        if not orig.exists():
            return True
        try:
            disk_text, _enc, _eol = read_text_with_meta(orig)
        except OSError:
            return True
        return text_sha256(disk_text) != (base_original_sha256 or "")
