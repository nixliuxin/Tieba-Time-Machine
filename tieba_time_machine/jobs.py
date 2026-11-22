"""
Background archive jobs for the desktop app.

One job archives one forum: scrape -> merge/pack -> PAR2 (when a par2 binary is
available). Each stage runs as a child process (see stages.py); its output is
parsed line by line into a progress snapshot the UI polls. Raw scraped data stays
on disk until the merged archive provably holds every downloaded thread, so a
stopped or failed job resumes where it left off the next time it is started.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

from . import appdata, stages

# Raw data of unfinished downloads lives inside the library folder, next to the
# archives, so a moved or copied library can still resume them. The leading "_"
# keeps the reader from listing it as an archive.
RAW_DIR_NAME = "_downloading"
MAX_SCRAPE_PASSES = 3  # first pass + up to two passes that retry failed threads
LOG_TAIL = 80
KEEP_LOG_FILES = 30

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_TS_PREFIX = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]\s?")
_FOLDER = re.compile(r"^\[(.*?)吧\]\[(\d+)\](.*)$")
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# scrape (scraper/backup_forum.py + backup_lib.batch_download)
_LAST_PAGE = re.compile(r"Last page with content: (\d+)")
_PAGE = re.compile(r"Page (\d+)/(\d+), collected (\d+) threads so far")
_COLLECTED = re.compile(r"Collection complete: (\d+) threads")
_TO_PROCESS = re.compile(r"\[OK\] (\d+) threads to process")
_TOTALS = re.compile(r"Total: (\d+) \| Done: (\d+) \| Deleted: (\d+) \| Failed\(retry\): (\d+) \| Fresh: (\d+)")
_REPORT = re.compile(r"^\[(\d+)/(\d+)\] ok:(\d+) fail:(\d+) speed:([\d.]+)/h eta:([\d.]+)h")
_SAVED = re.compile(r"Thread data saved to: (.+)$")
_DELETED = re.compile(r"\[DELETED\] tid=(\d+)")
_THREAD_FAILED = re.compile(r"\[(FAILED|INCOMPLETE|GAVE UP|IDLE TIMEOUT)\] tid=(\d+)")
# HTTP 429 as the scraper and aiotieba print it; a bare "429" also occurs inside tids and titles.
_RATE_LIMITED = re.compile(r"\[429\]|Too Many Requests|\(429,|HTTPStatusError\(429|status[ _=:]+429\b|\b429 Too")
# merge (tools/merge_archive.py)
_MERGE_FORUM = re.compile(r"Forum: (.+?) -> (.+)$")
_MERGE_PENDING = re.compile(r"Pending: (\d+) threads")
_MERGE_STEP = re.compile(r"^\[(\d+)/(\d+)\] [\d.]+ threads/s")
_MERGE_FTS = re.compile(r"Building FTS5 full-text index \((\d+) posts\)")
_MERGE_FTS_STEP = re.compile(r"^FTS \[(\d+)/(\d+)\]")
_MERGE_DONE = re.compile(r"Done! (\d+) threads \((\d+) full, (\d+) deleted, (\d+) failed\)")


class JobBusy(Exception):
    """Raised when a job is already running."""


def validate_forum_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("empty_forum_name")
    if len(name) > 64 or _BAD_NAME_CHARS.search(name) or name in (".", ".."):
        raise ValueError("bad_forum_name")
    return name


def find_par2() -> str | None:
    """A par2 binary: $TIEBA_PAR2_BIN, one shipped next to the app, or one on PATH."""
    candidates = [os.environ.get("TIEBA_PAR2_BIN")]
    if stages.is_frozen():
        app_dir = os.path.dirname(sys.executable)
        candidates += [os.path.join(app_dir, "par2", "par2.exe"), os.path.join(app_dir, "par2.exe")]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return shutil.which("par2") or shutil.which("par2j64")


def raw_root(archives_dir: str) -> str:
    return os.path.join(archives_dir, RAW_DIR_NAME)


def unfinished_jobs(roots: list[str]) -> list[dict]:
    """Raw scrape data still waiting under <root>/_downloading, for each archive folder root.

    A raw folder named like an existing archive (Ba_<forum>_YYMMDD) belongs to an
    update of that archive; one named after a bare forum is a first archive run.
    """
    found = []
    for root in roots:
        base = raw_root(root)
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for name in names:
            path = os.path.join(base, name)
            if not os.path.isdir(path):
                continue
            meta = _read_json(os.path.join(path, "_meta.json"), {})
            tids = _read_json(os.path.join(path, "_all_tids.json"), None)
            done = _read_json(os.path.join(path, "_done_tids.json"), [])
            try:
                updated = max(os.path.getmtime(os.path.join(path, f)) for f in os.listdir(path))
            except (OSError, ValueError):
                updated = os.path.getmtime(path)
            archive = os.path.join(root, name)
            found.append({
                "forum": meta.get("forum") or name,
                "name": name,
                "raw_dir": path,
                "archive_dir": archive if os.path.exists(os.path.join(archive, "master.db")) else None,
                "total": len(tids) if isinstance(tids, list) else None,
                "done": len(done) if isinstance(done, list) else 0,
                "updated_at": updated,
            })
    return found


def archive_forum_name(archive_dir: str) -> str | None:
    """Forum name stored in an archive's master.db (None for user archives or unreadable DBs)."""
    if os.path.basename(archive_dir).startswith("User_"):
        return None
    try:
        conn = sqlite3.connect(f"file:{os.path.join(archive_dir, 'master.db')}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT forum_name FROM thread WHERE forum_name != '' "
                               "GROUP BY forum_name ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def plan_job(forum: str | None, archives_dir: str, archive_dir: str | None = None) -> dict:
    """Decide where a job keeps raw data and which archive it merges into.

    - Updating an archive: raw data goes to <parent>/_downloading/<archive folder name>, so
      the merge writes into that same archive folder.
    - A forum with raw data already waiting: resume it.
    - A forum that already has an archive in the archives folder: update that one.
    - Otherwise: a new archive (Ba_<forum>_YYMMDD, named by the merge).
    """
    if archive_dir:
        archive_dir = os.path.abspath(archive_dir)
        forum = forum or archive_forum_name(archive_dir)
        if not forum:
            raise ValueError("not_updatable")
        return {"forum": validate_forum_name(forum), "root": os.path.dirname(archive_dir),
                "raw_name": os.path.basename(archive_dir), "archive_dir": archive_dir}
    forum = validate_forum_name(forum or "")
    if os.path.isdir(os.path.join(raw_root(archives_dir), forum)):
        return {"forum": forum, "root": archives_dir, "raw_name": forum, "archive_dir": None}
    pattern = re.compile(r"^Ba_" + re.escape(forum) + r"_\d{6}$")
    try:
        existing = sorted(n for n in os.listdir(archives_dir)
                          if pattern.match(n) and os.path.exists(os.path.join(archives_dir, n, "master.db")))
    except OSError:
        existing = []
    if existing:
        return plan_job(forum, archives_dir, os.path.join(archives_dir, existing[-1]))
    return {"forum": forum, "root": archives_dir, "raw_name": forum, "archive_dir": None}


def _write_update_meta(raw_dir: str, forum: str):
    meta_file = os.path.join(raw_dir, "_meta.json")
    if not os.path.exists(meta_file):
        _write_json(meta_file, {"forum": forum, "type": "forum", "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})


def stale_threads(archive_dir: str, items: list) -> set:
    """Archived threads whose reply count or last reply time grew since they were downloaded.

    Compares the fresh thread list with the list values stored at the last download
    (thread_list table). Archives made before that table existed fall back to the
    reply count in the thread row.
    """
    conn = sqlite3.connect(f"file:{os.path.join(archive_dir, 'master.db')}?mode=ro", uri=True)
    try:
        full = {r[0]: r[1] or 0 for r in conn.execute("SELECT tid, reply_num FROM thread WHERE scrape_status = 0")}
        try:
            seen = {r[0]: (r[1] or 0, r[2] or 0) for r in conn.execute("SELECT tid, reply_num, last_time FROM thread_list")}
        except sqlite3.OperationalError:
            seen = {}
    finally:
        conn.close()
    stale = set()
    for item in items:
        if not isinstance(item, dict) or item.get("tid") not in full:
            continue
        tid = item["tid"]
        reply_num = int(item.get("reply_num") or 0)
        last_time = int(item.get("last_time") or 0)
        if tid in seen:
            old_reply, old_last = seen[tid]
            if reply_num > old_reply or (last_time and old_last and last_time > old_last):
                stale.add(tid)
        elif reply_num > full[tid]:
            stale.add(tid)
    return stale


def _seed_raw_from_archive(raw_dir: str, archive_dir: str) -> int | None:
    """Start an update from what the archive already holds.

    Needs the fresh thread list (_all_tids.json). Threads stored in full are marked
    done unless they got new replies; those, new threads and threads the archive only
    has as "could not download" stubs are downloaded. Threads with new replies are
    listed in _refresh_tids.json so the merge adds their new floors. Returns how many
    archived threads have new replies, or None when an interrupted update is resumed.
    """
    done_file = os.path.join(raw_dir, "_done_tids.json")
    if os.path.exists(done_file):
        return None  # an update that was interrupted: its own checkpoint wins
    items = _read_json(os.path.join(raw_dir, "_all_tids.json"), [])
    conn = sqlite3.connect(f"file:{os.path.join(archive_dir, 'master.db')}?mode=ro", uri=True)
    try:
        full = {r[0] for r in conn.execute("SELECT tid FROM thread WHERE scrape_status = 0")}
        deleted = [r[0] for r in conn.execute("SELECT tid FROM thread WHERE scrape_status = 1")]
    finally:
        conn.close()
    stale = stale_threads(archive_dir, items if isinstance(items, list) else [])
    _write_json(os.path.join(raw_dir, "_refresh_tids.json"), sorted(stale))
    _write_json(os.path.join(raw_dir, "_progress.json"), {"deleted": sorted(deleted), "failed_details": {}, "stats": {}})
    _write_json(done_file, sorted(full - stale))
    return len(stale)


def _reopen_failed_stubs(archive_dir: str, raw_dir: str) -> int:
    """Let threads that were stubs ("could not download") be merged now that they downloaded."""
    done = set(_read_json(os.path.join(raw_dir, "_done_tids.json"), []))
    db_path = os.path.join(archive_dir, "master.db")
    if not done or not os.path.exists(db_path):
        return 0
    conn = sqlite3.connect(db_path)
    try:
        stubs = {r[0] for r in conn.execute("SELECT tid FROM thread WHERE scrape_status = 2")}
        reopen = sorted(stubs & done)
        for tid in reopen:
            conn.execute("DELETE FROM thread WHERE tid = ? AND scrape_status = 2", (tid,))
            conn.execute("DELETE FROM merge_progress WHERE tid = ?", (tid,))
        conn.commit()
    finally:
        conn.close()
    return len(reopen)


def _archive_counts(db_path: str) -> tuple[int, int]:
    """(threads, posts) in an archive; (0, 0) when it does not exist yet."""
    if not os.path.exists(db_path):
        return 0, 0
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return (conn.execute("SELECT COUNT(*) FROM thread").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM post").fetchone()[0])
    finally:
        conn.close()


def _write_json(path: str, data):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# ── Child process handling ────────────────────────────────────


class _ProcessTree:
    """A child process and everything it starts, stopped together.

    On Windows the child goes into a job object that kills its members when the
    job is terminated or when this app exits (even if it crashes), so no scraper
    keeps running invisibly after the window is gone.
    """

    def __init__(self, proc: subprocess.Popen):
        self.proc = proc
        self._job = None
        if sys.platform == "win32":
            self._job = _win_kill_on_close_job(proc)

    def kill(self):
        if self.proc.poll() is not None:
            return
        if self._job is not None:
            import ctypes
            ctypes.windll.kernel32.TerminateJobObject(self._job, 1)
        elif sys.platform != "win32":
            import signal
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except OSError:
                self.proc.kill()
        else:
            self.proc.kill()

    def close(self):
        if self._job is not None:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(self._job)
            self._job = None


def _win_kill_on_close_job(proc: subprocess.Popen):
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BASIC_LIMIT), ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = EXTENDED_LIMIT()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    if ok:
        ok = kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle)))
    if not ok:
        kernel32.CloseHandle(job)
        return None
    return job


def _child_env(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"})
    if extra:
        env.update(extra)
    return env


def _popen_kwargs() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def run_login_check(bduss: str, timeout: float = 90) -> dict:
    """Validate a BDUSS in a child process (scraper/check_login.py)."""
    cmd = stages.stage_command("check-login", [])
    try:
        proc = subprocess.run(
            cmd, input=bduss + "\n", capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, env=_child_env(), cwd=appdata.app_data_dir(),
            **_popen_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return {"status": "network", "user": "", "detail": f"login check timed out after {timeout:.0f}s"}
    except OSError as exc:
        return {"status": "error", "user": "", "detail": f"could not start the login check: {exc}"}
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("RESULT "):
            try:
                return json.loads(line[len("RESULT "):])
            except ValueError:
                break
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
    return {"status": "error", "user": "", "detail": f"login check exited with {proc.returncode}: " + " | ".join(tail)}


# ── Progress parsing ──────────────────────────────────────────


def _clean(line: str) -> str:
    return _TS_PREFIX.sub("", _ANSI.sub("", line)).strip()


def _title_from_folder(path: str) -> str | None:
    name = os.path.basename(path.strip().rstrip("\\/"))
    m = _FOLDER.match(name)
    # Older scrapes named folders <title>_<16-digit timestamp>; show the title only.
    return re.sub(r"_\d{16}$", "", m.group(3)) if m else None


def _new_progress(job_id: str, forum: str) -> dict:
    now = time.time()
    return {
        "id": job_id,
        "forum": forum,
        "state": "running",          # running | stopping | stopped | failed | done
        "stage": "login",            # login | collect | download | merge | par2 | finish
        "started_at": now,
        "finished_at": None,
        "stage_started_at": now,
        "collect": {"pages_total": None, "pages_done": 0, "threads_found": 0},
        "download": {"total": None, "done": 0, "deleted": 0, "failed": 0, "ok": 0,
                     "speed_per_hour": None, "eta_hours": None, "retry_pass": 0},
        "merge": {"total": None, "done": 0, "phase": None, "index_total": None, "index_done": 0},
        "current_thread": None,
        "notice": None,
        "error": None,
        "warnings": [],
        "result": None,
        "log_tail": [],
        "log_file": None,
    }


class _Parser:
    """Feeds stage output into the progress dict. Caller holds the lock."""

    def __init__(self, progress: dict):
        self.p = progress
        self.archive_name = None
        self.saw_rate_limit = False
        self.merge_errors = 0
        self.par2_ok = None

    def _stage(self, name: str):
        if self.p["stage"] != name:
            self.p["stage"] = name
            self.p["stage_started_at"] = time.time()

    def _error(self, code: str, detail: str = ""):
        if self.p["error"] is None:
            self.p["error"] = {"code": code, "detail": detail}

    def feed(self, kind: str, raw_line: str):
        line = _clean(raw_line)
        if not line:
            return
        if kind == "scrape":
            self._scrape(line)
        elif kind == "merge":
            self._merge(line)
        elif kind == "par2":
            self._par2(line)

    def _scrape(self, line: str):
        p, d, c = self.p, self.p["download"], self.p["collect"]
        if "Thread data saved to" not in line and _RATE_LIMITED.search(line):
            self.saw_rate_limit = True
            p["notice"] = {"code": "rate_limited", "at": time.time()}

        if "[CHECK] Verifying BDUSS" in line:
            self._stage("login")
        elif "BDUSS is invalid or expired" in line:
            self._error("bduss_invalid", line)
        elif "BDUSS is empty" in line or ("tieba_auth.json" in line and "not found" in line):
            self._error("bduss_missing", line)
        elif "Network error while verifying BDUSS" in line:
            self._error("network", line)
        elif "Rate limited (429) while verifying BDUSS" in line:
            self._error("rate_limited", line)
        elif "[ABORT] Another backup process" in line:
            self._error("already_running", line)
        elif "Collecting all threads from" in line:
            self._stage("collect")
        elif m := _LAST_PAGE.search(line):
            c["pages_total"] = int(m.group(1))
        elif m := _PAGE.search(line):
            pn, total = int(m.group(1)), int(m.group(2))
            c["pages_total"] = total
            c["pages_done"] = max(c["pages_done"], total - pn + 1)
            c["threads_found"] = int(m.group(3))
        elif m := _COLLECTED.search(line):
            c["threads_found"] = int(m.group(1))
            if c["pages_total"]:
                c["pages_done"] = c["pages_total"]
        elif "No threads collected" in line:
            self._error("forum_not_found", line)
        elif m := _TO_PROCESS.search(line):
            d["total"] = int(m.group(1))
            self._stage("download")
        elif m := _TOTALS.search(line):
            total, done, deleted = int(m.group(1)), int(m.group(2)), int(m.group(3))
            d.update(total=total, done=min(total, done + deleted), deleted=deleted, failed=0,
                     ok=0, pending=int(m.group(4)) + int(m.group(5)))
            self._stage("download")
        elif "No pending threads to process" in line:
            if d["total"] is not None:
                d["done"] = d["total"]
        elif m := _REPORT.match(line):
            d.update(done=int(m.group(1)), total=int(m.group(2)), ok=int(m.group(3)),
                     failed=int(m.group(4)), speed_per_hour=float(m.group(5)),
                     eta_hours=float(m.group(6)))
        elif m := _SAVED.search(line):
            d["ok"] += 1
            if d["total"] is None or d["done"] < d["total"]:
                d["done"] += 1
            p["current_thread"] = _title_from_folder(m.group(1)) or p["current_thread"]
        elif _DELETED.search(line):
            d["deleted"] += 1
            if d["total"] is None or d["done"] < d["total"]:
                d["done"] += 1
        elif _THREAD_FAILED.search(line):
            d["failed"] += 1

        notice = p["notice"]
        if notice and time.time() - notice["at"] > 90:
            p["notice"] = None

    def _merge(self, line: str):
        mg = self.p["merge"]
        if m := _MERGE_FORUM.search(line):
            self.archive_name = m.group(2).strip()
        elif m := _MERGE_PENDING.search(line):
            mg.update(total=int(m.group(1)), done=0, phase="threads")
        elif m := _MERGE_STEP.match(line):
            mg["done"] = int(m.group(1))
            mg["total"] = int(m.group(2))
        elif m := _MERGE_FTS.search(line):
            mg.update(phase="index", index_total=int(m.group(1)), index_done=0)
        elif m := _MERGE_FTS_STEP.match(line):
            mg["index_done"] = int(m.group(1))
        elif "Computing stats" in line:
            mg["phase"] = "stats"
        elif line.startswith("[ERROR] tid="):
            self.merge_errors += 1

    def _par2(self, line: str):
        if "OK! PAR2 size" in line or line.startswith("Already exists"):
            self.par2_ok = True if self.par2_ok is None else self.par2_ok
        elif line.startswith("Failed:") or "Timed out" in line or "not found" in line:
            self.par2_ok = False


# ── Runner ────────────────────────────────────────────────────


class JobRunner:
    """Runs at most one archive job at a time in a background thread."""

    def __init__(self, on_archives_changed=None):
        self._lock = threading.Lock()
        self._progress: dict | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._tree: _ProcessTree | None = None
        self._log_fh = None
        self.on_archives_changed = on_archives_changed

    # public API

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, forum: str | None, archives_dir: str, archive_dir: str | None = None) -> dict:
        plan = plan_job(forum, archives_dir, archive_dir)
        with self._lock:
            if self.is_running():
                raise JobBusy()
            self._stop.clear()
            self._progress = _new_progress(uuid.uuid4().hex[:12], plan["forum"])
            self._progress["mode"] = "update" if plan["archive_dir"] else "new"
            self._progress["archive_dir"] = plan["archive_dir"]
            self._progress["raw_dir"] = os.path.join(raw_root(plan["root"]), plan["raw_name"])
            self._thread = threading.Thread(target=self._run, args=(plan,),
                                            name=f"archive-{plan['forum']}", daemon=True)
            self._thread.start()
        return self.status()

    def stop(self) -> dict:
        with self._lock:
            if self._progress and self.is_running():
                self._progress["state"] = "stopping"
            self._stop.set()
            tree = self._tree
        if tree:
            tree.kill()
        return self.status()

    def shutdown(self, timeout: float = 10):
        self.stop()
        if self._thread:
            self._thread.join(timeout)

    def status(self) -> dict | None:
        with self._lock:
            if self._progress is None:
                return None
            snap = json.loads(json.dumps(self._progress))
        end = snap["finished_at"] or time.time()
        snap["elapsed"] = end - snap["started_at"]
        snap["stage_elapsed"] = end - snap["stage_started_at"]
        snap["running"] = snap["state"] in ("running", "stopping")
        return snap

    # job body

    def _run(self, plan: dict):
        parser = _Parser(self._progress)
        forum, root = plan["forum"], plan["root"]
        try:
            self._open_log(forum)
            os.makedirs(root, exist_ok=True)
            raw_dir = os.path.join(raw_root(root), plan["raw_name"])
            os.makedirs(raw_dir, exist_ok=True)
            if not appdata.has_bduss():
                return self._finish_failed("bduss_missing", "no saved login")
            if plan["archive_dir"]:
                self._log(f"[JOB] Updating {plan['archive_dir']} (raw data in {raw_dir})")
                _write_update_meta(raw_dir, forum)
                if not os.path.exists(os.path.join(raw_dir, "_all_tids.json")):
                    # Fresh thread list first: it tells which archived threads got new replies.
                    if not self._run_scrape_pass(forum, raw_dir, parser, ["--collect-only"]):
                        return
                refreshed = _seed_raw_from_archive(raw_dir, plan["archive_dir"])
                if refreshed is not None:
                    self._log(f"[JOB] {refreshed} archived thread(s) have new replies; downloading them again")
                    with self._lock:
                        self._progress["refreshed_threads"] = refreshed

            if not self._scrape(forum, raw_dir, parser):
                return
            if plan["archive_dir"]:
                reopened = _reopen_failed_stubs(plan["archive_dir"], raw_dir)
                if reopened:
                    self._log(f"[JOB] {reopened} previously missing thread(s) downloaded now; merging them")
            archive = self._merge(plan["raw_name"], root, raw_dir, parser)
            if archive is None:
                return
            self._par2(archive, parser)
            if self._stop.is_set():
                return self._finish_stopped()
            with self._lock:
                p = self._progress
                p["stage"] = "finish"
                p["state"] = "done"
                p["finished_at"] = time.time()
                p["current_thread"] = None
                p["notice"] = None
        except Exception as exc:  # never leave the UI spinning on an unexpected error
            self._log(f"[ERROR] Job crashed: {type(exc).__name__}: {exc}")
            self._finish_failed("internal", f"{type(exc).__name__}: {exc}")
        finally:
            self._close_log()

    def _run_scrape_pass(self, forum: str, raw_dir: str, parser: _Parser, extra: list[str]) -> bool:
        """One scraper run with extra flags (e.g. --collect-only); False when the job ended."""
        rc = self._run_stage("scrape", "scrape", [forum, raw_dir, *extra], parser,
                             {"TIEBA_AUTH_FILE": appdata.auth_file()})
        if self._stop.is_set():
            self._finish_stopped()
            return False
        if rc != 0:
            with self._lock:
                error = self._progress["error"]
            if error:
                self._finish_failed(error["code"], error["detail"])
            else:
                self._finish_failed("scrape_failed", f"scraper exited with code {rc}")
            return False
        return True

    def _scrape(self, forum: str, raw_dir: str, parser: _Parser) -> bool:
        # A lock left by a process this app killed would block the restart.
        try:
            os.remove(os.path.join(raw_dir, "_backup.lock"))
        except OSError:
            pass
        env = {"TIEBA_AUTH_FILE": appdata.auth_file()}
        first_attempted = None
        prev_failed = None
        failed = 0
        for attempt in range(MAX_SCRAPE_PASSES):
            with self._lock:
                self._progress["download"]["retry_pass"] = attempt
            rc = self._run_stage("scrape", "scrape", [forum, raw_dir], parser, env)
            if self._stop.is_set():
                self._finish_stopped()
                return False
            if rc != 0:
                with self._lock:
                    error = self._progress["error"]
                if error is None:
                    self._finish_failed("scrape_failed", f"scraper exited with code {rc}")
                else:
                    self._finish_failed(error["code"], error["detail"])
                    if error["code"] == "forum_not_found" and not os.path.exists(os.path.join(raw_dir, "_all_tids.json")):
                        # Nothing to resume for a forum that does not exist; do not list it as unfinished.
                        shutil.rmtree(raw_dir, ignore_errors=True)
                return False
            with self._lock:
                pending = self._progress["download"].get("pending", 0)
            if first_attempted is None:
                first_attempted = pending
            failed_details = _read_json(os.path.join(raw_dir, "_progress.json"), {}).get("failed_details", {})
            failed = len(failed_details)
            if failed == 0 or (prev_failed is not None and failed >= prev_failed):
                break
            prev_failed = failed
            if attempt + 1 < MAX_SCRAPE_PASSES:
                self._log(f"[JOB] {failed} thread(s) failed, retrying them (pass {attempt + 2}/{MAX_SCRAPE_PASSES})")

        if failed:
            # Many failures at once means the connection or rate limit is the problem,
            # not the threads. Keep the raw data and let the user resume later instead
            # of freezing those threads into the archive as "not downloaded".
            if failed >= 3 and failed >= 0.3 * max(first_attempted or 0, 1):
                reasons = " ".join(str(v) for v in failed_details.values())
                limited = parser.saw_rate_limit or bool(_RATE_LIMITED.search(reasons)) or "max retries" in reasons
                self._finish_failed("rate_limited" if limited else "network",
                                    f"{failed} thread(s) could not be downloaded")
                return False
            with self._lock:
                self._progress["warnings"].append({"code": "some_threads_failed", "count": failed})
        return True

    def _merge(self, forum: str, archives_dir: str, raw_dir: str, parser: _Parser) -> str | None:
        with self._lock:
            self._progress["current_thread"] = None
            self._progress["notice"] = None
            parser._stage("merge")
        before = _archive_counts(os.path.join(archives_dir, forum, "master.db"))
        rc = self._run_stage("merge", "merge", [
            "--source", raw_root(archives_dir), "--output", archives_dir,
            "--forum", forum, "--keep-raw",
        ], parser)
        if self._stop.is_set():
            self._finish_stopped()
            return None
        if rc != 0:
            self._finish_failed("merge_failed", f"merge exited with code {rc}")
            return None
        name = parser.archive_name
        archive = os.path.join(archives_dir, name) if name else None
        db_path = os.path.join(archive, "master.db") if archive else None
        if not db_path or not os.path.exists(db_path):
            self._finish_failed("merge_failed", "merge produced no master.db")
            return None

        # Delete the raw data only once every downloaded thread is in master.db.
        done = set(_read_json(os.path.join(raw_dir, "_done_tids.json"), []))
        stats = {"threads": 0, "full": 0, "deleted": 0, "failed": 0}
        try:
            conn = sqlite3.connect(db_path)
            merged = {row[0] for row in conn.execute("SELECT tid FROM merge_progress")}
            row = conn.execute(
                "SELECT COUNT(*), SUM(scrape_status = 0), SUM(scrape_status = 1), SUM(scrape_status = 2) FROM thread"
            ).fetchone()
            conn.close()
            stats = {"threads": row[0] or 0, "full": row[1] or 0, "deleted": row[2] or 0, "failed": row[3] or 0}
        except sqlite3.Error as exc:
            self._log(f"[WARN] Could not check {db_path}: {exc}")
            merged = set()
        missing = done - merged
        raw_kept = bool(missing) or parser.merge_errors > 0
        if raw_kept:
            self._log(f"[WARN] {len(missing)} downloaded thread(s) are not in master.db yet; keeping {raw_dir}")
            with self._lock:
                self._progress["warnings"].append({"code": "raw_kept", "count": len(missing)})
        else:
            try:
                shutil.rmtree(raw_dir)
                self._log(f"[JOB] Removed raw data {raw_dir}")
                try:
                    os.rmdir(raw_root(archives_dir))  # only succeeds when nothing else is pending
                except OSError:
                    pass
            except OSError as exc:
                self._log(f"[WARN] Could not remove raw data {raw_dir}: {exc}")

        with self._lock:
            after = _archive_counts(db_path)
            self._progress["result"] = {
                "archive_key": name, "archive_dir": archive, "raw_kept": raw_kept,
                "par2": None, **stats,
                "added_threads": max(0, after[0] - before[0]),
                "added_posts": max(0, after[1] - before[1]),
                "refreshed_threads": self._progress.get("refreshed_threads", 0),
            }
        if self.on_archives_changed:
            try:
                self.on_archives_changed()
            except Exception as exc:
                self._log(f"[WARN] Could not reload archives: {exc}")
        return archive

    def _par2(self, archive: str, parser: _Parser):
        par2_bin = find_par2()
        if not par2_bin:
            self._log("[JOB] No par2 binary found, skipping PAR2")
            self._set_result(par2="skipped")
            return
        # Parity made before this run's merge appended to the tar no longer matches it.
        for name in os.listdir(archive):
            tar = os.path.join(archive, name)
            par2 = tar + ".par2"
            if name.endswith(".tar") and os.path.exists(par2) and os.path.getmtime(par2) < os.path.getmtime(tar):
                for old in os.listdir(archive):
                    if old.startswith(name) and old.endswith(".par2"):
                        os.remove(os.path.join(archive, old))
                self._log(f"[JOB] {name} changed since its PAR2 was made; regenerating")
        with self._lock:
            parser._stage("par2")
        rc = self._run_stage("par2", "par2", ["--dir", archive, "--par2-bin", par2_bin], parser)
        if self._stop.is_set():
            # A half-written parity set would be taken as complete next time.
            for name in os.listdir(archive):
                if name.endswith(".par2"):
                    try:
                        os.remove(os.path.join(archive, name))
                    except OSError:
                        pass
            self._set_result(par2="stopped")
            return
        self._set_result(par2="done" if rc == 0 and parser.par2_ok is not False else "failed")

    # helpers

    def _set_result(self, **fields):
        with self._lock:
            if self._progress["result"] is not None:
                self._progress["result"].update(fields)

    def _run_stage(self, kind: str, stage: str, args: list[str], parser: _Parser,
                   env_extra: dict | None = None) -> int:
        if self._stop.is_set():
            return 1
        cmd = stages.stage_command(stage, args)
        self._log(f"[JOB] >>> stage {stage}: {' '.join(args)}")
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=_child_env(env_extra), cwd=appdata.app_data_dir(), **_popen_kwargs(),
        )
        tree = _ProcessTree(proc)
        with self._lock:
            self._tree = tree
        if self._stop.is_set():  # stop() raced with the launch
            tree.kill()
        try:
            for raw in proc.stdout:
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                for line in text.split("\r"):
                    self._log(line, echo=False)
                    with self._lock:
                        parser.feed(kind, line)
                        clean = _clean(line)
                        if clean:
                            tail = self._progress["log_tail"]
                            tail.append(clean[:300])
                            del tail[:-LOG_TAIL]
            return proc.wait()
        finally:
            with self._lock:
                self._tree = None
            tree.close()
            self._log(f"[JOB] <<< stage {stage} exited with {proc.returncode}")

    def _finish_failed(self, code: str, detail: str = ""):
        with self._lock:
            p = self._progress
            p["state"] = "failed"
            p["error"] = {"code": code, "detail": detail}
            p["finished_at"] = time.time()
            p["notice"] = None
        self._log(f"[JOB] failed: {code} {detail}")

    def _finish_stopped(self):
        with self._lock:
            p = self._progress
            p["state"] = "stopped"
            p["finished_at"] = time.time()
            p["notice"] = None
        self._log("[JOB] stopped by user")

    def _open_log(self, forum: str):
        folder = appdata.logs_dir()
        path = os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}_{forum}.log")
        self._log_fh = open(path, "a", encoding="utf-8")
        with self._lock:
            self._progress["log_file"] = path
        logs = sorted(f for f in os.listdir(folder) if f.endswith(".log"))
        for old in logs[:-KEEP_LOG_FILES]:
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass

    def _close_log(self):
        if self._log_fh:
            self._log_fh.close()
            self._log_fh = None

    def _log(self, line: str, echo: bool = True):
        if self._log_fh:
            try:
                self._log_fh.write(line + "\n")
                self._log_fh.flush()
            except (OSError, ValueError):
                pass
        if echo:
            with self._lock:
                if self._progress is not None:
                    tail = self._progress["log_tail"]
                    tail.append(line[:300])
                    del tail[:-LOG_TAIL]
