"""
Build the Windows desktop app: a one-folder 贴吧时光机 app plus a zip of it.

Run with the repo-local venv (Python, Node and pnpm are only needed here, never on
the user's machine):

    python -m venv .venv
    .venv\\Scripts\\python -m pip install -r requirements.txt -r packaging\\requirements-build.txt
    .venv\\Scripts\\python packaging\\build_windows.py

Output (gitignored):
    dist\\windows\\贴吧时光机\\贴吧时光机.exe   (+ _internal\\, par2\\par2.exe)
    dist\\windows\\TiebaTimeMachine-<version>-windows-x64.zip
    (ASCII on purpose: GitHub drops non-ASCII characters from release asset names;
    the folder and exe inside keep the Chinese name)

par2\\par2.exe is par2cmdline-turbo's official Windows build, downloaded once into
build\\windows and checked against the SHA-256 published on its release page, so the
app's PAR2 step works without the user installing anything.

Options:
    --skip-frontend   reuse an existing frontend\\dist instead of running pnpm build
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tomllib
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGING = os.path.join(ROOT, "packaging")
BUILD_DIR = os.path.join(ROOT, "build", "windows")
DIST_DIR = os.path.join(ROOT, "dist", "windows")
APP_NAME = "贴吧时光机"

PAR2_VERSION = "1.5.0"
PAR2_ZIP = f"par2cmdline-turbo-{PAR2_VERSION}-win-x64.zip"
PAR2_URL = f"https://github.com/animetosho/par2cmdline-turbo/releases/download/v{PAR2_VERSION}/{PAR2_ZIP}"
PAR2_SHA256 = "873a6f25822415f432224cc6f734407ca2732004184e002960fc68ed1e99c5d7"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def bundle_par2(app_dir: str):
    """Put par2.exe into <app>\\par2, where the frozen app looks for it (jobs.find_par2)."""
    cached = os.path.join(BUILD_DIR, PAR2_ZIP)
    if not (os.path.isfile(cached) and sha256(cached) == PAR2_SHA256):
        print(f"$ download {PAR2_URL}", flush=True)
        urllib.request.urlretrieve(PAR2_URL, cached + ".part")
        os.replace(cached + ".part", cached)
    if sha256(cached) != PAR2_SHA256:
        sys.exit(f"[ERROR] {PAR2_ZIP} does not match its published SHA-256; refusing to bundle it")
    dest = os.path.join(app_dir, "par2")
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(cached) as zf:
        names = [n for n in zf.namelist() if os.path.basename(n).lower() == "par2.exe"]
        if not names:
            sys.exit(f"[ERROR] par2.exe not found in {PAR2_ZIP}")
        with zf.open(names[0]) as src, open(os.path.join(dest, "par2.exe"), "wb") as out:
            shutil.copyfileobj(src, out)


def run(cmd: list[str], cwd: str | None = None, env: dict | None = None):
    print(f"$ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def build_frontend():
    pnpm = shutil.which("pnpm") or shutil.which("pnpm.cmd")
    if not pnpm:
        sys.exit("[ERROR] pnpm not found. Install Node.js + pnpm, or pass --skip-frontend with an existing frontend/dist")
    frontend = os.path.join(ROOT, "frontend")
    if not os.path.isdir(os.path.join(frontend, "node_modules")):
        run([pnpm, "install", "--frozen-lockfile"], cwd=frontend)
    run([pnpm, "run", "build"], cwd=frontend)


def zip_folder(folder: str, zip_path: str):
    base = os.path.dirname(folder)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, _, files in os.walk(folder):
            for name in files:
                full = os.path.join(dirpath, name)
                zf.write(full, os.path.relpath(full, base))


def main():
    parser = argparse.ArgumentParser(description="Build the Windows desktop app")
    parser.add_argument("--skip-frontend", action="store_true", help="Reuse the existing frontend/dist")
    args = parser.parse_args()

    if sys.platform != "win32":
        sys.exit("[ERROR] This build script targets Windows")
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
        version = tomllib.load(f)["project"]["version"]

    if not args.skip_frontend:
        build_frontend()
    if not os.path.isfile(os.path.join(ROOT, "frontend", "dist", "index.html")):
        sys.exit("[ERROR] frontend/dist/index.html missing; build the frontend first")

    os.makedirs(BUILD_DIR, exist_ok=True)
    run([sys.executable, os.path.join(PACKAGING, "make_icon.py"), os.path.join(BUILD_DIR, "app.ico")])

    env = dict(os.environ, TIEBA_BUILD_DIR=BUILD_DIR, PYTHONDONTWRITEBYTECODE="1")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", DIST_DIR, "--workpath", os.path.join(BUILD_DIR, "pyinstaller"),
         os.path.join(PACKAGING, "tieba_time_machine.spec")], cwd=ROOT, env=env)

    app_dir = os.path.join(DIST_DIR, APP_NAME)
    exe = os.path.join(app_dir, f"{APP_NAME}.exe")
    if not os.path.isfile(exe):
        sys.exit(f"[ERROR] Build finished but {exe} is missing")
    for private in ("tieba_auth.json", "sources.json"):
        for dirpath, _, files in os.walk(app_dir):
            if private in files:
                sys.exit(f"[ERROR] {private} ended up in the bundle ({dirpath}); refusing to ship it")
    bundle_par2(app_dir)

    zip_path = os.path.join(DIST_DIR, f"TiebaTimeMachine-{version}-windows-x64.zip")
    if os.path.exists(zip_path):
        os.remove(zip_path)
    zip_folder(app_dir, zip_path)

    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(app_dir) for f in fs)
    print(f"\n[OK] App folder: {app_dir} ({size / 1024 / 1024:.0f} MB)")
    print(f"[OK] Zip:        {zip_path} ({os.path.getsize(zip_path) / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
