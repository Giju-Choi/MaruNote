"""Build MSIX visual assets, Windows-ready MSIX staging kit, and .msix package (on Windows SDK)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

INSTALLER_DIR = Path(__file__).resolve().parent
ROOT = INSTALLER_DIR.parent

for _p in (str(ROOT), str(INSTALLER_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from md_editor import (
    __publisher__,
    __store_package_name__,
    __store_publisher_id__,
    __version__,
)
from md_editor.icons import APP_LOGO_SVG
from md_editor.updater import version_to_msix_quad

MSIX_VERSION = version_to_msix_quad(__version__)
MSIX_ASSETS_DIR = INSTALLER_DIR / "msix_assets"
STORE_LISTING_DIR = INSTALLER_DIR / "store_listing_assets"
MANIFEST_SRC = INSTALLER_DIR / "AppxManifest.xml"

OUT_STAGE_DIR = Path(tempfile.gettempdir()) / "maru_msix_stage"
OUT_STAGE_ZIP = Path(tempfile.gettempdir()) / f"MaruNote-MSIX-Stage-{__version__}.zip"
OUT_MSIX_DEFAULT = ROOT / "dist" / f"MaruNote-{__version__}-x64.msix"

SCALE_FACTORS: tuple[int, ...] = (100, 125, 150, 200, 400)
BASE_SCALE_ASSETS: dict[str, tuple[int, int]] = {
    "StoreLogo": (50, 50),
    "Square44x44Logo": (44, 44),
    "Square71x71Logo": (71, 71),
    "Square150x150Logo": (150, 150),
    "Wide310x150Logo": (310, 150),
    "Square310x310Logo": (310, 310),
}
TARGETSIZES: tuple[int, ...] = (16, 24, 32, 48, 256)

PACK_MSIX_BAT_LINES = [
    "@echo off",
    "setlocal",
    "cd /d \"%~dp0\"",
    "",
    f"set \"MSIX_VERSION={MSIX_VERSION}\"",
    "set \"STAGE_DIR=%~dp0stage\"",
    f"set \"OUT_MSIX=%~dp0MaruNote-{__version__}-x64.msix\"",
    "",
    "if not exist \"%STAGE_DIR%\\AppxManifest.xml\" (",
    "  echo [ERROR] stage\\AppxManifest.xml not found.",
    "  exit /b 1",
    ")",
    "",
    "set \"SDK_BIN=\"",
    "for /f \"delims=\" %%I in ('where makeappx.exe 2^>nul') do (",
    "  set \"CAND_DIR=%%~dpI\"",
    "  if exist \"%%~dpImakepri.exe\" set \"SDK_BIN=%%~dpI\"",
    ")",
    "if \"%SDK_BIN%\"==\"\" (",
    "  for /f \"delims=\" %%D in ('dir /b /ad /on \"%ProgramFiles(x86)%\\Windows Kits\\10\\bin\\10.*\" 2^>nul') do (",
    "    if exist \"%ProgramFiles(x86)%\\Windows Kits\\10\\bin\\%%D\\x64\\makeappx.exe\" (",
    "      if exist \"%ProgramFiles(x86)%\\Windows Kits\\10\\bin\\%%D\\x64\\makepri.exe\" (",
    "        set \"SDK_BIN=%ProgramFiles(x86)%\\Windows Kits\\10\\bin\\%%D\\x64\\\"",
    "      )",
    "    )",
    "  )",
    ")",
    "if \"%SDK_BIN%\"==\"\" (",
    "  for /f \"delims=\" %%D in ('dir /b /ad /on \"%ProgramFiles%\\Windows Kits\\10\\bin\\10.*\" 2^>nul') do (",
    "    if exist \"%ProgramFiles%\\Windows Kits\\10\\bin\\%%D\\x64\\makeappx.exe\" (",
    "      if exist \"%ProgramFiles%\\Windows Kits\\10\\bin\\%%D\\x64\\makepri.exe\" (",
    "        set \"SDK_BIN=%ProgramFiles%\\Windows Kits\\10\\bin\\%%D\\x64\\\"",
    "      )",
    "    )",
    "  )",
    ")",
    "",
    "if \"%SDK_BIN%\"==\"\" (",
    "  echo [ERROR] Windows 10/11 SDK (makepri.exe, makeappx.exe) was not found.",
    "  echo Install Windows SDK or run via GitHub Actions (.github\\workflows\\build-msix.yml).",
    "  exit /b 1",
    ")",
    "",
    "set \"MAKEPRI=%SDK_BIN%makepri.exe\"",
    "set \"MAKEAPPX=%SDK_BIN%makeappx.exe\"",
    "set \"PRICONFIG=%TEMP%\\maru_note_priconfig_%RANDOM%.xml\"",
    "set \"PRI_TMP=%TEMP%\\maru_note_pri_%RANDOM%\"",
    "set \"PRI_ROOT=%PRI_TMP%\\pri_root\"",
    "",
    "echo [1/2] Generating single resources.pri from clean PRI root ...",
    "del /f /q \"%STAGE_DIR%\\resources*.pri\" >nul 2>nul",
    "if exist \"%PRI_TMP%\" rmdir /s /q \"%PRI_TMP%\"",
    "mkdir \"%PRI_ROOT%\\Assets\"",
    "copy /y \"%STAGE_DIR%\\AppxManifest.xml\" \"%PRI_ROOT%\\AppxManifest.xml\" >nul",
    "if errorlevel 1 exit /b 1",
    "xcopy /e /i /y /q \"%STAGE_DIR%\\Assets\" \"%PRI_ROOT%\\Assets\" >nul",
    "if errorlevel 1 exit /b 1",
    "\"%MAKEPRI%\" createconfig /cf \"%PRICONFIG%\" /dq ko-KR /o",
    "set \"PRI_RC=%ERRORLEVEL%\"",
    "if not \"%PRI_RC%\"==\"0\" (",
    "  del /f /q \"%PRICONFIG%\" >nul 2>nul",
    "  if exist \"%PRI_TMP%\" rmdir /s /q \"%PRI_TMP%\"",
    "  exit /b %PRI_RC%",
    ")",
    "powershell -NoProfile -NonInteractive -Command \"$p=$env:PRICONFIG; [xml]$x=Get-Content -LiteralPath $p; foreach($n in @($x.DocumentElement.ChildNodes)){ if($n.LocalName -eq 'packaging'){ [void]$x.DocumentElement.RemoveChild($n) } }; $x.Save($p)\"",
    "set \"PRI_RC=%ERRORLEVEL%\"",
    "if not \"%PRI_RC%\"==\"0\" (",
    "  del /f /q \"%PRICONFIG%\" >nul 2>nul",
    "  if exist \"%PRI_TMP%\" rmdir /s /q \"%PRI_TMP%\"",
    "  exit /b %PRI_RC%",
    ")",
    "\"%MAKEPRI%\" new /pr \"%PRI_ROOT%\" /cf \"%PRICONFIG%\" /mn \"%PRI_ROOT%\\AppxManifest.xml\" /of \"%STAGE_DIR%\\resources.pri\" /o",
    "set \"PRI_RC=%ERRORLEVEL%\"",
    "del /f /q \"%PRICONFIG%\" >nul 2>nul",
    "if exist \"%PRI_TMP%\" rmdir /s /q \"%PRI_TMP%\"",
    "if not \"%PRI_RC%\"==\"0\" exit /b %PRI_RC%",
    "for %%F in (\"%STAGE_DIR%\\resources.scale-*.pri\") do (",
    "  echo [ERROR] Unexpected split PRI generated: %%F",
    "  exit /b 1",
    ")",
    "",
    "echo [2/2] Packing %OUT_MSIX% ...",
    "\"%MAKEAPPX%\" pack /d \"%STAGE_DIR%\" /p \"%OUT_MSIX%\" /o",
    "if errorlevel 1 exit /b 1",
    "",
    "echo [OK] MSIX package created: %OUT_MSIX%",
    "exit /b 0",
    "",
]


def _render_svg_png(width: int, height: int, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(APP_LOGO_SVG.encode("utf-8")))
    if not renderer.isValid():
        raise RuntimeError("APP_LOGO_SVG failed to load in QSvgRenderer")
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    if width == height:
        rect = QRectF(0.0, 0.0, float(width), float(height))
    else:
        side = round(min(width, height) * 0.78)
        x = (width - side) / 2.0
        y = (height - side) / 2.0
        rect = QRectF(x, y, float(side), float(side))
    renderer.render(painter, rect)
    painter.end()
    if not img.save(str(out_path), "PNG"):
        raise RuntimeError(f"Failed to save PNG asset: {out_path}")


def expected_asset_filenames() -> list[str]:
    names: list[str] = []
    for base in BASE_SCALE_ASSETS:
        for scale in SCALE_FACTORS:
            names.append(f"{base}.scale-{scale}.png")
    for size in TARGETSIZES:
        names.append(f"Square44x44Logo.targetsize-{size}.png")
        names.append(f"Square44x44Logo.targetsize-{size}_altform-unplated.png")
    return names


def generate_msix_assets() -> list[Path]:
    """Generate all qualified MSIX logo PNGs and the 300x300 Store Listing icon."""
    _app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])
    MSIX_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    STORE_LISTING_DIR.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for base, (bw, bh) in BASE_SCALE_ASSETS.items():
        for scale in SCALE_FACTORS:
            w = (bw * scale + 50) // 100
            h = (bh * scale + 50) // 100
            path = MSIX_ASSETS_DIR / f"{base}.scale-{scale}.png"
            _render_svg_png(w, h, path)
            written.append(path)

    for size in TARGETSIZES:
        for suffix in ("", "_altform-unplated"):
            path = MSIX_ASSETS_DIR / f"Square44x44Logo.targetsize-{size}{suffix}.png"
            _render_svg_png(size, size, path)
            written.append(path)

    app_icon = STORE_LISTING_DIR / "AppIcon-300x300.png"
    _render_svg_png(300, 300, app_icon)
    written.append(app_icon)
    return written


def _validate_and_sync_manifest(src: Path, dst: Path) -> None:
    ns = "http://schemas.microsoft.com/appx/manifest/foundation/windows10"
    tree = ET.parse(src)
    root = tree.getroot()
    ident = root.find(f"{{{ns}}}Identity")
    assert ident is not None, "Missing <Identity> in AppxManifest.xml"
    ident.set("Name", __store_package_name__)
    ident.set("Publisher", __store_publisher_id__)
    ident.set("Version", MSIX_VERSION)
    props = root.find(f"{{{ns}}}Properties")
    assert props is not None, "Missing <Properties> in AppxManifest.xml"
    pub_disp = props.find(f"{{{ns}}}PublisherDisplayName")
    assert pub_disp is not None, "Missing <PublisherDisplayName> in AppxManifest.xml"
    assert pub_disp.text == __publisher__
    dst.write_bytes(src.read_bytes())


def _find_tool(candidates: list[str]) -> str | None:
    for c in candidates:
        p = Path(c)
        if p.is_file():
            return str(p)
        found = shutil.which(c)
        if found:
            return found
    return None


def _compile_launcher_binary(out_exe: Path) -> Path:
    out_exe.parent.mkdir(parents=True, exist_ok=True)
    gcc = _find_tool(
        [
            "x86_64-w64-mingw32-gcc",
            r"C:\msys64\mingw64\bin\gcc.exe",
            r"C:\msys64\ucrt64\bin\gcc.exe",
            r"C:\ProgramData\mingw64\mingw64\bin\gcc.exe",
            r"C:\mingw64\bin\gcc.exe",
            "gcc",
        ]
    )
    windres = _find_tool(
        [
            "x86_64-w64-mingw32-windres",
            r"C:\msys64\mingw64\bin\windres.exe",
            r"C:\msys64\ucrt64\bin\windres.exe",
            r"C:\ProgramData\mingw64\mingw64\bin\windres.exe",
            r"C:\mingw64\bin\windres.exe",
            "windres",
        ]
    )
    if gcc and windres:
        res_obj = out_exe.parent / "_msix_launcher_res.o"
        try:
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
                    str(out_exe),
                    "-lshell32",
                    "-luser32",
                ],
                cwd=INSTALLER_DIR,
                check=True,
            )
        finally:
            res_obj.unlink(missing_ok=True)
        assert out_exe.is_file()
        return out_exe

    cl = _find_tool(["cl.exe", "cl"])
    rc = _find_tool(["rc.exe", "rc"])
    if sys.platform == "win32" and cl and rc:
        res_file = out_exe.parent / "_msix_launcher.res"
        obj_file = out_exe.parent / "_msix_launcher.obj"
        try:
            subprocess.run(
                [rc, "/nologo", "/fo", str(res_file), "launcher.rc"],
                cwd=INSTALLER_DIR,
                check=True,
            )
            subprocess.run(
                [
                    cl,
                    "/nologo",
                    "/O2",
                    "/W4",
                    "/DUNICODE",
                    "/D_UNICODE",
                    "/D_CRT_SECURE_NO_WARNINGS",
                    "/utf-8",
                    f"/Fo{obj_file}",
                    "launcher.c",
                    str(res_file),
                    "/link",
                    "/SUBSYSTEM:WINDOWS",
                    "shell32.lib",
                    "user32.lib",
                    f"/OUT:{out_exe}",
                ],
                cwd=INSTALLER_DIR,
                check=True,
            )
        finally:
            res_file.unlink(missing_ok=True)
            obj_file.unlink(missing_ok=True)
        assert out_exe.is_file()
        return out_exe

    raise RuntimeError(
        "Unable to compile MaruNote.exe: neither MinGW (gcc/windres) nor MSVC (cl/rc) found."
    )


def _ensure_windows_runtime(refresh_runtime: bool = False) -> Path:
    import build_offline_windows_installer as offline_builder

    rt = offline_builder.RUNTIME_DIR
    ready = (
        not refresh_runtime
        and (rt / "pythonw.exe").is_file()
        and (rt / "python312.dll").is_file()
        and (rt / "Lib" / "site-packages" / "PySide6").is_dir()
    )
    if not ready:
        wheels_dir = offline_builder._download_cached_inputs()
        offline_builder._extract_runtime_and_wheels(wheels_dir)
        offline_builder._prune_and_audit_runtime()
    return rt


def _copy_tree_no_pycache(src: Path, dst: Path) -> None:
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )


def _write_crlf_ascii_bat(path: Path, lines: list[str]) -> None:
    text = "\r\n".join(lines)
    raw = text.encode("ascii")
    path.write_bytes(raw)


def _find_windows_sdk_tool(exe_name: str) -> str | None:
    direct = shutil.which(exe_name)
    if direct:
        return direct
    for env_name in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_name)
        if not base:
            continue
        bin_root = Path(base) / "Windows Kits" / "10" / "bin"
        if not bin_root.is_dir():
            continue
        for sdk_ver in sorted(bin_root.glob("10.*"), reverse=True):
            cand = sdk_ver / "x64" / exe_name
            if cand.is_file():
                return str(cand)
    return None


_OPC_RESERVED_NAMES = {"_rels", "[content_types].xml", "appxblockmap.xml", "appxsignature.p7x", "appxmetadata"}
_WIN_RESERVED_STEMS = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def _assert_msix_stage_opc_clean(stage_dir: Path) -> None:
    violations: list[str] = []
    for item in sorted(stage_dir.rglob("*")):
        rel = item.relative_to(stage_dir)
        for part in rel.parts:
            low = part.lower()
            stem = low.split(".", 1)[0]
            reasons: list[str] = []
            if low in _OPC_RESERVED_NAMES:
                reasons.append("opc_reserved")
            if "[" in part or "]" in part:
                reasons.append("brackets")
            if part.startswith((".", " ")) or part.endswith((".", " ")):
                reasons.append("edge_dot_or_space")
            if stem in _WIN_RESERVED_STEMS:
                reasons.append("windows_reserved")
            if reasons:
                violations.append(f"{rel.as_posix()} ({', '.join(reasons)})")
                break
    if violations:
        preview = "\n  ".join(violations[:20])
        raise RuntimeError(
            f"MSIX stage contains {len(violations)} OPC/MakeAppx-incompatible path(s):\n  {preview}"
        )


def _strip_priconfig_packaging(priconfig_path: Path) -> None:
    tree = ET.parse(priconfig_path)
    root = tree.getroot()
    if root.tag.startswith("{") and "}" in root.tag:
        ns_uri = root.tag[1:root.tag.index("}")]
        ET.register_namespace("", ns_uri)
    for child in list(root):
        if child.tag.rsplit("}", 1)[-1].lower() == "packaging":
            root.remove(child)
    tree.write(priconfig_path, encoding="utf-8", xml_declaration=True)


def _pack_msix_with_sdk(stage_dir: Path, out_msix: Path) -> bool:
    makepri = _find_windows_sdk_tool("makepri.exe")
    makeappx = _find_windows_sdk_tool("makeappx.exe")
    if not makepri or not makeappx:
        return False

    stage_dir = stage_dir.resolve()
    out_msix = out_msix.resolve()
    _assert_msix_stage_opc_clean(stage_dir)

    out_msix.parent.mkdir(parents=True, exist_ok=True)
    for stale_pri in stage_dir.glob("resources*.pri"):
        stale_pri.unlink(missing_ok=True)

    with tempfile.TemporaryDirectory(prefix="maru_pri_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str).resolve()
        priconfig = tmp_dir / "priconfig.xml"
        pri_root = tmp_dir / "pri_root"
        pri_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(stage_dir / "AppxManifest.xml", pri_root / "AppxManifest.xml")
        shutil.copytree(stage_dir / "Assets", pri_root / "Assets")

        subprocess.run(
            [makepri, "createconfig", "/cf", str(priconfig), "/dq", "ko-KR", "/o"],
            check=True,
        )
        _strip_priconfig_packaging(priconfig)
        subprocess.run(
            [
                makepri,
                "new",
                "/pr",
                str(pri_root),
                "/cf",
                str(priconfig),
                "/mn",
                str(pri_root / "AppxManifest.xml"),
                "/of",
                str(stage_dir / "resources.pri"),
                "/o",
            ],
            check=True,
        )

    generated_pris = sorted(p.name for p in stage_dir.glob("resources*.pri"))
    if generated_pris != ["resources.pri"]:
        raise RuntimeError(f"Expected single resources.pri, found: {generated_pris}")

    subprocess.run(
        [makeappx, "pack", "/d", str(stage_dir), "/p", str(out_msix), "/o"],
        check=True,
    )
    print(f"MSIX PACKAGE READY: {out_msix} ({out_msix.stat().st_size:,} bytes)")
    return True


def stage_msix_payload(
    pack_root: Path,
    out_zip: Path | None = None,
    refresh_runtime: bool = False,
) -> Path:
    if pack_root.exists():
        shutil.rmtree(pack_root)
    stage_dir = pack_root / "stage"
    stage_dir.mkdir(parents=True, exist_ok=True)

    runtime_src = _ensure_windows_runtime(refresh_runtime=refresh_runtime)
    _validate_and_sync_manifest(MANIFEST_SRC, stage_dir / "AppxManifest.xml")

    assets_dst = stage_dir / "Assets"
    assets_dst.mkdir(parents=True, exist_ok=True)
    for png in sorted(MSIX_ASSETS_DIR.glob("*.png")):
        shutil.copy2(png, assets_dst / png.name)

    _compile_launcher_binary(stage_dir / "MaruNote.exe")

    for root_file in (
        "main.py",
        "sample_welcome.md",
        "README.md",
        "LICENSE",
        "THIRD_PARTY_LICENSES.txt",
        "PRIVACY.md",
    ):
        src_file = ROOT / root_file
        assert src_file.is_file(), f"Missing required MSIX root file: {src_file}"
        shutil.copy2(src_file, stage_dir / root_file)

    shutil.copy2(ROOT / "assets" / "maru_note.ico", assets_dst / "maru_note.ico")
    shutil.copy2(ROOT / "assets" / "maru_note.svg", assets_dst / "maru_note.svg")

    md_dst = stage_dir / "md_editor"
    md_dst.mkdir(parents=True, exist_ok=True)
    for py_file in sorted((ROOT / "md_editor").glob("*.py")):
        shutil.copy2(py_file, md_dst / py_file.name)

    _copy_tree_no_pycache(runtime_src, stage_dir / "runtime")
    shutil.rmtree(
        stage_dir / "runtime" / "Lib" / "site-packages" / "docx" / "templates" / "default-docx-template",
        ignore_errors=True,
    )
    _assert_msix_stage_opc_clean(stage_dir)
    _write_crlf_ascii_bat(pack_root / "pack_msix.bat", PACK_MSIX_BAT_LINES)

    if out_zip is not None:
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        zip_prefix = f"MaruNote-MSIX-Stage-{__version__}"
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for item in sorted(pack_root.rglob("*")):
                if item.is_file():
                    arc = f"{zip_prefix}/{item.relative_to(pack_root).as_posix()}"
                    zf.write(item, arc)
        print(f"MSIX STAGE ZIP READY: {out_zip} ({out_zip.stat().st_size:,} bytes)")

    return stage_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Maru Note MSIX assets and Store package.")
    parser.add_argument(
        "--skip-stage-zip",
        action="store_true",
        help="Generate MSIX PNG assets and Store listing icon only; skip runtime staging and packaging.",
    )
    parser.add_argument(
        "--refresh-runtime",
        action="store_true",
        help="Re-download and re-extract Windows x64 embeddable runtime and wheels.",
    )
    parser.add_argument(
        "--out-zip",
        type=Path,
        default=OUT_STAGE_ZIP,
        help=f"Output Windows MSIX stage zip path (default: {OUT_STAGE_ZIP}).",
    )
    parser.add_argument(
        "--out-msix",
        type=Path,
        default=OUT_MSIX_DEFAULT,
        help=f"Output .msix file when Windows SDK tools are available (default: {OUT_MSIX_DEFAULT}).",
    )
    args = parser.parse_args(argv)

    written = generate_msix_assets()
    print(f"Generated {len(written)} MSIX/Store PNG assets in {MSIX_ASSETS_DIR} and {STORE_LISTING_DIR}.")
    if args.skip_stage_zip:
        return 0

    stage_dir = stage_msix_payload(
        pack_root=OUT_STAGE_DIR,
        out_zip=args.out_zip,
        refresh_runtime=args.refresh_runtime,
    )
    if sys.platform == "win32":
        packed = _pack_msix_with_sdk(stage_dir, args.out_msix)
        if not packed:
            raise RuntimeError("Windows SDK makepri.exe/makeappx.exe not found; cannot build .msix")
    else:
        print(
            "Windows SDK tools (makepri.exe, makeappx.exe) are Windows-only; "
            f"upload/extract {args.out_zip} on Windows and run pack_msix.bat or use GitHub Actions."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
