"""
Desktop app: one process, one window.

Starts the reader server (with the app endpoints) on a free local port, serves the
built frontend from it and shows it in a native window (pywebview; WebView2 on
Windows). If no native window can be opened, the default browser is used instead.
"""

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser

from . import appdata, stages

APP_TITLE = "贴吧时光机"
BAIDU_LOGIN_URL = "https://passport.baidu.com/v2/?login&tpl=tb&u=https%3A%2F%2Ftieba.baidu.com%2F"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _frontend_dir() -> str:
    if stages.is_frozen():
        return os.path.join(stages.resource_root(), "frontend_dist")
    return os.path.join(stages.resource_root(), "frontend", "dist")


def _log(msg: str):
    # A windowed (frozen) build has no console; keep a startup log in app data.
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        with open(os.path.join(appdata.logs_dir(), "app.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


class _WindowBridge:
    """What the app endpoints may ask of the native window."""

    def __init__(self, webview_module, window):
        self.webview = webview_module
        self.window = window
        self._login_window = None
        self._login_lock = threading.Lock()

    def can_open_baidu_login(self) -> bool:
        return True

    def open_baidu_login(self, on_bduss, on_closed):
        with self._login_lock:
            if self._login_window is not None:
                return
            win = self.webview.create_window(
                "登录百度账号", BAIDU_LOGIN_URL, width=520, height=760, min_size=(420, 560))
            self._login_window = win
        found = threading.Event()

        def closed():
            with self._login_lock:
                self._login_window = None
            if not found.is_set():
                on_closed()

        win.events.closed += closed

        def watch():
            # BDUSS is an HttpOnly cookie on .baidu.com; the WebView2 cookie manager
            # returns it once Baidu's own page has finished the login.
            win.events.loaded.wait(60)
            while not found.is_set():
                with self._login_lock:
                    if self._login_window is not win:
                        return
                try:
                    for cookie in win.get_cookies() or []:
                        morsel = cookie.get("BDUSS")
                        if morsel is not None and morsel.value:
                            found.set()
                            try:
                                win.destroy()
                            except Exception as exc:
                                _log(f"[WARN] Could not close the login window: {exc}")
                            on_bduss(morsel.value)
                            return
                except Exception as exc:
                    _log(f"[WARN] Reading login cookies failed: {exc}")
                time.sleep(1.0)

        threading.Thread(target=watch, name="baidu-login-watch", daemon=True).start()

    def close_baidu_login(self):
        with self._login_lock:
            win = self._login_window
        if win is not None:
            try:
                win.destroy()
            except Exception as exc:
                _log(f"[WARN] Could not close the login window: {exc}")

    def pick_folder(self, initial: str) -> str | None:
        picked = self.window.create_file_dialog(self.webview.FileDialog.FOLDER, directory=initial)
        if not picked:
            return None
        return picked[0] if isinstance(picked, (list, tuple)) else picked


def _start_server(port: int):
    import uvicorn

    server_dir = os.path.join(stages.resource_root(), "server")
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)
    import main as reader  # server/main.py, configured by the env vars set in run()

    config = uvicorn.Config(reader.app, host="127.0.0.1", port=port, log_level="warning",
                            access_log=False, log_config=None)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="reader-server", daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started:
        if not thread.is_alive() or time.time() > deadline:
            raise RuntimeError("the local reader server did not start")
        time.sleep(0.05)
    return server, thread


def _webview2_available(webview_module) -> bool:
    if sys.platform != "win32":
        return True
    try:
        from webview.platforms import winforms
        return bool(winforms.is_chromium)
    except Exception as exc:
        _log(f"[WARN] WebView2 check failed: {exc}")
        return False


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tieba gui", description="Open the desktop app")
    parser.add_argument("--browser", action="store_true", help="Use the default browser instead of a native window")
    parser.add_argument("--no-window", action="store_true",
                        help="Only run the local server (no window, no browser); stop it via POST /api/app/quit")
    parser.add_argument("--port", type=int, default=0, help="Local port (default: a free one)")
    args = parser.parse_args(argv)

    frontend = _frontend_dir()
    if not os.path.isfile(os.path.join(frontend, "index.html")):
        print(f"[ERROR] Built frontend not found at {frontend}. Run: cd frontend && pnpm install && pnpm build",
              file=sys.stderr)
        return 1

    os.environ["TIEBA_APP_MODE"] = "1"
    os.environ["TIEBA_FRONTEND_DIR"] = frontend
    os.environ["TIEBA_SOURCES_FILE"] = appdata.sources_file()
    os.environ.setdefault("TIEBA_AUTH_FILE", appdata.auth_file())

    port = args.port or _free_port()
    server, thread = _start_server(port)
    url = f"http://127.0.0.1:{port}/"
    _log(f"[OK] Reader running at {url} (app data: {appdata.app_data_dir()})")

    from . import app_api

    quit_event = threading.Event()

    def shutdown():
        app_api.runner.shutdown()
        server.should_exit = True
        quit_event.set()

    native = False
    if not args.browser and not args.no_window:
        try:
            import webview

            if _webview2_available(webview):
                window = webview.create_window(
                    APP_TITLE, url, width=1200, height=820, min_size=(960, 640),
                    background_color="#F6F6F8")
                app_api.bind_gui(_WindowBridge(webview, window))

                def on_closing():
                    if not app_api.runner.is_running():
                        return True
                    return window.create_confirmation_dialog(
                        "任务还在进行",
                        "关闭窗口会停止当前的任务。之后在「我的存档」里点「继续」，会从停下的地方接着下载。\n\n确定要关闭吗？")

                window.events.closing += on_closing
                webview.start(gui="edgechromium" if sys.platform == "win32" else None, private_mode=True)
                native = True
            else:
                _log("[WARN] Microsoft Edge WebView2 Runtime not found; opening the browser instead")
        except Exception as exc:
            _log(f"[WARN] Native window failed ({type(exc).__name__}: {exc}); opening the browser instead")

    if native:
        shutdown()
    else:
        app_api.bind_gui(None, quit_app=shutdown)
        if not args.no_window:
            webbrowser.open(url)
        try:
            while not quit_event.wait(0.5):
                pass
        except KeyboardInterrupt:
            shutdown()
    thread.join(10)
    return 0
