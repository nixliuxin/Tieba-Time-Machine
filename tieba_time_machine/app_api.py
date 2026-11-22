"""
Desktop-app endpoints (/api/app/*): login setup, settings and archive jobs.

Mounted by server/main.py only in app mode (TIEBA_APP_MODE=1, set by `tieba gui`).
Error responses carry a short English `code`; the frontend shows the matching
Chinese message. The BDUSS value is accepted here but never returned.
"""

import os
import sys
import tempfile
import threading
import time

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from . import appdata, jobs

APP_HEADER = "X-Tieba-App"


def _require_app_header(x_tieba_app: str | None = Header(default=None)):
    # A custom header cannot be sent cross-origin without a CORS preflight, which
    # app mode never grants, so other websites cannot drive these endpoints.
    if x_tieba_app != "1":
        raise HTTPException(403, {"code": "forbidden", "detail": f"missing {APP_HEADER} header"})


router = APIRouter(prefix="/api/app", dependencies=[Depends(_require_app_header)])

_reload_archives = None   # set by server/main.py
_gui = None               # set by tieba_time_machine/gui.py when a native window exists
_quit = None              # set by gui.py: callable that shuts the app down
runner = jobs.JobRunner()

_baidu_lock = threading.Lock()
_baidu = {"state": "idle", "user": "", "error": None}


def bind(reload_archives):
    """Called by server/main.py: how to rescan archive folders after changes."""
    global _reload_archives
    _reload_archives = reload_archives
    runner.on_archives_changed = reload_archives


def bind_gui(bridge, quit_app=None):
    global _gui, _quit
    _gui = bridge
    _quit = quit_app


def archive_sources() -> list[str]:
    """Folders the reader scans in app mode: the library folder first, then extras.

    The library is found only by its folder path, so a moved or copied library shows
    up again once settings point at it. Extras ("open other archive") are remembered by path.
    """
    home = appdata.archives_dir()
    try:
        os.makedirs(home, exist_ok=True)
    except OSError:
        pass  # e.g. an unplugged disk; the status reports it as missing
    extras = [s for s in appdata.load_extra_sources() if _norm(s) != _norm(home)]
    return [home, *extras]


def save_extra_sources(sources: list[str]):
    home = _norm(appdata.archives_dir())
    appdata.save_extra_sources([s for s in sources if _norm(s) != home])


def is_archives_dir(path: str) -> bool:
    return _norm(path) == _norm(appdata.archives_dir())


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _reload():
    if _reload_archives:
        _reload_archives()


def _auth_summary() -> dict:
    auth = appdata.read_auth()
    return {
        "configured": bool(auth.get("BDUSS")),
        "user": auth.get("user") or "",
        "verified": bool(auth.get("verified", True)),
        "saved_at": auth.get("saved_at"),
    }


# ── Status ────────────────────────────────────────────────────


def _version() -> str:
    from . import stages

    try:
        import tomllib
        with open(os.path.join(stages.resource_root(), "pyproject.toml"), "rb") as f:
            return tomllib.load(f)["project"]["version"]
    except (OSError, KeyError, ValueError):
        pass
    try:
        from importlib.metadata import version
        return version("tieba-time-machine")
    except Exception:
        return ""


@router.get("/status")
def app_status():
    return {
        "app": True,
        "version": _version(),
        "auth": _auth_summary(),
        "archives_dir": appdata.archives_dir(),
        "archives_dir_exists": os.path.isdir(appdata.archives_dir()),
        "default_archives_dir": appdata.default_archives_dir(),
        "native_window": _gui is not None,
        "baidu_login_available": bool(_gui and _gui.can_open_baidu_login()),
        "can_pick_folder": bool(_gui),
        "can_quit": _quit is not None and _gui is None,
        "par2_available": jobs.find_par2() is not None,
        "job": runner.status(),
    }


# ── Login (BDUSS) ─────────────────────────────────────────────


class AuthRequest(BaseModel):
    bduss: str
    skip_check: bool = False


@router.post("/auth")
def save_auth(req: AuthRequest):
    bduss = appdata.normalize_bduss(req.bduss)
    if not appdata.looks_like_bduss(bduss):
        raise HTTPException(400, {"code": "bduss_format", "detail": "this does not look like a BDUSS value"})
    if req.skip_check:
        appdata.save_bduss(bduss, user="", verified=False)
        return {"status": "saved_unverified", "auth": _auth_summary()}
    result = jobs.run_login_check(bduss)
    if result.get("status") == "ok":
        appdata.save_bduss(bduss, user=result.get("user", ""), verified=True)
    return {"status": result.get("status"), "detail": result.get("detail", ""), "auth": _auth_summary()}


@router.delete("/auth")
def clear_auth():
    appdata.clear_bduss()
    return {"auth": _auth_summary()}


def _on_baidu_cookie(bduss: str):
    """Called from the login window's watcher thread once a BDUSS cookie appears."""
    with _baidu_lock:
        _baidu.update(state="checking", error=None)
    result = jobs.run_login_check(bduss)
    with _baidu_lock:
        if result.get("status") == "ok":
            appdata.save_bduss(bduss, user=result.get("user", ""), verified=True)
            _baidu.update(state="ok", user=result.get("user", ""), error=None)
        else:
            _baidu.update(state="failed", error={"code": result.get("status"), "detail": result.get("detail", "")})


def _on_baidu_closed():
    with _baidu_lock:
        if _baidu["state"] == "waiting":
            _baidu.update(state="closed")


@router.post("/auth/baidu")
def open_baidu_login():
    if not (_gui and _gui.can_open_baidu_login()):
        raise HTTPException(409, {"code": "no_native_window", "detail": "the Baidu login window needs the desktop app"})
    with _baidu_lock:
        _baidu.update(state="waiting", user="", error=None)
    _gui.open_baidu_login(_on_baidu_cookie, _on_baidu_closed)
    return dict(_baidu)


@router.get("/auth/baidu")
def baidu_login_state():
    with _baidu_lock:
        state = dict(_baidu)
    state["auth"] = _auth_summary()
    return state


@router.delete("/auth/baidu")
def cancel_baidu_login():
    if _gui:
        _gui.close_baidu_login()
    with _baidu_lock:
        if _baidu["state"] in ("waiting", "checking"):
            _baidu.update(state="closed")
        return dict(_baidu)


# ── Settings ──────────────────────────────────────────────────


class SettingsRequest(BaseModel):
    archives_dir: str


@router.get("/settings")
def get_settings():
    return {"archives_dir": appdata.archives_dir(), "default_archives_dir": appdata.default_archives_dir()}


@router.put("/settings")
def update_settings(req: SettingsRequest):
    if runner.is_running():
        raise HTTPException(409, {"code": "job_running", "detail": "cannot move the archive folder during a job"})
    path = os.path.expandvars(os.path.expanduser(req.archives_dir.strip()))
    if not path or not os.path.isabs(path):
        raise HTTPException(400, {"code": "path_not_absolute", "detail": "use a full folder path"})
    path = os.path.abspath(path)
    try:
        os.makedirs(path, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, prefix=".write_test_", delete=True):
            pass
    except OSError as exc:
        raise HTTPException(400, {"code": "path_not_writable", "detail": str(exc)})
    # Only the path changes; nothing is moved. The new folder is simply rescanned.
    appdata.save_settings({"archives_dir": path})
    _reload()
    return get_settings()


# ── Other archive folders ("open other archive") ──────────────


@router.get("/sources")
def other_sources():
    """Folders added with "open other archive", and whether each one is still there."""
    items = []
    for path in appdata.load_extra_sources():
        if _norm(path) == _norm(appdata.archives_dir()):
            continue
        items.append({"path": path, "exists": os.path.isdir(path)})
    return {"items": items}


class RelocateRequest(BaseModel):
    old: str
    new: str


@router.post("/sources/relocate")
def relocate_source(req: RelocateRequest):
    """Relocate: point a remembered archive folder at where it lives now."""
    new = os.path.abspath(req.new.strip())
    if not os.path.isdir(new):
        raise HTTPException(400, {"code": "not_found", "detail": new})
    has_db = os.path.exists(os.path.join(new, "master.db"))
    has_sub = not has_db and any(os.path.exists(os.path.join(new, d, "master.db")) for d in os.listdir(new))
    if not (has_db or has_sub):
        raise HTTPException(400, {"code": "not_an_archive", "detail": new})
    extras = [new if _norm(e) == _norm(req.old) else e for e in appdata.load_extra_sources()]
    if all(_norm(e) != _norm(new) for e in extras):
        extras.append(new)
    deduped = []
    for e in extras:
        if all(_norm(e) != _norm(d) for d in deduped):
            deduped.append(e)
    save_extra_sources(deduped)
    _reload()
    return other_sources()


@router.post("/settings/pick-folder")
def pick_folder():
    if not _gui:
        raise HTTPException(409, {"code": "no_native_window", "detail": "folder picker needs the desktop app"})
    return {"path": _gui.pick_folder(appdata.archives_dir())}


class OpenFolderRequest(BaseModel):
    path: str | None = None
    select: bool = False  # show the folder selected in its parent ("show in folder")


def _inside_sources(target: str, extra: list[str] | None = None) -> bool:
    allowed = [_norm(s) for s in archive_sources()] + [_norm(e) for e in (extra or [])]
    t = _norm(target)
    return any(t == a or t.startswith(a + os.sep) for a in allowed)


@router.post("/open-folder")
def open_folder(req: OpenFolderRequest):
    import subprocess

    target = os.path.abspath(req.path) if req.path else appdata.archives_dir()
    if not _inside_sources(target, [appdata.logs_dir()]):
        raise HTTPException(400, {"code": "path_not_allowed", "detail": "only archive folders can be opened"})
    if not os.path.isdir(target):
        raise HTTPException(404, {"code": "not_found", "detail": target})
    if sys.platform == "win32":
        if req.select:
            subprocess.Popen(["explorer.exe", f"/select,{target}"])
        else:
            os.startfile(target)  # noqa: S606 - opens Explorer on a folder we just validated
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", target] if req.select else ["open", target])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(target) if req.select else target])
    return {"ok": True}


# ── Archives (the library list) ─────────────────────────────────


class ArchiveRequest(BaseModel):
    path: str


def _trash(path: str):
    """Move to the recycle bin; never delete outright."""
    from send2trash import send2trash

    send2trash(path)


@router.post("/archives/delete")
def delete_archive(req: ArchiveRequest):
    target = os.path.abspath(req.path)
    is_archive = os.path.exists(os.path.join(target, "master.db"))
    is_raw = os.path.basename(os.path.dirname(target)) == jobs.RAW_DIR_NAME
    if not (is_archive or is_raw) or not _inside_sources(target):
        raise HTTPException(400, {"code": "not_an_archive", "detail": target})
    status = runner.status()
    if status and status["running"] and _norm(target) in {
            _norm(p) for p in (status.get("archive_dir"), status.get("raw_dir")) if p}:
        raise HTTPException(409, {"code": "job_running", "detail": "this archive is being downloaded"})
    raw = os.path.join(os.path.dirname(target), jobs.RAW_DIR_NAME, os.path.basename(target))
    try:
        _trash(target)
        if is_archive and os.path.isdir(raw):
            _trash(raw)  # unfinished update data for this archive
    except OSError as exc:
        raise HTTPException(500, {"code": "trash_failed", "detail": str(exc)})
    # An archive that was opened from elsewhere was its own source; forget it.
    extras = appdata.load_extra_sources()
    kept = [e for e in extras if _norm(e) != _norm(target)]
    if kept != extras:
        save_extra_sources(kept)
    _reload()
    return {"ok": True}


# ── Jobs ──────────────────────────────────────────────────────


class JobRequest(BaseModel):
    forum: str | None = None
    archive_dir: str | None = None  # set for an update: scrape again and merge into this archive


@router.post("/jobs")
def start_job(req: JobRequest):
    if not appdata.has_bduss():
        raise HTTPException(400, {"code": "bduss_missing", "detail": "log in first"})
    if req.archive_dir:
        target = os.path.abspath(req.archive_dir)
        if not _inside_sources(target) or not os.path.exists(os.path.join(target, "master.db")):
            raise HTTPException(400, {"code": "not_an_archive", "detail": target})
    try:
        return runner.start(req.forum, appdata.archives_dir(), req.archive_dir)
    except jobs.JobBusy:
        raise HTTPException(409, {"code": "job_running", "detail": "another archive job is running"})
    except ValueError as exc:
        raise HTTPException(400, {"code": str(exc), "detail": "invalid forum name"})


@router.get("/jobs/current")
def current_job():
    return {"job": runner.status()}


@router.post("/jobs/current/stop")
def stop_job():
    return {"job": runner.stop()}


@router.get("/jobs/unfinished")
def list_unfinished():
    running = runner.status() if runner.is_running() else None
    items = jobs.unfinished_jobs(archive_sources())
    if running and running.get("raw_dir"):
        items = [i for i in items if _norm(i["raw_dir"]) != _norm(running["raw_dir"])]
    return {"items": items}


# ── App ───────────────────────────────────────────────────────


@router.post("/quit")
def quit_app():
    if _quit is None:
        raise HTTPException(409, {"code": "no_quit", "detail": "close the window instead"})
    threading.Thread(target=lambda: (time.sleep(0.3), _quit()), daemon=True).start()
    return {"ok": True}
