"""
Per-user storage for the desktop app: settings, the Baidu login (BDUSS) and logs.

Nothing here lives in the install folder. On Windows the data folder is
%APPDATA%\\贴吧时光机; set TIEBA_APP_DATA_DIR to use another folder (tests, portable use).
Archives go to Documents\\贴吧时光机 unless the user picks another folder.
"""

import json
import os
import re
import sys
import threading
import time

APP_NAME = "贴吧时光机"
APP_DATA_ENV = "TIEBA_APP_DATA_DIR"
SETTINGS_FILE = "settings.json"
AUTH_FILE = "tieba_auth.json"
SOURCES_FILE = "sources.json"

_lock = threading.Lock()


def app_data_dir() -> str:
    override = os.environ.get(APP_DATA_ENV)
    if override:
        base = override
    elif sys.platform == "win32":
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~/Library/Application Support"), APP_NAME)
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), APP_NAME)
    os.makedirs(base, exist_ok=True)
    return base


def auth_file() -> str:
    return os.path.join(app_data_dir(), AUTH_FILE)


def sources_file() -> str:
    return os.path.join(app_data_dir(), SOURCES_FILE)


def logs_dir() -> str:
    path = os.path.join(app_data_dir(), "logs")
    os.makedirs(path, exist_ok=True)
    return path


def documents_dir() -> str:
    """The user's Documents folder, following a redirected (e.g. OneDrive) location on Windows."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            import uuid

            # FOLDERID_Documents
            guid = uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            fid = GUID(guid.fields[0], guid.fields[1], guid.fields[2],
                       (ctypes.c_ubyte * 8).from_buffer_copy(guid.bytes[8:]))
            out = ctypes.c_wchar_p()
            shell32 = ctypes.windll.shell32
            if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                if path:
                    return path
        except (OSError, AttributeError, ValueError):
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def default_archives_dir() -> str:
    return os.path.join(documents_dir(), APP_NAME)


# ── Settings ──────────────────────────────────────────────────


def _read_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        print(f"[WARN] Could not read {path}: {exc}", file=sys.stderr)
        return default


def _write_json(path: str, data):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_settings() -> dict:
    with _lock:
        data = _read_json(os.path.join(app_data_dir(), SETTINGS_FILE), {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("archives_dir", default_archives_dir())
    return data


def save_settings(updates: dict) -> dict:
    with _lock:
        path = os.path.join(app_data_dir(), SETTINGS_FILE)
        data = _read_json(path, {})
        if not isinstance(data, dict):
            data = {}
        data.update(updates)
        _write_json(path, data)
    return load_settings()


def archives_dir() -> str:
    return load_settings()["archives_dir"]


def load_extra_sources() -> list[str]:
    data = _read_json(sources_file(), [])
    return [s for s in data if isinstance(s, str)] if isinstance(data, list) else []


def save_extra_sources(paths: list[str]):
    with _lock:
        _write_json(sources_file(), list(paths))


# ── Login (BDUSS) ─────────────────────────────────────────────

_BDUSS_IN_COOKIE = re.compile(r"(?:^|[;\s])BDUSS=([^;\s]+)")


def normalize_bduss(text: str) -> str:
    """Accept a bare BDUSS value or a pasted cookie string (``BDUSS=...; other=...``)."""
    text = (text or "").strip().strip('"').strip("'")
    match = _BDUSS_IN_COOKIE.search(text)
    if match:
        return match.group(1)
    if text.startswith("BDUSS"):
        text = text.split("=", 1)[-1] if "=" in text else text[len("BDUSS"):]
    return text.strip().strip(";").strip()


def looks_like_bduss(value: str) -> bool:
    return 40 <= len(value) <= 1024 and re.fullmatch(r"[A-Za-z0-9~\-_.%]+", value) is not None


def read_auth() -> dict:
    data = _read_json(auth_file(), {})
    return data if isinstance(data, dict) else {}


def has_bduss() -> bool:
    return bool(read_auth().get("BDUSS"))


def save_bduss(bduss: str, user: str = "", verified: bool = True):
    payload = {
        "BDUSS": bduss,
        "user": user,
        "verified": verified,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _lock:
        _write_json(auth_file(), payload)


def clear_bduss():
    with _lock:
        try:
            os.remove(auth_file())
        except FileNotFoundError:
            pass
