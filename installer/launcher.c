/*
 * Native Windows launcher for Maru Note (마루 노트).
 *
 * Hosts runtime\python312.dll directly in-process via Py_Main so Windows
 * Task Manager displays "Maru Note" / "MaruNote.exe" with its icon and live
 * memory usage instead of hiding behind an external pythonw.exe child process.
 * Falls back cleanly to pythonw.exe / .venv / run.bat when run outside the
 * packaged offline runtime layout.
 */

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <stdlib.h>
#include <wchar.h>

typedef int (*PyMainFn)(int argc, wchar_t **argv);

static int file_exists_w(const wchar_t *path) {
    DWORD attrs = GetFileAttributesW(path);
    return attrs != INVALID_FILE_ATTRIBUTES && !(attrs & FILE_ATTRIBUTE_DIRECTORY);
}

static int dir_exists_w(const wchar_t *path) {
    DWORD attrs = GetFileAttributesW(path);
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY);
}

static void join_path_w(wchar_t *out, size_t cap, const wchar_t *base, const wchar_t *rel) {
    size_t blen = wcslen(base);
    size_t rlen = wcslen(rel);
    while (blen > 0 && (base[blen - 1] == L'\\' || base[blen - 1] == L'/')) {
        blen--;
    }
    while (rlen > 0 && (*rel == L'\\' || *rel == L'/')) {
        rel++;
        rlen--;
    }
    if (blen + 1 + rlen + 1 > cap) {
        out[0] = L'\0';
        return;
    }
    wmemcpy(out, base, blen);
    out[blen] = L'\\';
    wmemcpy(out + blen + 1, rel, rlen);
    out[blen + 1 + rlen] = L'\0';
}

static void prepend_path_env_w(const wchar_t *dir1, const wchar_t *dir2) {
    DWORD old_len = GetEnvironmentVariableW(L"PATH", NULL, 0);
    size_t d1 = wcslen(dir1);
    size_t d2 = dir2 ? wcslen(dir2) : 0;
    size_t total = d1 + 1 + (d2 ? d2 + 1 : 0) + (old_len ? old_len : 1) + 4;
    wchar_t *buf = (wchar_t *)calloc(total, sizeof(wchar_t));
    if (!buf) {
        return;
    }
    size_t pos = 0;
    wmemcpy(buf + pos, dir1, d1);
    pos += d1;
    if (d2 > 0) {
        buf[pos++] = L';';
        wmemcpy(buf + pos, dir2, d2);
        pos += d2;
    }
    if (old_len > 1) {
        buf[pos++] = L';';
        DWORD copied = GetEnvironmentVariableW(L"PATH", buf + pos, old_len);
        pos += copied;
    }
    buf[pos] = L'\0';
    SetEnvironmentVariableW(L"PATH", buf);
    free(buf);
}

static int append_wchars(wchar_t **buf, size_t *len, size_t *cap, const wchar_t *src, size_t count) {
    if (*len + count + 1 > *cap) {
        size_t new_cap = (*cap == 0 ? 512 : *cap * 2);
        while (new_cap < *len + count + 1) {
            new_cap *= 2;
        }
        wchar_t *grown = (wchar_t *)realloc(*buf, new_cap * sizeof(wchar_t));
        if (!grown) {
            return 0;
        }
        *buf = grown;
        *cap = new_cap;
    }
    wmemcpy(*buf + *len, src, count);
    *len += count;
    (*buf)[*len] = L'\0';
    return 1;
}

static int append_quoted_arg(wchar_t **buf, size_t *len, size_t *cap, const wchar_t *arg) {
    int need_quotes = (*arg == L'\0');
    for (const wchar_t *p = arg; *p; p++) {
        if (*p == L' ' || *p == L'\t' || *p == L'"') {
            need_quotes = 1;
            break;
        }
    }
    if (!need_quotes) {
        return append_wchars(buf, len, cap, arg, wcslen(arg));
    }
    if (!append_wchars(buf, len, cap, L"\"", 1)) {
        return 0;
    }
    size_t backslashes = 0;
    for (const wchar_t *p = arg; *p; p++) {
        if (*p == L'\\') {
            backslashes++;
        } else if (*p == L'"') {
            for (size_t i = 0; i < backslashes * 2 + 1; i++) {
                if (!append_wchars(buf, len, cap, L"\\", 1)) {
                    return 0;
                }
            }
            backslashes = 0;
            if (!append_wchars(buf, len, cap, L"\"", 1)) {
                return 0;
            }
        } else {
            for (size_t i = 0; i < backslashes; i++) {
                if (!append_wchars(buf, len, cap, L"\\", 1)) {
                    return 0;
                }
            }
            backslashes = 0;
            if (!append_wchars(buf, len, cap, p, 1)) {
                return 0;
            }
        }
    }
    for (size_t i = 0; i < backslashes * 2; i++) {
        if (!append_wchars(buf, len, cap, L"\\", 1)) {
            return 0;
        }
    }
    return append_wchars(buf, len, cap, L"\"", 1);
}

static int launch_fallback_python(
    const wchar_t *exe_dir,
    const wchar_t *main_py,
    int orig_argc,
    wchar_t **orig_argv
) {
    const wchar_t *candidates[] = {
        L"runtime\\pythonw.exe",
        L"runtime\\python.exe",
        L".venv\\Scripts\\pythonw.exe",
        L".venv\\Scripts\\python.exe",
    };
    wchar_t py_exe[4096];
    int found = 0;
    for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); i++) {
        join_path_w(py_exe, 4096, exe_dir, candidates[i]);
        if (file_exists_w(py_exe)) {
            found = 1;
            break;
        }
    }

    wchar_t *cmd = NULL;
    size_t cmd_len = 0;
    size_t cmd_cap = 0;

    if (found) {
        if (!append_quoted_arg(&cmd, &cmd_len, &cmd_cap, py_exe) ||
            !append_wchars(&cmd, &cmd_len, &cmd_cap, L" ", 1) ||
            !append_quoted_arg(&cmd, &cmd_len, &cmd_cap, main_py)) {
            free(cmd);
            return 1;
        }
    } else {
        wchar_t run_bat[4096];
        join_path_w(run_bat, 4096, exe_dir, L"run.bat");
        if (!file_exists_w(run_bat)) {
            free(cmd);
            MessageBoxW(
                NULL,
                L"Maru Note 실행 환경(runtime\\python312.dll 또는 run.bat)을 찾을 수 없습니다.",
                L"Maru Note 실행 오류",
                MB_OK | MB_ICONERROR
            );
            return 1;
        }
        if (!append_wchars(&cmd, &cmd_len, &cmd_cap, L"cmd.exe /c ", 11) ||
            !append_quoted_arg(&cmd, &cmd_len, &cmd_cap, run_bat)) {
            free(cmd);
            return 1;
        }
    }

    for (int i = 1; i < orig_argc; i++) {
        if (!append_wchars(&cmd, &cmd_len, &cmd_cap, L" ", 1) ||
            !append_quoted_arg(&cmd, &cmd_len, &cmd_cap, orig_argv[i])) {
            free(cmd);
            return 1;
        }
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);

    BOOL ok = CreateProcessW(
        NULL,
        cmd,
        NULL,
        NULL,
        FALSE,
        CREATE_NO_WINDOW,
        NULL,
        exe_dir,
        &si,
        &pi
    );
    free(cmd);
    if (!ok) {
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, PWSTR lpCmdLine, int nCmdShow) {
    (void)hInstance;
    (void)hPrevInstance;
    (void)lpCmdLine;
    (void)nCmdShow;

    wchar_t exe_path[4096];
    DWORD len = GetModuleFileNameW(NULL, exe_path, 4096);
    if (len == 0 || len >= 4096) {
        return 1;
    }

    wchar_t exe_dir[4096];
    wcscpy(exe_dir, exe_path);
    wchar_t *last_sep = NULL;
    for (wchar_t *p = exe_dir; *p; p++) {
        if (*p == L'\\' || *p == L'/') {
            last_sep = p;
        }
    }
    if (last_sep) {
        *last_sep = L'\0';
    }

    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE", L"1");
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");

    wchar_t main_py[4096];
    wchar_t runtime_dir[4096];
    wchar_t pyside_dir[4096];
    wchar_t py_dll[4096];
    join_path_w(main_py, 4096, exe_dir, L"main.py");
    join_path_w(runtime_dir, 4096, exe_dir, L"runtime");
    join_path_w(pyside_dir, 4096, runtime_dir, L"Lib\\site-packages\\PySide6");
    join_path_w(py_dll, 4096, runtime_dir, L"python312.dll");

    int orig_argc = 0;
    wchar_t **orig_argv = CommandLineToArgvW(GetCommandLineW(), &orig_argc);
    if (!orig_argv || orig_argc < 1) {
        return 1;
    }
    if (orig_argc <= 1) {
        SetCurrentDirectoryW(exe_dir);
    }

    if (file_exists_w(py_dll) && file_exists_w(main_py)) {
        SetDllDirectoryW(runtime_dir);
        prepend_path_env_w(runtime_dir, dir_exists_w(pyside_dir) ? pyside_dir : NULL);

        HMODULE hPy = LoadLibraryExW(py_dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (!hPy) {
            hPy = LoadLibraryW(py_dll);
        }
        if (hPy) {
            FARPROC raw_proc = GetProcAddress(hPy, "Py_Main");
            if (raw_proc) {
                PyMainFn py_main = (PyMainFn)(void *)raw_proc;
                int new_argc = orig_argc + 1;
                wchar_t **new_argv = (wchar_t **)calloc((size_t)new_argc + 1, sizeof(wchar_t *));
                if (new_argv) {
                    new_argv[0] = exe_path;
                    new_argv[1] = main_py;
                    for (int i = 1; i < orig_argc; i++) {
                        new_argv[i + 1] = orig_argv[i];
                    }
                    new_argv[new_argc] = NULL;
                    int rc = py_main(new_argc, new_argv);
                    free(new_argv);
                    LocalFree(orig_argv);
                    return rc;
                }
            }
        }
    }

    int fallback_rc = launch_fallback_python(exe_dir, main_py, orig_argc, orig_argv);
    LocalFree(orig_argv);
    return fallback_rc;
}
