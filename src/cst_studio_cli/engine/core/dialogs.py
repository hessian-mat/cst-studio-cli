from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .process import pid_alive

_IS_WINDOWS = platform.system() == "Windows"

if _IS_WINDOWS:
    import ctypes
    import ctypes.wintypes as wintypes

    _user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[attr-defined]
    _WM_CLOSE = 0x0010
    _BM_CLICK = 0x00F5

    def _get_window_text(hwnd: int) -> str:
        length = _user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def _get_class_name(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _get_window_pid(hwnd: int) -> int:
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _get_child_texts(hwnd: int) -> list[str]:
        texts: list[str] = []

        @_WNDENUMPROC
        def _cb(child_hwnd: int, _: int) -> bool:
            text = _get_window_text(child_hwnd)
            if text:
                texts.append(text)
            return True

        _user32.EnumChildWindows(hwnd, _cb, 0)
        return texts

    def _click_button(hwnd: int, button_text: str = "OK") -> bool:
        found = [False]
        target = button_text.strip().lower()

        @_WNDENUMPROC
        def _cb(child_hwnd: int, _: int) -> bool:
            if "Button" not in _get_class_name(child_hwnd):
                return True
            raw_text = _get_window_text(child_hwnd).strip()
            text = raw_text.lower()
            if text == target or text.lstrip("&") == target:
                _user32.SendMessageW(child_hwnd, _BM_CLICK, 0, 0)
                found[0] = True
                return False
            return True

        _user32.EnumChildWindows(hwnd, _cb, 0)
        if not found[0] and target == "ok":
            ok_hwnd = _user32.GetDlgItem(hwnd, 1)
            if ok_hwnd:
                _user32.SendMessageW(ok_hwnd, _BM_CLICK, 0, 0)
                found[0] = True
        return found[0]

    def _try_dismiss(hwnd: int) -> str:
        for label in ("OK", "Yes", "Continue", "Accept", "Close"):
            if _click_button(hwnd, label):
                return f"clicked_{label.lower()}"
        _user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
        return "closed"


_CST_MAIN_WINDOW_KEYWORDS = (
    "cst studio suite",
    "cst design environment",
    "cst microwave studio -",
    "cst em studio -",
)

_CST_DIALOG_PATTERNS = (
    "Results May Get Incompatible",
    "History Error",
    "Solver Error",
    "CST Error",
    "CST Warning",
    "Frequency Range",
    "Port Properties",
    "Mesh Properties",
    "Boundary Conditions",
    "Units",
)


def _is_cst_main_window(title: str) -> bool:
    lowered = title.lower()
    return any(keyword in lowered for keyword in _CST_MAIN_WINDOW_KEYWORDS)


def is_supported() -> bool:
    return _IS_WINDOWS


def find_cst_dialogs() -> list[dict[str, Any]]:
    if not _IS_WINDOWS:
        return []
    cst_pids: set[int] = set()
    main_hwnds: set[int] = set()

    @_WNDENUMPROC
    def _find_main(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if _is_cst_main_window(_get_window_text(hwnd)):
            cst_pids.add(_get_window_pid(hwnd))
            main_hwnds.add(hwnd)
        return True

    _user32.EnumWindows(_find_main, 0)

    dialogs: list[dict[str, Any]] = []
    seen: set[int] = set()

    @_WNDENUMPROC
    def _find_dialogs(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if hwnd in main_hwnds or hwnd in seen:
            return True
        title = _get_window_text(hwnd)
        if not title:
            return True
        pid = _get_window_pid(hwnd)
        matched_by: str | None = None
        if pid in cst_pids:
            matched_by = "cst_process"
        if matched_by is None:
            lowered = title.lower()
            for pattern in _CST_DIALOG_PATTERNS:
                if pattern.lower() in lowered:
                    matched_by = "title_pattern"
                    break
        if matched_by is not None:
            child_texts = _get_child_texts(hwnd)
            dialogs.append(
                {
                    "hwnd": hwnd,
                    "title": title,
                    "class": _get_class_name(hwnd),
                    "texts": child_texts,
                    "full_text": "\n".join(child_texts),
                    "match": matched_by,
                }
            )
            seen.add(hwnd)
        return True

    _user32.EnumWindows(_find_dialogs, 0)
    return dialogs


def dismiss_cst_dialogs() -> list[dict[str, Any]]:
    if not _IS_WINDOWS:
        return []
    dialogs = find_cst_dialogs()
    dismissed: list[dict[str, Any]] = []
    for dialog in dialogs:
        entry = dict(dialog)
        hwnd = entry.pop("hwnd", None)
        entry["action"] = _try_dismiss(hwnd) if hwnd is not None else "closed"
        dismissed.append(entry)
    return dismissed



def _state_dir() -> Path:
    return Path(tempfile.gettempdir()) / "cst-studio-cli"


def _state_path() -> Path:
    return _state_dir() / "dialogs_watcher.json"


def _log_path() -> Path:
    return _state_dir() / "dialogs_watcher.log"


def _read_state() -> dict[str, Any] | None:
    path = _state_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _as_pid(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def watcher_status() -> dict[str, Any]:
    state = _read_state()
    if not state:
        return {"running": False, "pid": None, "log_path": None}
    pid = _as_pid(state.get("pid"))
    running = bool(pid is not None and pid_alive(pid))
    return {"running": running, "pid": pid, "log_path": state.get("log_path")}


def start_watcher(poll_interval: float = 0.5) -> dict[str, Any]:
    if poll_interval <= 0:
        raise ValueError("poll_interval_seconds must be positive")
    status = watcher_status()
    if status["running"]:
        return {
            "started": False,
            "already_running": True,
            "pid": status["pid"],
            "log_path": status["log_path"],
        }
    state_dir = _state_dir()
    state_dir.mkdir(parents=True, exist_ok=True)
    log_path = _log_path()
    try:
        log_path.write_text("", encoding="utf-8")
    except OSError:
        pass
    command = [
        sys.executable,
        "-m",
        "cst_studio_cli.engine.core.dialogs",
        str(float(poll_interval)),
        str(log_path),
    ]
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
        if creationflags:
            kwargs["creationflags"] = creationflags
    else:
        kwargs["start_new_session"] = True
    process = subprocess.Popen(command, **kwargs)
    state = {
        "pid": process.pid,
        "log_path": str(log_path),
        "poll_interval": float(poll_interval),
        "started_at": time.time(),
    }
    try:
        _state_path().write_text(
            json.dumps(state, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass
    return {
        "started": True,
        "already_running": False,
        "pid": process.pid,
        "log_path": str(log_path),
        "poll_interval": float(poll_interval),
    }


def _terminate_process(pid: int) -> bool:
    try:
        import psutil

        process = psutil.Process(pid)
        process.terminate()
        try:
            process.wait(timeout=2.0)
        except psutil.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.0)
        return True
    except Exception:  # noqa: BLE001
        try:
            os.kill(pid, 15)
            return True
        except Exception:  # noqa: BLE001
            return False


def stop_watcher() -> dict[str, Any]:
    state = _read_state()
    log_path = (
        Path(str(state.get("log_path")))
        if state and state.get("log_path")
        else _log_path()
    )
    pid = _as_pid(state.get("pid")) if state else None
    was_running = bool(pid is not None and pid_alive(pid))
    stopped = bool(was_running and pid is not None and _terminate_process(pid))
    entries: list[dict[str, Any]] = []
    if log_path.is_file():
        try:
            for line in log_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(entry, dict):
                    entries.append(entry)
        except OSError:
            pass
    for path in (_state_path(), log_path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    return {
        "stopped": stopped,
        "was_running": was_running,
        "pid": pid,
        "dismissed_count": len(entries),
        "log": entries,
    }


def run_watcher_daemon(
    poll_interval: float = 0.5, log_path: str | Path | None = None
) -> None:
    path = Path(log_path) if log_path else _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    interval = max(float(poll_interval), 0.05)
    while True:
        try:
            dismissed = dismiss_cst_dialogs()
        except Exception:  # noqa: BLE001
            dismissed = []
        if dismissed:
            try:
                with path.open("a", encoding="utf-8") as handle:
                    for entry in dismissed:
                        record = dict(entry)
                        record.setdefault("timestamp", time.time())
                        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError:
                pass
        time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    poll_interval = float(args[0]) if args else 0.5
    log_path = args[1] if len(args) > 1 else None
    run_watcher_daemon(poll_interval, log_path)
    return 0


__all__ = [
    "dismiss_cst_dialogs",
    "find_cst_dialogs",
    "is_supported",
    "main",
    "run_watcher_daemon",
    "start_watcher",
    "stop_watcher",
    "watcher_status",
]

if __name__ == "__main__":
    raise SystemExit(main())
