"""
Pipeline stages and how to launch them as child processes.

Every stage is a standalone script (scraper/backup_forum.py, tools/merge_archive.py,
...). From a source checkout a stage runs as ``python -u <script> ...``. In a
PyInstaller build ``sys.executable`` is the app itself, so the app re-launches
itself with the internal ``_stage <name> ...`` subcommand, which runs the bundled
script in-process via :func:`run_stage`.
"""

import os
import runpy
import sys

# Stage name -> script path relative to the resource root.
STAGES = {
    "scrape": ("scraper", "backup_forum.py"),
    "scrape-user": ("scraper", "backup_user.py"),
    "check-login": ("scraper", "check_login.py"),
    "merge": ("tools", "merge_archive.py"),
    "pack": ("tools", "pack_media.py"),
    "par2": ("tools", "par2_protect.py"),
    "pipeline": ("tools", "run_all.py"),
}

STAGE_SUBCOMMAND = "_stage"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_root() -> str:
    """Folder holding scraper/, tools/, server/ (repo root, or the bundle dir when frozen)."""
    if is_frozen():
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def script_path(stage: str) -> str:
    try:
        folder, name = STAGES[stage]
    except KeyError:
        raise ValueError(f"Unknown stage: {stage!r} (known: {', '.join(sorted(STAGES))})") from None
    return os.path.join(resource_root(), folder, name)


def stage_command(stage: str, args: list[str]) -> list[str]:
    """Command line that runs one stage in a child process."""
    if is_frozen():
        return [sys.executable, STAGE_SUBCOMMAND, stage, *args]
    return [sys.executable, "-u", script_path(stage), *args]


def run_stage(stage: str, args: list[str]) -> int:
    """Run a stage script in this process, as if it were started as ``python script.py``.

    Used by the frozen app's ``_stage`` subcommand. Returns the exit code.
    """
    path = script_path(stage)
    script_dir = os.path.dirname(path)
    sys.argv = [path, *args]
    # `python script.py` puts the script's folder first on sys.path; the stage
    # scripts rely on that to import their siblings (backup_lib, ...).
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    _ensure_utf8_stdio()
    try:
        runpy.run_path(path, run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        print(code, file=sys.stderr)
        return 1
    return 0


def _ensure_utf8_stdio():
    """Make stdout/stderr line-buffered UTF-8 so a parent reading the pipe sees every line."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass
