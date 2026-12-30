"""Read-only Office document (.docx/.doc/.pptx/.ppt) to PDF converter & cache.

Converts Office files via local MS Office COM automation (Word/PowerPoint on Windows)
or LibreOffice headless mode, caching rendered PDFs keyed by resolved path, mtime, and size.
"""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

OFFICE_WORD_EXTENSIONS = {".docx", ".doc"}
OFFICE_PPT_EXTENSIONS = {".pptx", ".ppt"}
OFFICE_VIEWER_EXTENSIONS = OFFICE_WORD_EXTENSIONS | OFFICE_PPT_EXTENSIONS

_ENGINE_LABELS = {
    "ms_office": "MS Office",
    "libreoffice": "LibreOffice",
}
_ENGINE_SUFFIXES = {
    "ms_office": "ms",
    "libreoffice": "lo",
}
_MAX_CACHE_FILES = 40
_MAX_CACHE_BYTES = 150 * 1024 * 1024
_MIN_VALID_PDF_BYTES = 100


class OfficePdfConversionError(RuntimeError):
    """Raised when an Office document cannot be converted to PDF."""


@dataclass(frozen=True)
class OfficePdfResult:
    pdf_path: Path
    engine: str
    engine_label: str
    from_cache: bool


def office_cache_dir() -> Path:
    """Return the cache directory for rendered Office PDFs."""
    override = os.environ.get("MARU_NOTE_OFFICE_CACHE_DIR", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".maru_note" / "office_pdf_cache"


def is_office_pdf_disabled() -> bool:
    """Return True when Office-to-PDF viewing is explicitly disabled via env var."""
    val = os.environ.get("MARU_NOTE_DISABLE_OFFICE_PDF", "").strip().lower()
    return val in ("1", "true", "yes")


def has_ms_office_com(suffix: str) -> bool:
    """Check via Windows registry whether Word/PowerPoint COM automation is installed."""
    if not sys.platform.startswith("win"):
        return False
    ext = (suffix or "").lower()
    if ext in OFFICE_WORD_EXTENSIONS:
        subkey = r"Word.Application\CLSID"
    elif ext in OFFICE_PPT_EXTENSIONS:
        subkey = r"PowerPoint.Application\CLSID"
    else:
        return False
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, subkey):
            return True
    except OSError:
        return False
    except Exception:
        return False


def find_libreoffice_executable() -> Optional[Path]:
    """Locate a local LibreOffice soffice executable if installed."""
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            candidate = Path(found)
            if candidate.is_file():
                return candidate

    extra_candidates: list[Path] = []
    if sys.platform.startswith("win"):
        for env_key in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            base = os.environ.get(env_key, "").strip()
            if base:
                extra_candidates.append(Path(base) / "LibreOffice" / "program" / "soffice.exe")
        extra_candidates.extend(
            [
                Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
                Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
            ]
        )
    elif sys.platform == "darwin":
        extra_candidates.append(Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"))

    for cand in extra_candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def detect_office_pdf_backend(suffix: str) -> Optional[str]:
    """Return 'ms_office', 'libreoffice', or None if conversion is unavailable/disabled."""
    ext = (suffix or "").lower()
    if ext not in OFFICE_VIEWER_EXTENSIONS:
        return None
    if is_office_pdf_disabled():
        return None
    if has_ms_office_com(ext):
        return "ms_office"
    if find_libreoffice_executable() is not None:
        return "libreoffice"
    return None


def office_cache_key(source_path: Path) -> str:
    """Compute a deterministic cache key from resolved path, mtime_ns, and size."""
    resolved = Path(source_path).resolve()
    st = resolved.stat()
    raw = f"{resolved}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8", errors="surrogateescape")
    return hashlib.sha256(raw).hexdigest()[:24]


def lookup_cached_office_pdf(
    source_path: str | Path,
    cache_dir: Optional[Path] = None,
) -> Optional[OfficePdfResult]:
    """Return a valid cached OfficePdfResult if present for the source file's current signature."""
    src = Path(source_path).resolve()
    ext = src.suffix.lower()
    if ext not in OFFICE_VIEWER_EXTENSIONS or not src.is_file():
        return None
    cdir = Path(cache_dir) if cache_dir is not None else office_cache_dir()
    try:
        key = office_cache_key(src)
    except OSError:
        return None

    for engine, tag in (("ms_office", "ms"), ("libreoffice", "lo")):
        pdf_path = cdir / f"{key}__{tag}.pdf"
        try:
            if pdf_path.is_file() and pdf_path.stat().st_size > _MIN_VALID_PDF_BYTES:
                return OfficePdfResult(
                    pdf_path=pdf_path,
                    engine=engine,
                    engine_label=_ENGINE_LABELS[engine],
                    from_cache=True,
                )
        except OSError:
            continue
    return None


def _ps_single_quote(value: str) -> str:
    return value.replace("'", "''")


def build_powershell_word_script(src: Path, dst: Path) -> str:
    """Build a PowerShell script converting a Word file to PDF via COM without user disruption."""
    src_q = _ps_single_quote(str(src))
    dst_q = _ps_single_quote(str(dst))
    return (
        "$ErrorActionPreference = 'Stop'\n"
        f"$src = '{src_q}'\n"
        f"$dst = '{dst_q}'\n"
        "$word = $null\n"
        "$doc = $null\n"
        "try {\n"
        "  $word = New-Object -ComObject Word.Application\n"
        "  $word.Visible = $false\n"
        "  $word.DisplayAlerts = 0\n"
        "  $doc = $word.Documents.Open($src, $false, $true, $false)\n"
        "  $doc.ExportAsFixedFormat($dst, 17)\n"
        "} finally {\n"
        "  if ($null -ne $doc) {\n"
        "    try { $doc.Close($false) } catch {}\n"
        "  }\n"
        "  if ($null -ne $word) {\n"
        "    try { $word.Quit($false) } catch {}\n"
        "  }\n"
        "  if ($null -ne $doc) { try { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($doc) | Out-Null } catch {} }\n"
        "  if ($null -ne $word) { try { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null } catch {} }\n"
        "}\n"
    )


def build_powershell_ppt_script(src: Path, dst: Path) -> str:
    """Build a PowerShell script converting a PowerPoint file to PDF via COM safely.

    PowerPoint disallows setting Visible = $false reliably, so WithWindow=0 (msoFalse) is passed
    to Presentations.Open and Quit() is called only when no other presentations are open.
    """
    src_q = _ps_single_quote(str(src))
    dst_q = _ps_single_quote(str(dst))
    return (
        "$ErrorActionPreference = 'Stop'\n"
        f"$src = '{src_q}'\n"
        f"$dst = '{dst_q}'\n"
        "$ppt = $null\n"
        "$pres = $null\n"
        "try {\n"
        "  $ppt = New-Object -ComObject PowerPoint.Application\n"
        "  $pres = $ppt.Presentations.Open($src, -1, 0, 0)\n"
        "  $pres.SaveAs($dst, 32)\n"
        "} finally {\n"
        "  if ($null -ne $pres) {\n"
        "    try { $pres.Close() } catch {}\n"
        "  }\n"
        "  if ($null -ne $ppt) {\n"
        "    try {\n"
        "      if ($ppt.Presentations.Count -eq 0) { $ppt.Quit() }\n"
        "    } catch {}\n"
        "  }\n"
        "  if ($null -ne $pres) { try { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($pres) | Out-Null } catch {} }\n"
        "  if ($null -ne $ppt) { try { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($ppt) | Out-Null } catch {} }\n"
        "}\n"
    )


def encode_powershell_command(script: str) -> str:
    """Encode a PowerShell script as UTF-16LE Base64 for -EncodedCommand (Korean path safe)."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def prune_office_pdf_cache(
    cache_dir: Optional[Path] = None,
    *,
    max_files: int = _MAX_CACHE_FILES,
    max_bytes: int = _MAX_CACHE_BYTES,
) -> None:
    """Remove oldest cached PDFs when cache exceeds file-count or byte-size thresholds."""
    cdir = Path(cache_dir) if cache_dir is not None else office_cache_dir()
    if not cdir.is_dir():
        return
    entries: list[tuple[int, int, Path]] = []
    for p in cdir.glob("*.pdf"):
        try:
            st = p.stat()
            entries.append((int(st.st_mtime_ns), int(st.st_size), p))
        except OSError:
            continue
    if not entries:
        return
    entries.sort(key=lambda item: item[0], reverse=True)
    kept_bytes = 0
    for idx, (_mtime, size, path) in enumerate(entries):
        if idx < max_files and (kept_bytes + size <= max_bytes or idx == 0):
            kept_bytes += size
        else:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def _run_ms_office_com(staged_src: Path, out_pdf: Path, suffix: str) -> None:
    if not sys.platform.startswith("win"):
        raise OfficePdfConversionError("MS Office COM 변환은 Windows에서만 지원됩니다.")
    ps_exe = shutil.which("powershell") or shutil.which("powershell.exe") or "powershell.exe"
    script = (
        build_powershell_word_script(staged_src, out_pdf)
        if suffix in OFFICE_WORD_EXTENSIONS
        else build_powershell_ppt_script(staged_src, out_pdf)
    )
    encoded = encode_powershell_command(script)
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "timeout": 45,
    }
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
            **kwargs,
        )
    except subprocess.TimeoutExpired as exc:
        raise OfficePdfConversionError("MS Office PDF 변환 시간이 초과되었습니다.") from exc
    except OSError as exc:
        raise OfficePdfConversionError(f"PowerShell 실행에 실패했습니다: {exc}") from exc

    if proc.returncode != 0 or not out_pdf.is_file() or out_pdf.stat().st_size <= _MIN_VALID_PDF_BYTES:
        detail = (proc.stderr or proc.stdout or "").strip()
        msg = f"MS Office PDF 변환에 실패했습니다."
        if detail:
            msg += f" ({detail[:240]})"
        raise OfficePdfConversionError(msg)


def _run_libreoffice_convert(soffice_exe: Path, staged_src: Path, out_dir: Path, profile_dir: Path) -> Path:
    profile_uri = profile_dir.resolve().as_uri()
    cmd = [
        str(soffice_exe),
        f"-env:UserInstallation={profile_uri}",
        "--headless",
        "--nologo",
        "--nodefault",
        "--nolockcheck",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(staged_src),
    ]
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "timeout": 60,
    }
    if sys.platform.startswith("win") and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(cmd, **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise OfficePdfConversionError("LibreOffice PDF 변환 시간이 초과되었습니다.") from exc
    except OSError as exc:
        raise OfficePdfConversionError(f"LibreOffice 실행에 실패했습니다: {exc}") from exc

    expected = out_dir / f"{staged_src.stem}.pdf"
    if not expected.is_file():
        pdfs = list(out_dir.glob("*.pdf"))
        expected = pdfs[0] if pdfs else expected
    if proc.returncode != 0 or not expected.is_file() or expected.stat().st_size <= _MIN_VALID_PDF_BYTES:
        detail = (proc.stderr or proc.stdout or "").strip()
        msg = "LibreOffice PDF 변환에 실패했습니다."
        if detail:
            msg += f" ({detail[:240]})"
        raise OfficePdfConversionError(msg)
    return expected


def convert_office_to_pdf(
    source_path: str | Path,
    *,
    cache_dir: Optional[Path] = None,
    force_refresh: bool = False,
) -> OfficePdfResult:
    """Convert an Office file (.docx/.doc/.pptx/.ppt) to a cached PDF file."""
    src = Path(source_path).resolve()
    ext = src.suffix.lower()
    if ext not in OFFICE_VIEWER_EXTENSIONS:
        raise OfficePdfConversionError(f"PDF 뷰어 변환을 지원하지 않는 확장자입니다: {src.suffix}")
    if not src.exists() or not src.is_file():
        raise OfficePdfConversionError(f"파일을 찾을 수 없습니다: {src}")
    if is_office_pdf_disabled():
        raise OfficePdfConversionError("환경 설정에 의해 Office PDF 변환이 비활성화되어 있습니다.")

    cdir = Path(cache_dir) if cache_dir is not None else office_cache_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    key = office_cache_key(src)

    if not force_refresh:
        cached = lookup_cached_office_pdf(src, cache_dir=cdir)
        if cached is not None:
            return cached

    backends: list[tuple[str, Optional[Path]]] = []
    if has_ms_office_com(ext):
        backends.append(("ms_office", None))
    lo_exe = find_libreoffice_executable()
    if lo_exe is not None:
        backends.append(("libreoffice", lo_exe))

    if not backends:
        raise OfficePdfConversionError(
            "PC에 MS Office 또는 LibreOffice가 설치되어 있지 않아 PDF 뷰어로 변환할 수 없습니다."
        )

    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="maru_office_") as tmp_str:
        tmp_dir = Path(tmp_str)
        # Copy input via shutil.copyfile to avoid file locks and strip NTFS Zone.Identifier (Protected View)
        staged_src = tmp_dir / f"input{ext}"
        try:
            shutil.copyfile(src, staged_src)
        except OSError as exc:
            raise OfficePdfConversionError(f"임시 변환 파일을 준비하지 못했습니다: {exc}") from exc

        for engine, lo_path in backends:
            out_dir = tmp_dir / f"out_{engine}"
            out_dir.mkdir(parents=True, exist_ok=True)
            try:
                if engine == "ms_office":
                    produced = out_dir / "input.pdf"
                    _run_ms_office_com(staged_src, produced, ext)
                else:
                    assert lo_path is not None
                    profile_dir = tmp_dir / "lo_profile"
                    profile_dir.mkdir(parents=True, exist_ok=True)
                    produced = _run_libreoffice_convert(lo_path, staged_src, out_dir, profile_dir)

                tag = _ENGINE_SUFFIXES[engine]
                final_pdf = cdir / f"{key}__{tag}.pdf"
                tmp_final = cdir / f".{key}__{tag}.{uuid.uuid4().hex[:8]}.tmp.pdf"
                shutil.copyfile(produced, tmp_final)
                os.replace(tmp_final, final_pdf)
                prune_office_pdf_cache(cdir)
                return OfficePdfResult(
                    pdf_path=final_pdf,
                    engine=engine,
                    engine_label=_ENGINE_LABELS[engine],
                    from_cache=False,
                )
            except OfficePdfConversionError as exc:
                errors.append(str(exc))
            except OSError as exc:
                errors.append(f"{_ENGINE_LABELS[engine]} 캐시 저장 실패: {exc}")

    raise OfficePdfConversionError(" / ".join(errors) if errors else "Office PDF 변환에 실패했습니다.")


def open_in_default_app(path: str | Path) -> bool:
    """Open a file using the operating system's default registered application."""
    target = Path(path)
    if not target.exists():
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return True
    except Exception:
        return False
