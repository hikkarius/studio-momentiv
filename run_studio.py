"""
run_studio.py — launcher of the studio.

On Windows the studio opens in its own program window (pywebview + Edge WebView2): the server runs
in a background thread of this process, and closing the window stops everything.
`--browser` keeps the old way (console window + the default browser), and the launcher falls back
to it by itself when pywebview or the WebView2 runtime is missing.
"""
import argparse
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
DEFAULT_PORT = 8000
WINDOW_TITLE = "Студія моментів"
WINDOW_LOG = PROJECT_ROOT / "studio_window.log"
WINDOW_LOG_MAX_BYTES = 5 * 1024 * 1024
APP_USER_MODEL_ID = "StudioMomentiv.Studio"
BUSY_QUESTION = "Черга ще працює. Закрити студію і зупинити обробку?"

log = logging.getLogger("run_studio")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Студія моментів")
    p.add_argument("--browser", action="store_true",
                   help="відкрити студію у звичайному браузері (старий спосіб, з чорним вікном)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="порт сервера (за замовчуванням 8000)")
    return p.parse_args(argv)


def use_window(args) -> bool:
    return sys.platform == "win32" and not args.browser


def port_busy(port: int, host: str = HOST) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def wait_for_port(port: int, timeout: float = 30.0, alive=lambda: True) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if port_busy(port):
            return True
        if not alive():
            return False
        time.sleep(0.2)
    return False


def redirect_output_to_log(path: Path = WINDOW_LOG) -> None:
    """Under pythonw there is no console: sys.stdout/stderr are None and any print would fail.
    Everything goes to studio_window.log instead (started afresh when it grows past 5 MB)."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        if path.exists() and path.stat().st_size > WINDOW_LOG_MAX_BYTES:
            path.unlink()
        f = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        f = open(os.devnull, "w", encoding="utf-8")
    f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    sys.stdout = f
    sys.stderr = f


def hide_child_consoles() -> None:
    """Without a console of our own, every ffmpeg / yt-dlp started by the studio would flash a black
    window. CREATE_NO_WINDOW for all child processes, except those that ask for their own console
    (the updater window)."""
    if sys.platform != "win32":
        return
    import subprocess
    if getattr(subprocess.Popen, "_studio_no_window", False):
        return
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    new_console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
    original_init = subprocess.Popen.__init__

    def __init__(self, *a, **kw):
        flags = kw.get("creationflags") or 0
        if not flags & new_console:
            kw["creationflags"] = flags | no_window
        original_init(self, *a, **kw)

    subprocess.Popen.__init__ = __init__
    subprocess.Popen._studio_no_window = True


def has_console() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except Exception:
        return True


def is_dev_checkout() -> bool:
    return (PROJECT_ROOT / ".git").exists()


def storage_dir() -> Path:
    """WebView2 profile (localStorage: theme and so on). Outside the studio folder, so an update never touches it."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "StudioMomentiv" / "webview"


def studio_busy() -> bool:
    try:
        from backend import db
        return db.analysis_running()
    except Exception as e:
        log.warning(f"Could not check the queue before closing: {e}")
        return False


def open_browser(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception as e:
        print(f"[!] Не вдалося автоматично відкрити браузер: {e}")
        print(f"[*] Будь ласка, відкрийте посилання вручну: {url}")


def open_browser_delayed(url: str, delay: float = 1.2):
    """Opens default browser after a short delay to let server start listening."""
    time.sleep(delay)
    open_browser(url)


def print_banner() -> None:
    print("======================================================================")
    print("⚡  AI VIDEO MOMENTS ANALYZER STUDIO")
    print("    Миттєве зчитування відео, виявлення найкращих періодів часу та хуків")
    print("======================================================================")
    # Probe hardware (cached in AppState). Logging first: the probe says in the log why NVENC is off.
    try:
        from logger import setup_logging
        setup_logging()
        from state import app_state
        caps = app_state.get_gpu_capabilities()
        if caps.has_nvenc:
            gpu_str = caps.nvenc_device_name or "NVIDIA GeForce GPU"
            print(f"[*] 🟢 Апаратне прискорення: {gpu_str} (NVENC 1080x1920)")
        else:
            print("[*] 💻 Режим рендерингу: Процесор CPU (libx264)")
    except Exception as exc:
        log.debug("Не вдалося вивести режим рендеру: %s", exc)


def load_webview():
    """pywebview with the Edge WebView2 engine, or None (then the studio opens in the browser)."""
    try:
        import webview
    except Exception as e:
        print(f"[!] Немає pywebview ({e}), відкриваю студію в браузері.")
        return None
    try:
        from webview.platforms.winforms import _is_chromium
        if not _is_chromium():
            print("[!] На комп'ютері немає Microsoft Edge WebView2, відкриваю студію в браузері.")
            return None
    except Exception as e:
        print(f"[!] Не вдалося перевірити WebView2 ({e}), пробую все одно.")
    return webview


def _enable_browser_keys(window) -> None:
    """pywebview turns off F5 / Ctrl+F5 and the right-click menu (copy / paste a link) outside debug mode."""
    try:
        from System import Func, Type
        form = window.native

        def _apply():
            s = form.browser.webview.CoreWebView2.Settings
            s.AreBrowserAcceleratorKeysEnabled = True
            s.AreDefaultContextMenusEnabled = True

        form.Invoke(Func[Type](_apply))
    except Exception as e:
        log.warning(f"Could not enable browser keys: {e}")


def _make_zoom_applier(window):
    def apply(percent: int) -> None:
        try:
            from System import Func, Type
            window.native.Invoke(Func[Type](lambda: setattr(window.native.browser.webview, "ZoomFactor", percent / 100.0)))
        except Exception as e:
            log.warning(f"Could not set zoom: {e}")
    return apply


def _register_app_name() -> None:
    """The notification is signed with this name and icon; without it Windows shows the raw app id."""
    import winreg
    icon = PROJECT_ROOT / "assets" / "icon.ico"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_USER_MODEL_ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, WINDOW_TITLE)
        if icon.exists():
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon))


def _flash_taskbar(hwnd: int) -> None:
    """Highlights the taskbar button until the window is opened: «Не турбувати» hides the notification itself."""
    import ctypes
    from ctypes import wintypes

    class FLASHWINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                    ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]

    tray, until_foreground = 0x2, 0xC  # FLASHW_TRAY, FLASHW_TIMERNOFG
    info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, tray | until_foreground, 3, 0)
    ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))


def _make_notifier(window):
    """Function (title, text) that shows a Windows notification; a click on it opens the studio.
    It is a tray icon with a balloon (Windows 10/11 draw it as a usual notification): no extra library.
    The icon stays until the user is back in the studio, so the message is not lost overnight."""
    tray = {"icon": None}

    def remove(*_):
        icon, tray["icon"] = tray["icon"], None
        if icon is not None:
            icon.Visible = False
            icon.Dispose()

    def open_studio(*_):
        import ctypes
        from System.Windows.Forms import FormWindowState
        form = window.native
        if form.WindowState == FormWindowState.Minimized:
            ctypes.windll.user32.ShowWindow(form.Handle.ToInt32(), 9)  # SW_RESTORE: maximized stays maximized
        form.Activate()
        remove()

    def show(title: str, text: str) -> None:
        import ctypes
        from System import Func, Type
        from System.Drawing import Icon, SystemIcons
        from System.Windows.Forms import NotifyIcon, ToolTipIcon
        form = window.native

        def _apply():
            user32, hwnd = ctypes.windll.user32, form.Handle.ToInt32()
            # a window that was just minimised can still be reported as the foreground one
            if user32.GetForegroundWindow() == hwnd and not user32.IsIconic(hwnd):
                return  # the user is looking at the studio: the page itself says it
            remove()
            _flash_taskbar(hwnd)
            path = PROJECT_ROOT / "assets" / "icon.ico"
            icon = NotifyIcon()
            icon.Icon = Icon(str(path)) if path.exists() else SystemIcons.Application
            icon.Text = WINDOW_TITLE
            icon.BalloonTipClicked += open_studio
            icon.Click += open_studio
            icon.Visible = True
            tray["icon"] = icon
            icon.ShowBalloonTip(10000, title, text, getattr(ToolTipIcon, "None"))
            log.info("Queue finished: Windows notification shown.")

        form.Invoke(Func[Type](_apply))

    def connect() -> None:
        """Back in the studio (or closing it): the tray icon is not needed any more."""
        window.native.Activated += remove
        window.native.FormClosed += remove

    show.connect = connect
    return show


def run_window(webview, url: str, own_server: bool) -> None:
    """Shows the studio window and returns when it is closed. Raises if the window cannot start."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    debug_port = os.environ.get("STUDIO_REMOTE_DEBUG_PORT", "")
    if debug_port.isdigit():  # для перевірок розробника: Playwright connect_over_cdp
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(debug_port)

    window = webview.create_window(WINDOW_TITLE, url, maximized=True, min_size=(1100, 700),
                                   confirm_close=False)

    def on_closing():
        if own_server and studio_busy():
            return bool(window.create_confirmation_dialog(WINDOW_TITLE, BUSY_QUESTION))
        return True

    def pick_folder(start: str):
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        chosen = window.create_file_dialog(kind, directory=start)
        return chosen[0] if chosen else None

    try:
        from backend import downloads
        downloads.set_folder_picker(pick_folder)
    except Exception as e:
        log.warning(f"Folder dialog not connected: {e}")

    window.events.closing += on_closing
    window.events.loaded += lambda: _enable_browser_keys(window)

    try:
        from backend import ui_zoom
        from config_loader import app_config
        ui_zoom.set_applier(_make_zoom_applier(window))
        window.events.loaded += lambda: ui_zoom.apply(app_config.studio.ui_zoom)
    except Exception as e:
        log.warning(f"Zoom not connected: {e}")

    try:
        from backend import notifier
        if sys.platform == "win32":
            _register_app_name()
        notify = _make_notifier(window)
        window.events.shown += notify.connect
        notifier.set_notifier(notify)
    except Exception as e:
        log.warning(f"Notifications not connected: {e}")

    store = storage_dir()
    store.mkdir(parents=True, exist_ok=True)
    icon = PROJECT_ROOT / "assets" / "icon.ico"
    webview.start(
        gui="edgechromium",
        private_mode=False,
        storage_path=str(store),
        debug=is_dev_checkout(),
        icon=str(icon) if icon.exists() else None,
    )


def focus_existing_window() -> bool:
    """Brings an already open studio window to the front. True if there was one."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if not hwnd:
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def make_server(port: int):
    import uvicorn
    config = uvicorn.Config("backend.server:app", host=HOST, port=port, reload=False, log_level="info")
    return uvicorn.Server(config)


def main_browser(port: int) -> None:
    """The old way: server in the foreground, default browser."""
    url = f"http://{HOST}:{port}"
    # Студія вже запущена (наприклад, двічі клікнули ярлик): просто відкриваємо її в браузері
    if port_busy(port):
        print("[*] Студія вже працює, відкриваю її в браузері.")
        open_browser(url)
        return
    print(f"[*] 🚀 Запуск веб-студії: {url}")
    print("[*] 🌐 Браузер відкриється автоматично...")
    print("======================================================================")
    print("[i] Для завершення роботи закрийте це вікно або натисніть Ctrl+C")
    print("")
    threading.Thread(target=open_browser_delayed, args=(url,), daemon=True).start()
    make_server(port).run()


def browser_fallback(port: int) -> None:
    """The window is not possible here. With a console: the old way right in it. Under pythonw
    (no console, nothing to close the server with) start the old way in its own console window."""
    if has_console():
        return main_browser(port)
    import subprocess
    python = Path(sys.executable).with_name("python.exe")
    if not python.exists():
        python = Path(sys.executable)
    subprocess.Popen([str(python), str(PROJECT_ROOT / "run_studio.py"), "--browser", "--port", str(port)],
                     cwd=str(PROJECT_ROOT), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                     close_fds=True)


def main_window(port: int) -> None:
    url = f"http://{HOST}:{port}"
    webview = load_webview()
    if webview is None:
        return browser_fallback(port)

    if port_busy(port):
        # Студія вже працює (двічі клікнули ярлик): показуємо її вікно, без другого сервера
        if focus_existing_window():
            print("[*] Студія вже працює, показую її вікно.")
            return
        print("[*] Студія вже працює, відкриваю її вікно.")
        try:
            run_window(webview, url, own_server=False)
        except Exception as e:
            print(f"[!] Вікно студії не відкрилось ({e}), відкриваю в браузері.")
            open_browser(url)
        return

    print(f"[*] 🚀 Запуск студії: {url}")
    server = make_server(port)
    thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    thread.start()
    if not wait_for_port(port, timeout=30, alive=thread.is_alive):
        print("[!] Сервер студії не запустився за 30 с, дивись повідомлення вище.")
        if not thread.is_alive():
            return
    try:
        run_window(webview, url, own_server=True)
    except Exception as e:
        log.exception("Window failed")
        print(f"[!] Вікно студії не відкрилось ({e}), відкриваю в браузері.")
        server.should_exit = True
        thread.join(timeout=10)
        return browser_fallback(port)
    print("[*] Вікно закрито, зупиняю студію.")
    server.should_exit = True
    thread.join(timeout=5)


def main(argv=None) -> None:
    os.chdir(PROJECT_ROOT)
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    redirect_output_to_log()
    args = parse_args(argv)

    from utils import register_cuda_dll_dirs, setup_console_encoding
    setup_console_encoding()
    register_cuda_dll_dirs()
    if not has_console():
        hide_child_consoles()
    import child_guard  # ffmpeg dies with the studio; leftovers of an older run are ended now
    child_guard.install()
    left = child_guard.kill_leftovers(PROJECT_ROOT)
    if left:
        print(f"[*] Завершено {left} осиротілих ffmpeg від попереднього запуску.")

    print_banner()
    if use_window(args):
        main_window(args.port)
        sys.stdout.flush()
        os._exit(0)  # жодного «завислого» процесу після закриття вікна
    else:
        main_browser(args.port)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[*] Роботу студії успішно завершено.")
    except Exception as e:
        print(f"\n[!] Виникла помилка: {e}")
        if sys.stdin is not None and has_console():
            input("\nНатисніть Enter для виходу...")
