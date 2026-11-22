# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the Windows one-folder desktop app (贴吧时光机.exe).
# Run through packaging/build_windows.py, which builds the frontend and the icon first.
#
# Layout inside the bundle (sys._MEIPASS):
#   scraper/, tools/   stage scripts as source; the exe runs them via `_stage <name>`
#   server/main.py     reader backend
#   frontend_dist/     built frontend (frontend/dist)
#   pyproject.toml     version shown in the settings page
# Never bundled: scraper/tieba_auth.json, server/sources.json, tools/_*.py (local/private).

import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
BUILD_DIR = os.environ.get("TIEBA_BUILD_DIR", os.path.join(ROOT, "build", "windows"))
ICON = os.path.join(BUILD_DIR, "app.ico")
SCRAPER = os.path.join(ROOT, "scraper")
SCRAPER_SRC = os.path.join(SCRAPER, "src")
TOOLS = os.path.join(ROOT, "tools")
SERVER = os.path.join(ROOT, "server")
FRONTEND_DIST = os.path.join(ROOT, "frontend", "dist")


def source_tree(folder, dest):
    """(file, dest_dir) pairs for the .py/.sql files of a folder, minus private ones."""
    pairs = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if not (name.endswith(".py") or name.endswith(".sql")):
                continue
            if name.startswith("_") and name != "__init__.py":
                continue  # tools/_*.py are personal scripts
            rel = os.path.relpath(base, folder)
            pairs.append((os.path.join(base, name), os.path.normpath(os.path.join(dest, rel))))
    return pairs


datas = (
    source_tree(SCRAPER, "scraper")
    + source_tree(TOOLS, "tools")
    + [(os.path.join(SERVER, "main.py"), "server"),
       (FRONTEND_DIST, "frontend_dist"),
       (os.path.join(ROOT, "pyproject.toml"), ".")]
)

# The stage scripts run from source at runtime; importing them here lets PyInstaller
# find every library and stdlib module they need.
stage_modules = ["backup_forum", "backup_user", "backup_lib", "check_login",
                 "merge_archive", "pack_media", "par2_protect", "run_all", "main"]
scraper_packages = ["api", "config", "container", "db", "modules", "pojo", "services", "utils"]
hiddenimports = (
    stage_modules
    + ["scrape_config", "tieba_auth"]
    + [m for pkg in scraper_packages for m in collect_submodules(pkg)]
    + collect_submodules("aiotieba")
    + collect_submodules("uvicorn")
    + collect_submodules("tieba_time_machine")
    + ["send2trash"]
)

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[ROOT, SCRAPER, SCRAPER_SRC, TOOLS, SERVER],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "IPython", "pytest", "matplotlib", "questionary", "prompt_toolkit"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="贴吧时光机",
    console=False,
    icon=ICON if os.path.exists(ICON) else None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="贴吧时光机", upx=False)
