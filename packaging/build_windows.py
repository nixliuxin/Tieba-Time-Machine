"""
Build the Windows desktop app: a one-folder 贴吧时光机 app plus a zip of it.

Run with the repo-local venv (Python, Node and pnpm are only needed here, never on
the user's machine):

    python -m venv .venv
    .venv\\Scripts\\python -m pip install -r requirements.txt -r packaging\\requirements-build.txt
    .venv\\Scripts\\python packaging\\build_windows.py

Output (gitignored):
    dist\\windows\\贴吧时光机\\贴吧时光机.exe   (+ _internal\\)
    dist\\windows\\贴吧时光机-<version>-windows-x64.zip

Options:
    --skip-frontend   reuse an existing frontend\\dist instead of running pnpm build
"""

import argparse
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGING = os.path.join(ROOT, "packaging")
BUILD_DIR = os.path.join(ROOT, "build", "windows")
DIST_DIR = os.path.join(ROOT, "dist", "windows")
APP_NAME = "贴吧时光机"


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

    zip_path = os.path.join(DIST_DIR, f"{APP_NAME}-{version}-windows-x64.zip")
    if os.path.exists(zip_path):
        os.remove(zip_path)
    zip_folder(app_dir, zip_path)

    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(app_dir) for f in fs)
    print(f"\n[OK] App folder: {app_dir} ({size / 1024 / 1024:.0f} MB)")
    print(f"[OK] Zip:        {zip_path} ({os.path.getsize(zip_path) / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
