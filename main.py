"""Entry point for Maru Note (마루 노트) desktop Markdown viewer and editor."""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

_APP_ROOT = str(Path(__file__).resolve().parent)
if _APP_ROOT not in sys.path:
    sys.path.insert(0, _APP_ROOT)

_DLL_DIR_HANDLES: list[object] = []
if sys.platform.startswith("win") and hasattr(os, "add_dll_directory"):
    for _dll_rel in ("runtime", os.path.join("runtime", "Lib", "site-packages", "PySide6")):
        _dll_dir = Path(_APP_ROOT) / _dll_rel
        if _dll_dir.is_dir():
            try:
                _DLL_DIR_HANDLES.append(os.add_dll_directory(str(_dll_dir)))
            except OSError:
                pass


def _report_startup_error(exc: BaseException) -> None:
    tb = traceback.format_exc()
    log_candidates = [
        Path(__file__).resolve().parent / "maru_note_error.log",
        Path(tempfile.gettempdir()) / "maru_note_error.log",
    ]
    saved_log: Path | None = None
    for candidate in log_candidates:
        try:
            candidate.write_text(tb, encoding="utf-8")
            saved_log = candidate
            break
        except OSError:
            continue

    if sys.stderr is not None:
        print(tb, file=sys.stderr)
    if sys.platform.startswith("win"):
        try:
            import ctypes

            log_hint = f"\n\n오류 로그 파일:\n{saved_log}" if saved_log else ""
            msg = f"Maru Note 실행 중 오류가 발생했습니다:\n{exc}{log_hint}"
            ctypes.windll.user32.MessageBoxW(None, msg, "Maru Note 실행 오류", 0x10)
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    from PySide6.QtWidgets import QApplication

    from md_editor import __app_name__, __publisher__, __version__
    from md_editor.app import MainWindow
    from md_editor.icons import (
        apply_windows_window_icon,
        make_app_icon,
        set_windows_app_user_model_id,
    )
    from md_editor.settings_manager import SettingsManager
    from md_editor.single_instance import SingleInstanceManager

    args = argv if argv is not None else sys.argv[1:]
    initial_files: list[Path] = []
    for raw_arg in args:
        if raw_arg.startswith("-"):
            continue
        candidate = Path(raw_arg)
        if candidate.exists() and candidate.is_file():
            initial_files.append(candidate.resolve())

    set_windows_app_user_model_id("MaruNote.MarkdownEditor")
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__publisher__)
    app.setWindowIcon(make_app_icon())

    single = SingleInstanceManager()
    if single.try_send_to_existing([str(p) for p in initial_files]):
        return 0
    single.start_server()

    settings = SettingsManager()
    window = MainWindow(
        settings=settings,
        initial_file=initial_files[0] if initial_files else None,
        initial_files=initial_files,
    )
    single.files_received.connect(window.handle_external_open_requests)
    app.aboutToQuit.connect(single.close)
    window.show()
    apply_windows_window_icon(window)
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        _report_startup_error(exc)
        raise SystemExit(1)
