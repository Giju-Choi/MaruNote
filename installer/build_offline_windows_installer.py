#!/usr/bin/env python3
"""Build Maru Note Windows Setup (offline) and lightweight Update installers."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections import deque
from pathlib import Path

VERSION = "1.01"
ROOT = Path(__file__).resolve().parent.parent
INSTALLER_DIR = ROOT / "installer"
BUILD_DIR = INSTALLER_DIR / "build"
_TMP = Path(tempfile.gettempdir())
CACHE_DIR = _TMP / "maru_win_cache"
STAGE_DIR = _TMP / "maru_offline_stage"
RUNTIME_DIR = STAGE_DIR / "runtime"
OUT_SETUP_TMP = _TMP / f"MaruNote-Setup-{VERSION}.exe"
OUT_UPDATE_TMP = _TMP / f"MaruNote-Update-{VERSION}.exe"

PYTHON_EMBED_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
PYTHON_EMBED_ZIP = CACHE_DIR / "python-3.12.10-embed-amd64.zip"

KEEP_QT_PYDS = {
    "qtcore",
    "qtgui",
    "qtwidgets",
    "qtsvg",
    "qtnetwork",
    "qtprintsupport",
}

KEEP_PLUGIN_DIRS = {
    "platforms",
    "styles",
    "imageformats",
    "iconengines",
    "printsupport",
    "tls",
    "networkinformation",
}

FORCE_KEEP_DLLS = {
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "concrt140.dll",
    "vcomp140.dll",
    "pyside6.abi3.dll",
    "shiboken6.abi3.dll",
    "libssl-3.dll",
    "libcrypto-3.dll",
}

WINDOWS_SYSTEM_DLLS = {
    "advapi32.dll",
    "authz.dll",
    "bcrypt.dll",
    "cabinet.dll",
    "cfgmgr32.dll",
    "combase.dll",
    "comctl32.dll",
    "comdlg32.dll",
    "credui.dll",
    "crypt32.dll",
    "cryptui.dll",
    "d2d1.dll",
    "d3d11.dll",
    "d3d12.dll",
    "d3d9.dll",
    "dbghelp.dll",
    "dcomp.dll",
    "dnsapi.dll",
    "dwmapi.dll",
    "dwrite.dll",
    "dxgi.dll",
    "gdi32.dll",
    "glu32.dll",
    "imm32.dll",
    "icuuc.dll",
    "iphlpapi.dll",
    "kernel32.dll",
    "mpr.dll",
    "mscms.dll",
    "msi.dll",
    "msimg32.dll",
    "msvcrt.dll",
    "ncrypt.dll",
    "netapi32.dll",
    "normaliz.dll",
    "ole32.dll",
    "oleaut32.dll",
    "opengl32.dll",
    "pdh.dll",
    "powrprof.dll",
    "propsys.dll",
    "psapi.dll",
    "rpcrt4.dll",
    "schannel.dll",
    "secur32.dll",
    "setupapi.dll",
    "shcore.dll",
    "shell32.dll",
    "shlwapi.dll",
    "ucrtbase.dll",
    "uiautomationcore.dll",
    "urlmon.dll",
    "user32.dll",
    "userenv.dll",
    "uxtheme.dll",
    "version.dll",
    "winhttp.dll",
    "wininet.dll",
    "winmm.dll",
    "winspool.drv",
    "ws2_32.dll",
    "wtsapi32.dll",
    "wintrust.dll",
    "runtimeobject.dll",
    "netutils.dll",
    "srvcli.dll",
    "wkscli.dll",
    "sspicli.dll",
    "profapi.dll",
    "ntdll.dll",
}

_DLL_IMPORT_RE = re.compile(r"^\s*DLL Name:\s*([^\s]+)\s*$", re.MULTILINE)


def _is_windows_system_dll(name_lower: str) -> bool:
    if name_lower in WINDOWS_SYSTEM_DLLS:
        return True
    if name_lower.startswith(("api-ms-win-", "ext-ms-win-")):
        return True
    return False


def _parse_pe_imports_python(pe_path: Path) -> list[str]:
    """Parse PE32/PE32+ Import Table DLL names purely in Python."""
    data = pe_path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        return []
    e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
    if e_lfanew + 24 > len(data) or data[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        return []
    coff_off = e_lfanew + 4
    num_sections = struct.unpack_from("<H", data, coff_off + 2)[0]
    opt_size = struct.unpack_from("<H", data, coff_off + 16)[0]
    opt_off = coff_off + 20
    if opt_off + 2 > len(data):
        return []
    magic = struct.unpack_from("<H", data, opt_off)[0]
    if magic == 0x10B:
        num_rva_off = opt_off + 92
        imp_dir_off = opt_off + 104
    elif magic == 0x20B:
        num_rva_off = opt_off + 108
        imp_dir_off = opt_off + 120
    else:
        return []
    if imp_dir_off + 8 > len(data):
        return []
    num_rva = struct.unpack_from("<I", data, num_rva_off)[0]
    if num_rva < 2:
        return []
    import_rva, _import_size = struct.unpack_from("<II", data, imp_dir_off)
    if import_rva == 0:
        return []

    sec_off = opt_off + opt_size
    sections: list[tuple[int, int, int, int]] = []
    for idx in range(num_sections):
        s_off = sec_off + idx * 40
        if s_off + 40 > len(data):
            break
        vsize, vaddr, rsize, rptr = struct.unpack_from("<4I", data, s_off + 8)
        sections.append((vaddr, vsize, rptr, rsize))

    def _rva_to_off(rva: int) -> int | None:
        for vaddr, vsize, rptr, rsize in sections:
            span = max(vsize, rsize)
            if rptr and vaddr <= rva < vaddr + span:
                off = rptr + (rva - vaddr)
                if 0 <= off < len(data):
                    return off
        return None

    desc_off = _rva_to_off(import_rva)
    if desc_off is None:
        return []

    imports: list[str] = []
    while desc_off + 20 <= len(data):
        ilt_rva, ts, fwd, name_rva, iat_rva = struct.unpack_from("<5I", data, desc_off)
        if (ilt_rva | ts | fwd | name_rva | iat_rva) == 0:
            break
        if name_rva:
            name_off = _rva_to_off(name_rva)
            if name_off is not None:
                end = data.find(b"\x00", name_off)
                if end > name_off:
                    imports.append(data[name_off:end].decode("ascii", errors="replace"))
        desc_off += 20
    return imports


def _objdump_imports(pe_path: Path) -> list[str]:
    objdump_bin = shutil.which("objdump") or shutil.which("x86_64-w64-mingw32-objdump")
    if objdump_bin:
        proc = subprocess.run(
            [objdump_bin, "-p", str(pe_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        return _DLL_IMPORT_RE.findall(proc.stdout)
    return _parse_pe_imports_python(pe_path)


def _download_cached_inputs() -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    wheels_dir = CACHE_DIR / "wheels"
    wheels_dir.mkdir(parents=True, exist_ok=True)

    if not PYTHON_EMBED_ZIP.exists() or PYTHON_EMBED_ZIP.stat().st_size < 5_000_000:
        print(f"Downloading {PYTHON_EMBED_URL} ...")
        req = urllib.request.Request(PYTHON_EMBED_URL, headers={"User-Agent": f"MaruNoteBuild/{VERSION}"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            PYTHON_EMBED_ZIP.write_bytes(resp.read())

    # Clear cached wheels only if requirements changed; pip skips already downloaded files
    print("Ensuring win_amd64 Python 3.12 wheels via pip download ...")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "download",
            "--only-binary=:all:",
            "--platform",
            "win_amd64",
            "--python-version",
            "3.12",
            "--implementation",
            "cp",
            "-r",
            str(ROOT / "requirements.txt"),
            "-d",
            str(wheels_dir),
        ],
        check=True,
    )
    return wheels_dir


def _extract_runtime_and_wheels(wheels_dir: Path) -> None:
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Extracting embeddable Python into {RUNTIME_DIR} ...")
    with zipfile.ZipFile(PYTHON_EMBED_ZIP, "r") as zf:
        zf.extractall(RUNTIME_DIR)

    required_embed = (
        "pythonw.exe",
        "python.exe",
        "python312.dll",
        "python312.zip",
        "_ssl.pyd",
        "libssl-3.dll",
        "libcrypto-3.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    )
    for req_name in required_embed:
        assert (RUNTIME_DIR / req_name).exists(), f"Missing embeddable file: {req_name}"

    pth_lines = ["python312.zip", ".", r"Lib\site-packages", "..", "import site", ""]
    (RUNTIME_DIR / "python312._pth").write_bytes("\r\n".join(pth_lines).encode("ascii"))

    site_packages = RUNTIME_DIR / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)

    # Filter out any stale wheels matching pymupdf >= 2.0 in cache
    wheels = sorted(wheels_dir.glob("*.whl"))
    for whl in wheels:
        low = whl.name.lower()
        if low.startswith(("onnxruntime", "numpy", "pymupdf-2.", "pymupdf_layout", "pymupdf4llm", "protobuf", "flatbuffers", "networkx", "pyyaml", "psutil", "tabulate")):
            continue
        print(f"  Unpacking {whl.name}")
        with zipfile.ZipFile(whl, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target = site_packages / member.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)


def _prune_and_audit_runtime() -> None:
    site_packages = RUNTIME_DIR / "Lib" / "site-packages"
    pyside_dir = site_packages / "PySide6"
    assert pyside_dir.is_dir(), "PySide6 directory missing in site-packages"

    pruned_bytes = 0

    def _rm_path(p: Path) -> None:
        nonlocal pruned_bytes
        if not p.exists():
            return
        if p.is_dir():
            for f in p.rglob("*"):
                if f.is_file():
                    pruned_bytes += f.stat().st_size
            shutil.rmtree(p)
        else:
            pruned_bytes += p.stat().st_size
            p.unlink()

    # 1. Remove heavy developer / QML directories in PySide6
    for dirname in ("qml", "typesystems", "include", "glue", "scripts", "examples", "QtAsyncio", "support/generate_pyi.py"):
        _rm_path(pyside_dir / dirname)
    for pyi in pyside_dir.rglob("*.pyi"):
        _rm_path(pyi)
    for pycache in site_packages.rglob("__pycache__"):
        _rm_path(pycache)

    # Developer executables inside PySide6 & shiboken6
    for exe in list(pyside_dir.glob("*.exe")) + list((site_packages / "shiboken6").glob("*.exe")):
        _rm_path(exe)
    for exe_dir in ("scripts",):
        _rm_path(site_packages / "shiboken6" / exe_dir)

    # Remove unused unpacked python-docx template directory (contains [Content_Types].xml & _rels/
    # which break MSIX/OPC MakeAppx packaging with 0x8007007b; python-docx uses templates/default.docx)
    _rm_path(site_packages / "docx" / "templates" / "default-docx-template")

    # 2. Remove unused Qt*.pyd modules
    for pyd in pyside_dir.glob("Qt*.pyd"):
        stem = pyd.name.split(".", 1)[0].lower()
        if stem not in KEEP_QT_PYDS:
            _rm_path(pyd)

    # 3. Prune unused Qt plugins
    plugins_dir = pyside_dir / "plugins"
    if plugins_dir.is_dir():
        for sub in list(plugins_dir.iterdir()):
            if sub.is_dir() and sub.name.lower() not in KEEP_PLUGIN_DIRS:
                _rm_path(sub)
        # Keep only qwindows.dll inside platforms/
        plat_dir = plugins_dir / "platforms"
        if plat_dir.is_dir():
            for dll in list(plat_dir.glob("*.dll")):
                if dll.name.lower() != "qwindows.dll":
                    _rm_path(dll)
        # qpdf.dll requires Qt6Pdf.dll (Addons-only; PDF I/O uses PyMuPDF/QPrinter)
        _rm_path(plugins_dir / "imageformats" / "qpdf.dll")

    # 4. Prune translations except Korean and English base catalogs
    trans_dir = pyside_dir / "translations"
    if trans_dir.is_dir():
        for qm in list(trans_dir.iterdir()):
            if qm.is_dir():
                _rm_path(qm)
            elif qm.name.lower() not in ("qtbase_ko.qm", "qtbase_en.qm", "qt_ko.qm", "qt_en.qm"):
                _rm_path(qm)

    # Remove opengl32sw.dll if not statically imported (Qt6 uses native OpenGL/D3D11)
    _rm_path(pyside_dir / "opengl32sw.dll")

    # 5. Build index of all DLLs currently in runtime/
    all_dlls: dict[str, list[Path]] = {}
    for dll in RUNTIME_DIR.rglob("*"):
        if dll.is_file() and dll.suffix.lower() in (".dll", ".pyd"):
            all_dlls.setdefault(dll.name.lower(), []).append(dll)

    # Root PE binaries needed by Maru Note
    roots: list[Path] = [
        RUNTIME_DIR / "pythonw.exe",
        RUNTIME_DIR / "python.exe",
    ]
    roots.extend(RUNTIME_DIR.glob("*.pyd"))
    roots.extend(pyside_dir.glob("Qt*.pyd"))
    if plugins_dir.is_dir():
        roots.extend(plugins_dir.rglob("*.dll"))
    roots.extend((site_packages / "shiboken6").glob("*.pyd"))
    for extra_pkg in ("pymupdf", "fitz", "lxml"):
        ep = site_packages / extra_pkg
        if ep.is_dir():
            roots.extend(ep.rglob("*.pyd"))
            roots.extend(ep.rglob("*.dll"))

    # Seed closure with roots + FORCE_KEEP_DLLS
    kept_lower: set[str] = set(FORCE_KEEP_DLLS)
    queue: deque[Path] = deque(roots)
    visited_files: set[Path] = set()
    unresolved: list[tuple[str, str]] = []

    for force_name in FORCE_KEEP_DLLS:
        for p in all_dlls.get(force_name, []):
            queue.append(p)

    while queue:
        pe = queue.popleft()
        if pe in visited_files or not pe.exists():
            continue
        visited_files.add(pe)
        for imp in _objdump_imports(pe):
            low = imp.lower()
            if _is_windows_system_dll(low):
                continue
            kept_lower.add(low)
            matches = all_dlls.get(low, [])
            if not matches:
                unresolved.append((pe.name, imp))
            else:
                for m in matches:
                    if m not in visited_files:
                        queue.append(m)

    assert not unresolved, f"Unresolved non-system PE DLL imports detected: {unresolved}"

    # Prune any DLL in PySide6 root / shiboken6 not referenced by transitive closure
    for folder in (pyside_dir, site_packages / "shiboken6"):
        if not folder.is_dir():
            continue
        for dll in list(folder.glob("*.dll")):
            if dll.name.lower() not in kept_lower:
                _rm_path(dll)

    # Re-verify closure after final pruning
    post_unresolved: list[tuple[str, str]] = []
    remaining_dll_names = {
        p.name.lower() for p in RUNTIME_DIR.rglob("*") if p.is_file() and p.suffix.lower() in (".dll", ".pyd")
    }
    for pe in list(RUNTIME_DIR.rglob("*.pyd")) + list(RUNTIME_DIR.rglob("*.dll")) + [
        RUNTIME_DIR / "pythonw.exe",
        RUNTIME_DIR / "python.exe",
    ]:
        for imp in _objdump_imports(pe):
            low = imp.lower()
            if not _is_windows_system_dll(low) and low not in remaining_dll_names:
                post_unresolved.append((pe.name, imp))
    assert not post_unresolved, f"Post-prune unresolved DLLs: {post_unresolved}"

    total_runtime = sum(f.stat().st_size for f in RUNTIME_DIR.rglob("*") if f.is_file())
    print(
        f"PE DLL closure audit OK (0 unresolved non-system DLLs). "
        f"Pruned {pruned_bytes / 1e6:.1f} MB; final runtime/ size: {total_runtime / 1e6:.1f} MB"
    )


def _compile_launcher() -> Path:
    launcher = BUILD_DIR / "MaruNote.exe"
    gcc = shutil.which("x86_64-w64-mingw32-gcc")
    windres = shutil.which("x86_64-w64-mingw32-windres")
    if gcc and windres:
        print("Compiling native Windows MaruNote.exe C launcher (Task Manager host) ...")
        res_obj = BUILD_DIR / "launcher_res.o"
        subprocess.run(
            [windres, "-i", "launcher.rc", "-O", "coff", "-o", str(res_obj)],
            cwd=INSTALLER_DIR,
            check=True,
        )
        subprocess.run(
            [
                gcc,
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-municode",
                "-mwindows",
                "-static-libgcc",
                "launcher.c",
                str(res_obj),
                "-o",
                str(launcher),
                "-lshell32",
                "-luser32",
            ],
            cwd=INSTALLER_DIR,
            check=True,
        )
        res_obj.unlink(missing_ok=True)
        imports = _objdump_imports(launcher)
        non_sys = [d for d in imports if not _is_windows_system_dll(d.lower())]
        assert not non_sys, f"Native launcher has non-system DLL dependencies: {non_sys}"
        pe_info = subprocess.run(["file", str(launcher)], capture_output=True, text=True, check=True)
        print(f"NATIVE LAUNCHER READY: {launcher} ({launcher.stat().st_size:,} bytes)")
        print(pe_info.stdout.strip())
    else:
        print("MinGW not found; falling back to NSIS launcher stub ...")
        subprocess.run(["makensis", str(INSTALLER_DIR / "launcher.nsi")], cwd=INSTALLER_DIR, check=True)
    assert launcher.exists()
    return launcher


def _compile_nsis(update_only: bool = False) -> None:
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    _compile_launcher()

    print(f"Compiling lightweight MaruNote-Update-{VERSION}.exe ...")
    subprocess.run(
        ["makensis", str(INSTALLER_DIR / "maru_note_update.nsi")],
        cwd=INSTALLER_DIR,
        check=True,
    )
    update_exe = BUILD_DIR / f"MaruNote-Update-{VERSION}.exe"
    assert update_exe.exists()
    shutil.copy2(update_exe, OUT_UPDATE_TMP)
    upd_file = subprocess.run(["file", str(OUT_UPDATE_TMP)], capture_output=True, text=True, check=True)
    print(f"LIGHTWEIGHT UPDATE READY: {OUT_UPDATE_TMP} ({OUT_UPDATE_TMP.stat().st_size:,} bytes)")
    print(upd_file.stdout.strip())

    if not update_only:
        print(f"Compiling offline MaruNote-Setup-{VERSION}.exe ...")
        subprocess.run(
            [
                "makensis",
                f"-DRUNTIME_DIR={RUNTIME_DIR}",
                str(INSTALLER_DIR / "maru_note_setup.nsi"),
            ],
            cwd=INSTALLER_DIR,
            check=True,
        )
        setup_exe = BUILD_DIR / f"MaruNote-Setup-{VERSION}.exe"
        assert setup_exe.exists()
        shutil.copy2(setup_exe, OUT_SETUP_TMP)
        setup_file = subprocess.run(["file", str(OUT_SETUP_TMP)], capture_output=True, text=True, check=True)
        print(f"OFFLINE INSTALLER READY: {OUT_SETUP_TMP} ({OUT_SETUP_TMP.stat().st_size:,} bytes)")
        print(setup_file.stdout.strip())

    shutil.rmtree(BUILD_DIR)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Maru Note Windows Setup and Update installers.")
    parser.add_argument(
        "--update-only",
        action="store_true",
        help="Compile only MaruNote.exe + MaruNote-Update installer without rebuilding offline runtime.",
    )
    args = parser.parse_args(argv)

    if not args.update_only:
        wheels_dir = _download_cached_inputs()
        _extract_runtime_and_wheels(wheels_dir)
        _prune_and_audit_runtime()
    _compile_nsis(update_only=args.update_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
