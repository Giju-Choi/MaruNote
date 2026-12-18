"""GitHub Releases update checker and installer downloader for Maru Note."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote, unquote

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from md_editor import __github_repo__, __version__


def is_msix_package() -> bool:
    """Return True when running inside a Windows MSIX/Store package (or forced via env)."""
    env_override = os.environ.get("MARU_NOTE_STORE_MODE", "").strip().lower()
    if env_override in {"1", "true", "yes", "on"}:
        return True
    if env_override in {"0", "false", "no", "off"}:
        return False
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        func = getattr(kernel32, "GetCurrentPackageFullName", None)
        if func is None:
            return False
        func.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        func.restype = ctypes.c_int32
        length = ctypes.c_uint32(0)
        rc = func(ctypes.byref(length), None)
        return rc in (0, 122)
    except Exception:
        return False


def version_to_msix_quad(version_str: str) -> str:
    """Convert an app version like '1.01' or '1.2.3' into a 4-part Store MSIX version ending in .0."""
    cleaned = version_str.strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:].strip()
    if not cleaned or not re.fullmatch(r"\d+(?:\.\d+)*", cleaned):
        raise ValueError(f"Invalid version string for MSIX conversion: {version_str!r}")
    parts = cleaned.split(".")
    if len(parts) == 1:
        major, minor, patch = int(parts[0]), 0, 0
    elif len(parts) == 2:
        major = int(parts[0])
        frac = parts[1]
        if len(frac) == 1:
            minor, patch = int(frac), 0
        else:
            minor, patch = int(frac[0]), int(frac[1:])
    else:
        major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])
    for part in (major, minor, patch):
        if part < 0 or part > 65535:
            raise ValueError(f"MSIX version component out of 0..65535 range: {version_str!r}")
    return f"{major}.{minor}.{patch}.0"


class UpdateCheckError(RuntimeError):
    """Raised when checking or downloading a release update fails."""


class UpdateDownloadCancelled(RuntimeError):
    """Raised internally when the user cancels a release asset download."""


@dataclass(frozen=True)
class ReleaseInfo:
    tag_name: str
    version: str
    name: str
    body: str
    html_url: str
    published_at: str
    is_prerelease: bool
    asset_name: str
    asset_url: str
    asset_size: int


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse version text like 'v0.91', '1.01', '1.1', '0.9.0-beta' into a comparable tuple."""
    raw = (version_str or "").strip()
    if raw.lower().startswith("v"):
        raw = raw[1:].strip()
    core = re.split(r"[-+]", raw, maxsplit=1)[0]
    parts = re.findall(r"\d+", core)
    if not parts:
        return (0,)
    if len(parts) == 2:
        major = int(parts[0])
        frac = parts[1]
        if len(frac) == 1:
            return (major, int(frac) * 10)
        if len(frac) == 2:
            return (major, int(frac))
        return (major, int(frac[:2]), int(frac[2:]))
    return tuple(int(part) for part in parts)


def is_newer_version(current: str, candidate: str) -> bool:
    """Return True when candidate semantic/decimal tuple is strictly greater than current."""
    cur_t = parse_version(current)
    cand_t = parse_version(candidate)
    width = max(len(cur_t), len(cand_t))
    cur_padded = cur_t + (0,) * (width - len(cur_t))
    cand_padded = cand_t + (0,) * (width - len(cand_t))
    return cand_padded > cur_padded


def format_file_size(size_bytes: int) -> str:
    """Format byte size concisely in B, KB, or MB."""
    if size_bytes <= 0:
        return ""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def pick_installer_asset(assets: list[dict]) -> tuple[str, str, int]:
    """Pick preferred installer (Update .exe -> Setup .exe -> .exe -> .zip) from GitHub release assets."""
    valid: list[tuple[str, str, int]] = []
    for item in assets or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("browser_download_url") or "").strip()
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if name and url:
            valid.append((name, url, max(0, size)))

    for name, url, size in valid:
        low = name.lower()
        if low.endswith(".exe") and "update" in low:
            return name, url, size
    for name, url, size in valid:
        low = name.lower()
        if low.endswith(".exe") and "setup" in low:
            return name, url, size
    for name, url, size in valid:
        low = name.lower()
        if low.endswith(".exe") and "marunote" in low:
            return name, url, size
    for name, url, size in valid:
        if name.lower().endswith(".exe"):
            return name, url, size
    for name, url, size in valid:
        if name.lower().endswith(".zip"):
            return name, url, size
    return "", "", 0


def parse_release_payload(payload: dict) -> ReleaseInfo:
    """Convert a GitHub Release API JSON object into a ReleaseInfo record."""
    tag = str(payload.get("tag_name") or "").strip()
    clean_ver = tag[1:].strip() if tag.lower().startswith("v") else tag
    if not clean_ver:
        clean_ver = str(payload.get("name") or "").strip()
    asset_name, asset_url, asset_size = pick_installer_asset(payload.get("assets") or [])
    return ReleaseInfo(
        tag_name=tag or clean_ver,
        version=clean_ver or "0.0",
        name=str(payload.get("name") or tag or f"v{clean_ver}").strip(),
        body=str(payload.get("body") or "").strip(),
        html_url=str(payload.get("html_url") or f"https://github.com/{__github_repo__}/releases").strip(),
        published_at=str(payload.get("published_at") or "").strip(),
        is_prerelease=bool(payload.get("prerelease", False)),
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
    )


def _github_get_json(url: str, timeout: float = 10.0):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"MaruNote/{__version__}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _fetch_latest_release_via_web(
    repo: str = __github_repo__, timeout: float = 10.0
) -> Optional[ReleaseInfo]:
    """Fallback to GitHub Releases web pages when REST API quota (HTTP 403) is exhausted."""
    latest_web_url = f"https://github.com/{repo}/releases/latest"
    req = urllib.request.Request(latest_web_url, headers={"User-Agent": f"MaruNote/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl() if hasattr(resp, "geturl") else ""

    if "/releases/tag/" not in final_url:
        return None

    tag = unquote(
        final_url.rsplit("/releases/tag/", 1)[1].split("?", 1)[0].split("#", 1)[0].strip("/")
    )
    if not tag:
        return None

    clean_ver = tag[1:].strip() if tag.lower().startswith("v") else tag
    assets: list[dict] = []
    expanded_url = f"https://github.com/{repo}/releases/expanded_assets/{quote(tag, safe='')}"
    try:
        exp_req = urllib.request.Request(
            expanded_url, headers={"User-Agent": f"MaruNote/{__version__}"}
        )
        with urllib.request.urlopen(exp_req, timeout=timeout) as exp_resp:
            html_text = exp_resp.read().decode("utf-8", errors="replace")
        for href in re.findall(r'href="(/[^"]+/releases/download/[^"]+)"', html_text):
            fname = unquote(href.rsplit("/", 1)[-1])
            assets.append(
                {
                    "name": fname,
                    "browser_download_url": f"https://github.com{href}",
                    "size": 0,
                }
            )
    except Exception:
        assets = []

    asset_name, asset_url, asset_size = pick_installer_asset(assets)
    return ReleaseInfo(
        tag_name=tag,
        version=clean_ver or "0.0",
        name=f"Maru Note {tag}",
        body="",
        html_url=final_url,
        published_at="",
        is_prerelease=False,
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
    )


def fetch_latest_release(
    repo: str = __github_repo__, timeout: float = 10.0
) -> Optional[ReleaseInfo]:
    """Query GitHub Releases for latest release, falling back to non-draft pre-releases."""
    latest_url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        payload = _github_get_json(latest_url, timeout=timeout)
        if isinstance(payload, dict):
            return parse_release_payload(payload)
        return None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            # Fallback to list of releases in case only pre-releases exist or no releases yet
            list_url = f"https://api.github.com/repos/{repo}/releases?per_page=10"
            try:
                items = _github_get_json(list_url, timeout=timeout)
            except urllib.error.HTTPError as exc2:
                if exc2.code == 404:
                    return None
                if exc2.code == 403:
                    try:
                        return _fetch_latest_release_via_web(repo=repo, timeout=timeout)
                    except Exception:
                        pass
                    raise UpdateCheckError(
                        "GitHub API 요청 한도를 초과했습니다. 잠시 후 다시 시도하거나 브라우저에서 확인해 주세요."
                    ) from exc2
                raise UpdateCheckError(f"GitHub 서버 오류 (HTTP {exc2.code})") from exc2
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc2:
                raise UpdateCheckError(
                    "인터넷에 연결되어 있지 않거나 GitHub 서버에 접속할 수 없습니다."
                ) from exc2

            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and not item.get("draft", False):
                        return parse_release_payload(item)
            return None

        if exc.code == 403:
            try:
                return _fetch_latest_release_via_web(repo=repo, timeout=timeout)
            except Exception:
                pass
            raise UpdateCheckError(
                "GitHub API 요청 한도를 초과했습니다. 잠시 후 다시 시도하거나 브라우저에서 확인해 주세요."
            ) from exc
        raise UpdateCheckError(f"GitHub 서버 오류 (HTTP {exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise UpdateCheckError(
            "인터넷에 연결되어 있지 않거나 GitHub 서버에 접속할 수 없습니다."
        ) from exc


def download_release_asset(
    url: str,
    dest_path: str | Path,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout: float = 20.0,
) -> Path:
    """Download a release installer/archive with progress and atomic rename."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_suffix(dest.suffix + ".part")
    if part_path.exists():
        try:
            part_path.unlink()
        except OSError:
            pass

    req = urllib.request.Request(url, headers={"User-Agent": f"MaruNote/{__version__}"})
    received = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0

            with open(part_path, "wb") as fh:
                while True:
                    if cancel_check and cancel_check():
                        raise UpdateDownloadCancelled("다운로드가 취소되었습니다.")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    received += len(chunk)
                    if progress_cb:
                        progress_cb(received, total)
        os.replace(part_path, dest)
        return dest
    except UpdateDownloadCancelled:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise UpdateCheckError(f"업데이트 파일 다운로드에 실패했습니다: {exc}") from exc


def launch_installer_file(installer_path: str | Path) -> bool:
    """Launch the downloaded installer or open it via OS handler."""
    p = Path(installer_path)
    if not p.exists():
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
            return True
    except Exception:
        pass
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


class UpdateCheckWorker(QThread):
    """Background thread querying GitHub Releases without blocking UI."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, repo: str = __github_repo__, timeout: float = 10.0, parent=None) -> None:
        super().__init__(parent)
        self.repo = repo
        self.timeout = timeout

    def run(self) -> None:
        try:
            info = fetch_latest_release(repo=self.repo, timeout=self.timeout)
            self.finished_ok.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDownloadWorker(QThread):
    """Background thread downloading a release installer asset."""

    progress = Signal(int, int)
    finished_ok = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, url: str, dest_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.url = url
        self.dest_path = Path(dest_path)
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def run(self) -> None:
        try:
            out = download_release_asset(
                url=self.url,
                dest_path=self.dest_path,
                progress_cb=lambda rec, tot: self.progress.emit(rec, tot),
                cancel_check=lambda: self._cancel_requested,
            )
            self.finished_ok.emit(str(out))
        except UpdateDownloadCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))
