"""Native Qt window for GameHub (PySide6 + Qt WebEngine).

The UI page (ui/index.html) is shown in a QWebEngineView. Every request it makes (the page itself,
/api/*, cover art, icons) goes through a private "gl://" URL scheme that is answered in-process by
launcher.Router: there is no web server and no browser involved.
"""

import ctypes
import ctypes.wintypes as wt
import getpass
import json
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor

import shiboken6
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
                                     QWebEngineUrlRequestJob, QWebEngineUrlScheme,
                                     QWebEngineUrlSchemeHandler)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMenu, QSystemTrayIcon

from library import APP_DIR, LIB_PATH, display_name

SCHEME = b"gl"
APP_ID = "GameLauncher.App"
INSTANCE = "GameLauncher-" + "".join(c for c in getpass.getuser() if c.isalnum())


# ---------------------------------------------------------------- custom title bar (Win32)
# The window keeps a normal resizable Windows frame (so snapping, Win+arrows, the minimize/maximize
# animations, rounded corners and the shadow all keep working), but the frame's title bar is
# removed via WM_NCCALCSIZE and the page draws its own (#tbar in index.html). WM_NCHITTEST tells
# Windows which part of the page is the draggable title strip and where the resize edges are.
TITLE_H = 34        # CSS px, must match --tb in index.html
BUTTONS_W = 46 * 3  # CSS px, the min / max / close buttons on the right of the strip
RESIZE = 6          # px, invisible resize border inside the window edge
REVEAL_DELAY_MS = int(os.environ.get("GAMEHUB_REVEAL_MS", "400"))

WM_NCCALCSIZE, WM_NCHITTEST, WM_NCACTIVATE = 0x0083, 0x0084, 0x0086
HTCLIENT, HTCAPTION = 1, 2
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 10, 11, 12, 13, 14, 15, 16, 17
WS_CAPTION, WS_THICKFRAME, WS_SYSMENU = 0x00C00000, 0x00040000, 0x00080000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00020000, 0x00010000

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = (wt.HWND, ctypes.c_int)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wt.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.MonitorFromWindow.restype = wt.HMONITOR
user32.MonitorFromWindow.argtypes = (wt.HWND, wt.DWORD)
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = (wt.HWND, ctypes.c_uint, wt.WPARAM, wt.LPARAM)


class MARGINS(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wt.RECT * 3), ("lppos", ctypes.c_void_p)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def _dwm_attr(hwnd, attr, value):
    try:
        v = ctypes.c_int(value)
        dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except (OSError, AttributeError):
        pass


def _register_scheme():
    s = QWebEngineUrlScheme(SCHEME)
    s.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    F = QWebEngineUrlScheme.Flag
    s.setFlags(F.SecureScheme | F.LocalAccessAllowed | F.CorsEnabled | F.FetchApiAllowed |
               F.ContentSecurityPolicyIgnored)
    QWebEngineUrlScheme.registerScheme(s)


class SchemeHandler(QWebEngineUrlSchemeHandler):
    """Answers gl://app/... requests with launcher.Router, off the UI thread."""
    finished = Signal(object, object)

    def __init__(self, route, log, parent=None):
        super().__init__(parent)
        self.route, self.log = route, log
        self.pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="gl")
        self.finished.connect(self._reply, Qt.ConnectionType.QueuedConnection)

    def requestStarted(self, job):
        url = job.requestUrl()
        path = url.path(QUrl.ComponentFormattingOption.FullyEncoded) or "/"
        if url.hasQuery():
            path += "?" + url.query(QUrl.ComponentFormattingOption.FullyEncoded)
        method = bytes(job.requestMethod()).decode("ascii", "replace").upper()
        headers = {}
        try:
            for k, v in job.requestHeaders().items():
                headers[bytes(k).decode("latin-1")] = bytes(v).decode("latin-1")
        except Exception:
            pass
        body = b""
        dev = job.requestBody()
        if dev is not None:
            if not dev.isOpen():
                dev.open(QIODevice.OpenModeFlag.ReadOnly)
            body = bytes(dev.readAll())
        self.pool.submit(self._work, job, method, path, headers, body)

    def _work(self, job, method, path, headers, body):
        try:
            res = self.route(method, path, headers, body)
        except Exception:
            self.log(traceback.format_exc())
            res = (500, "application/json", json.dumps({"error": "Internal error"}).encode(), None)
        self.finished.emit(job, res)

    def _reply(self, job, res):
        if not shiboken6.isValid(job):  # the page went away before we answered
            return
        code, ctype, data, cache = res
        if code >= 400:
            if not ctype.startswith("application/json"):
                job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound if code == 404
                         else QWebEngineUrlRequestJob.Error.RequestDenied)
                return
            # custom schemes always answer "200 OK": the page reads the real status from _status
            try:
                obj = json.loads(data or b"{}")
            except ValueError:
                obj = {}
            obj["_status"] = code
            data = json.dumps(obj).encode("utf-8")
        buf = QBuffer(job)
        buf.setData(QByteArray(data))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(ctype.encode("ascii", "replace"), buf)


class Page(QWebEnginePage):
    """Web links (Google image search, steamgriddb.com) open in the normal browser."""

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(self, _type):  # window.open(...): hand the address to the system browser
        tmp = QWebEnginePage(self.profile(), self)

        def go(u):
            if u.scheme() in ("http", "https"):
                QDesktopServices.openUrl(u)
            tmp.deleteLater()
        tmp.urlChanged.connect(go)
        return tmp


class Window(QMainWindow):
    def __init__(self, backend, url, icon_path):
        super().__init__()
        self.backend = backend
        self.tray = None
        self.quit_pending = False
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("GameHub")
        self.set_icon(icon_path)
        self.resize(1440, 900)
        self.setMinimumSize(900, 600)
        self.view = QWebEngineView(self)
        self.view.setPage(Page(PROFILE, self.view))
        self.view.page().setBackgroundColor(QColor("#05060a"))
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setCentralWidget(self.view)
        self.setStyleSheet("QMainWindow{background:#05060a}")
        self.view.loadFinished.connect(self.on_loaded)
        self.view.load(QUrl(url + "&frameless=1"))

    def set_icon(self, path):
        if path and os.path.isfile(path):
            self.setWindowIcon(QIcon(path))
            QApplication.setWindowIcon(QIcon(path))

    # ------------------------------------------------------------ frame
    def native_frame(self):
        """Give the frameless Qt window back a real Windows frame (minus the title bar)."""
        hwnd = int(self.winId())
        style = user32.GetWindowLongPtrW(hwnd, -16)  # GWL_STYLE
        user32.SetWindowLongPtrW(hwnd, -16, style | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU |
                                 WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        try:  # 1px of "frame" inside the window keeps the drop shadow
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(MARGINS(0, 0, 1, 0)))
        except (OSError, AttributeError):
            pass
        _dwm_attr(hwnd, 20, 1)            # dark mode (dark system menus / borders)
        _dwm_attr(hwnd, 33, 2)            # rounded corners (Windows 11)
        _dwm_attr(hwnd, 34, 0x00241E1C)   # thin border colour, COLORREF 0x00BBGGRR
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)  # SWP_FRAMECHANGED

    def nativeEvent(self, event_type, message):
        try:
            msg = wt.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0
        if msg.message == WM_NCCALCSIZE and msg.wParam:
            if user32.IsZoomed(msg.hWnd):
                # maximized windows hang over the screen edge by the frame size: fit the work area
                mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
                if user32.GetMonitorInfoW(user32.MonitorFromWindow(msg.hWnd, 2), ctypes.byref(mi)):
                    NCCALCSIZE_PARAMS.from_address(msg.lParam).rgrc[0] = mi.rcWork
            return True, 0  # the whole window is client area: no system title bar
        if msg.message == WM_NCACTIVATE and not os.environ.get("GAMEHUB_NO_NCFIX"):
            # Focus moved to/from the window (e.g. a game opened). By default Windows now repaints
            # the old title bar and frame on top of the page for a moment: that was the flash.
            # lParam -1 = update the active state without painting the frame.
            return True, user32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, -1)
        if msg.message == WM_NCHITTEST:
            pt = wt.POINT(ctypes.c_short(msg.lParam & 0xFFFF).value, ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value)
            user32.ScreenToClient(msg.hWnd, ctypes.byref(pt))
            rc = wt.RECT()
            user32.GetClientRect(msg.hWnd, ctypes.byref(rc))
            dpr = self.devicePixelRatioF()
            x, y, w, h = pt.x, pt.y, rc.right, rc.bottom
            if not user32.IsZoomed(msg.hWnd):
                b = max(1, round(RESIZE * dpr))
                left, right, top, bottom = x < b, x >= w - b, y < b, y >= h - b
                if top and left: return True, HTTOPLEFT
                if top and right: return True, HTTOPRIGHT
                if bottom and left: return True, HTBOTTOMLEFT
                if bottom and right: return True, HTBOTTOMRIGHT
                if left: return True, HTLEFT
                if right: return True, HTRIGHT
                if top: return True, HTTOP
                if bottom: return True, HTBOTTOM
            if y < TITLE_H * dpr and x < w - BUTTONS_W * dpr:
                return True, HTCAPTION  # drag, double-click to maximize, snap, right-click system menu
            return True, HTCLIENT
        return False, 0

    def on_loaded(self, ok):
        self.push_state()
        if ok:  # got this far without crashing: the graphics mode works on this PC
            try:
                os.remove(GL_MARKER)
            except OSError:
                pass

    def reveal_when_ready(self):
        """Show the window only once the page has drawn its first screen.

        Shown straight away, the window is see-through, then black, then the page pops in. So it
        starts invisible (it still renders) and turns visible when the page says it's ready, or
        after a few seconds at the latest."""
        self._revealed = False
        # 1%, not 0: Windows doesn't draw a fully transparent window, and it would then appear
        # with a stale, half-drawn picture
        self.setWindowOpacity(0.01)
        self.show()
        self._ready_tries = 0
        self._ready_timer = QTimer(self)
        self._ready_timer.timeout.connect(self._check_ready)
        self._ready_timer.start(40)

    def _check_ready(self):
        self._ready_tries += 1
        if self._ready_tries > 150:  # ~6 s: show whatever is there
            return self._reveal()
        self.view.page().runJavaScript("!!window.__ready", 0, lambda ok: ok and self._reveal())

    def _reveal(self):
        if getattr(self, "_revealed", True):
            return
        self._revealed = True
        self._ready_timer.stop()
        # the picture on screen trails the page by a few frames: give it time to catch up
        QTimer.singleShot(REVEAL_DELAY_MS, lambda: self.setWindowOpacity(1.0))

    def push_state(self):
        st = json.dumps({"max": self.isMaximized(), "active": self.isActiveWindow()})
        self.view.page().runJavaScript(f"window.__winState && window.__winState({st})")

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (e.Type.WindowStateChange, e.Type.ActivationChange):
            self.push_state()

    def window_action(self, action):
        if action == "min":
            self.showMinimized()
        elif action == "max":
            self.showNormal() if self.isMaximized() else self.showMaximized()
        elif action == "close":
            self.close()
        elif action in ("tray", "quit"):  # answer from the "exit or tray?" dialog
            self.close_as(action)

    def bring_up(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        try:  # Windows blocks focus stealing unless we ask nicely
            ctypes.windll.user32.SetForegroundWindow(int(self.winId()))
        except (OSError, AttributeError):
            pass

    def closeEvent(self, e):
        """✕, Alt+F4 or the taskbar: exit, go to the tray, or ask (the user's choice in Settings)."""
        e.ignore()
        if not (self.tray and self.tray.enabled()):
            return self.request_quit()
        choice = self.backend.lib.settings.get("close_action") or "ask"
        if choice != "ask":
            return self.close_as(choice)
        self.bring_up()

        def asked(ok):
            if not ok:  # page not ready: don't leave the user unable to close the window
                self.request_quit()
        self.view.page().runJavaScript(
            "typeof showCloseAsk === 'function' ? (showCloseAsk(), true) : false", 0, asked)

    def close_as(self, choice):
        if choice == "tray" and self.tray and self.tray.enabled():
            self.hide()  # keep running next to the clock
            self.tray.hint_once()
        else:
            self.request_quit()

    def request_quit(self):
        if self.backend.lib.running > 0:
            # a game started from here is still open: keep counting its play time, then quit
            self.hide()
            self.quit_pending = True
            if self.tray:
                self.tray.icon.setToolTip("GameHub – closes when your game exits")
            return
        QApplication.quit()

    def run_js(self, code):
        self.view.page().runJavaScript(code)


MENU_CSS = """
QMenu{background:#12141c;color:#e8eaf2;border:1px solid #2a2e3d;border-radius:12px;padding:6px;font:9.5pt 'Segoe UI'}
QMenu::item{padding:7px 28px 7px 10px;border-radius:7px;margin:1px 0}
QMenu::item:selected{background:#2b2650;color:#fff}
QMenu::item:disabled{color:#6b7186;background:transparent;font-size:8pt}
QMenu::separator{height:1px;background:#262a37;margin:5px 8px}
QMenu::icon{padding-left:8px}
"""


class Tray(QObject):
    """Icon next to the clock: open the window, launch a recent game, scan, quit.

    While the window is hidden it also looks for newly installed games now and then and shows a
    notification when it finds one."""
    BACKGROUND_SCAN_MS = 20 * 60 * 1000

    def __init__(self, win, backend, icon_path, log):
        super().__init__(win)
        self.win, self.backend, self.log = win, backend, log
        self.icon = QSystemTrayIcon(QIcon(icon_path), self)
        self.icon.setToolTip("GameHub")
        self.menu = QMenu()
        self.menu.setStyleSheet(MENU_CSS)
        self.menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.menu.setWindowFlags(self.menu.windowFlags() | Qt.WindowType.FramelessWindowHint |
                                 Qt.WindowType.NoDropShadowWindowHint)
        self.menu.aboutToShow.connect(self.build)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.on_activated)
        self.icon.messageClicked.connect(self.on_message)
        self.icon.show()
        self.build()
        self._was_scanning = False
        self._notify = False      # the user asked for this scan: always say how it went
        self._open_new = False    # clicking the notification opens the "New games" page
        poll = QTimer(self)
        poll.timeout.connect(self.poll_scan)
        poll.start(1500)
        bg = QTimer(self)
        bg.timeout.connect(self.background_scan)
        bg.start(self.BACKGROUND_SCAN_MS)

    def enabled(self):
        return QSystemTrayIcon.isSystemTrayAvailable()

    def set_icon(self, path):
        if path and os.path.isfile(path):
            self.icon.setIcon(QIcon(path))

    def hint_once(self):
        s = self.backend.lib.settings
        if s.get("tray_hint_shown"):
            return
        self.icon.showMessage("GameHub is still running",
                              "It's here next to the clock. Click to open it, right-click for recent games or Quit.",
                              QSystemTrayIcon.MessageIcon.Information, 6000)
        with self.backend.lib.lock:
            s["tray_hint_shown"] = True
            self.backend.lib.save()

    # ------------------------------------------------------------ menu
    def build(self):
        m = self.menu
        m.clear()
        a = m.addAction("Open GameHub", self.open)
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        try:
            with self.backend.lib.lock:
                games = [self.backend.game_json(g) for g in self.backend.lib.games.values() if not g.get("hidden")]
        except Exception:
            self.log(traceback.format_exc())
            games = []
        recent = sorted((g for g in games if g["last_played"]), key=lambda g: -g["last_played"])[:6]
        if recent:
            m.addSeparator()
            m.addAction("RECENTLY PLAYED").setEnabled(False)
            for g in recent:
                ic = self.backend.icon_path(self.backend.lib.games.get(g["id"]) or {"id": g["id"]})
                act = m.addAction(QIcon(ic) if ic else QIcon(), g["name"])
                act.triggered.connect(lambda _=False, gid=g["id"]: self.launch(gid))
        m.addSeparator()
        scan = m.addAction("Scanning for games…" if self.backend.scanning else "Scan for new games", self.scan)
        scan.setEnabled(not self.backend.scanning)
        m.addSeparator()
        m.addAction("Quit GameHub", self.quit)

    def on_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open()

    def open(self):
        self.win.quit_pending = False
        self.win.bring_up()

    def launch(self, gid):
        g = self.backend.lib.games.get(gid)
        if not g:
            return
        try:
            self.backend.lib.launch(g)
            self.icon.showMessage("Launching", display_name(g), QSystemTrayIcon.MessageIcon.NoIcon, 2500)
        except Exception as e:
            self.log(traceback.format_exc())
            self.icon.showMessage("Couldn't start the game", str(e), QSystemTrayIcon.MessageIcon.Warning, 6000)
        if self.win.isVisible():
            self.win.run_js("load({animate: false, keepDetail: true})")

    def quit(self):
        self.win.request_quit()

    # ------------------------------------------------------------ new games
    def scan(self):
        self._notify = True
        self.backend.start_scan()

    def background_scan(self):
        if not self.win.isVisible() and self.enabled() and not self.backend.scanning:
            self.backend.start_scan()

    def poll_scan(self):
        scanning = self.backend.scanning
        if self._was_scanning and not scanning:
            self.scan_done(self.backend.scan_result or {})
        self._was_scanning = scanning

    def scan_done(self, r):
        notify, self._notify = self._notify, False
        if self.win.isVisible():
            self.win.run_js("load({animate: false, keepDetail: true})")
        if r.get("status") != "ok":
            return
        if r.get("added") and (notify or not self.win.isVisible()):
            new = sorted((g for g in self.backend.lib.games.values() if g.get("new") and not g.get("hidden")),
                         key=lambda g: -(g.get("added") or 0))
            names = [display_name(g) for g in new[:3]]
            title = "New game found" if len(new) <= 1 else f"{len(new)} new games found"
            body = ", ".join(names) + (" and more" if len(new) > 3 else "") if names else "Open GameHub to see it."
            self._open_new = True
            self.icon.showMessage(title, body + "\nClick to see them.", QSystemTrayIcon.MessageIcon.Information, 10000)
        elif notify:
            self.icon.showMessage("No new games", "Your library is up to date.",
                                  QSystemTrayIcon.MessageIcon.Information, 4000)

    def on_message(self):
        self.open()
        if self._open_new:
            self._open_new = False
            self.win.run_js("load({animate: false}).then(() => go('new'))")


class Bridge(QObject):
    icon_changed = Signal(str)
    window_action = Signal(str)
    pick = Signal(object)  # {"kind", "initial"} -> fills in "path"; blocks the asking thread


def pick_dialog(win, req):
    """Native Windows open-file / choose-folder dialog, on the UI thread."""
    kind, initial = req.get("kind"), req.get("initial") or ""
    if not initial:  # don't start in the app's own folder
        home = os.path.expanduser("~")
        initial = {"image": os.path.join(home, "Pictures"), "folder": home}.get(
            kind, os.environ.get("ProgramFiles", home))
        if not os.path.isdir(initial):
            initial = home
    if kind == "folder":
        path = QFileDialog.getExistingDirectory(win, "Choose a folder that contains games", initial)
    elif kind == "image":
        path = QFileDialog.getOpenFileName(win, "Choose an image", initial,
                                           "Images (*.jpg *.jpeg *.png *.webp *.gif);;All files (*.*)")[0]
    else:
        path = QFileDialog.getOpenFileName(win, "Choose the game's .exe", initial,
                                           "Programs & shortcuts (*.exe *.lnk *.bat *.cmd *.url);;All files (*.*)",
                                           options=QFileDialog.Option.DontResolveSymlinks)[0]
    req["path"] = path or ""


PROFILE = None


def ping_existing():
    """True if GameHub is already open (it is asked to show its window)."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE)
    if not sock.waitForConnected(400):
        return False
    sock.write(b"show")
    sock.flush()
    sock.waitForBytesWritten(400)
    sock.disconnectFromServer()
    return True


GL_MARKER = os.path.join(APP_DIR, "opengl-starting")


def pick_graphics():
    """Choose how the window is drawn, before Qt starts.

    Qt's default on Windows (Direct3D 11) makes the page flash half-drawn now and then, mostly when
    focus changes or the graphics card is busy (a known Qt WebEngine problem, worst on NVIDIA).
    OpenGL doesn't. If an OpenGL start ever fails to show the page, the next start goes back to
    Direct3D by itself. Returns "opengl", "d3d11" or "opengl-failed"."""
    if os.environ.get("QSG_RHI_BACKEND"):  # set by hand: leave it alone
        return os.environ["QSG_RHI_BACKEND"]
    try:
        with open(LIB_PATH, encoding="utf-8") as f:
            settings = json.load(f).get("settings", {})
    except (OSError, ValueError):
        settings = {}
    if settings.get("opengl", True) is False or settings.get("opengl_failed"):
        return "d3d11"
    if os.path.exists(GL_MARKER):  # the last OpenGL start never got as far as showing the page
        return "opengl-failed"
    os.environ["QSG_RHI_BACKEND"] = "opengl"
    return "opengl"


def run(make_backend, route, icon_path, log, set_hooks):
    """Start the Qt app. make_backend() is only called if no other copy is running."""
    global PROFILE
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # own taskbar icon
    except (OSError, AttributeError):
        pass
    graphics = pick_graphics()
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-features=Translate --force-dark-mode")
    _register_scheme()
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication([])
    app.setApplicationName("GameHub")
    app.setOrganizationName("GameLauncher")
    app.setQuitOnLastWindowClosed(False)
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    except AttributeError:
        pass

    if ping_existing():
        return 0
    QLocalServer.removeServer(INSTANCE)  # clean up after a crash
    server = QLocalServer()
    server.listen(INSTANCE)

    backend = make_backend()
    if graphics == "opengl-failed":
        log("OpenGL start failed last time: switched to Direct3D")
        with backend.lib.lock:
            backend.lib.settings["opengl_failed"] = True
            backend.lib.save()
        try:
            os.remove(GL_MARKER)
        except OSError:
            pass
    elif graphics == "opengl":
        try:  # removed once the page is on screen (Window._reveal)
            os.makedirs(APP_DIR, exist_ok=True)
            open(GL_MARKER, "w").close()
        except OSError:
            pass

    data_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "GameLauncher", "qt")
    PROFILE = QWebEngineProfile("GameLauncher", app)
    PROFILE.setPersistentStoragePath(os.path.join(data_dir, "storage"))
    PROFILE.setCachePath(os.path.join(data_dir, "cache"))
    PROFILE.setHttpUserAgent(PROFILE.httpUserAgent() + " GameLauncher")
    st = PROFILE.settings()
    st.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
    st.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
    st.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)
    handler = SchemeHandler(route, log, app)
    PROFILE.installUrlSchemeHandler(SCHEME, handler)

    win = Window(backend, f"gl://app/?t={backend.token}", icon_path)
    win.native_frame()
    # Opened by Windows at sign-in with "start minimized" on: wait in the tray instead of popping up
    quiet = ("--startup" in sys.argv and backend.lib.settings.get("start_minimized")
             and QSystemTrayIcon.isSystemTrayAvailable())
    if not quiet:
        win.reveal_when_ready()

    if QSystemTrayIcon.isSystemTrayAvailable():
        win.tray = Tray(win, backend, icon_path, log)

    bridge = Bridge()
    bridge.icon_changed.connect(win.set_icon, Qt.ConnectionType.QueuedConnection)
    if win.tray:
        bridge.icon_changed.connect(win.tray.set_icon, Qt.ConnectionType.QueuedConnection)
    bridge.window_action.connect(win.window_action, Qt.ConnectionType.QueuedConnection)
    bridge.pick.connect(lambda req: pick_dialog(win, req), Qt.ConnectionType.BlockingQueuedConnection)

    def pick(kind, initial):  # called from a request thread: wait for the dialog on the UI thread
        req = {"kind": kind, "initial": initial}
        bridge.pick.emit(req)
        return req.get("path", "")
    # app icon picked in Settings -> window/taskbar icon; title bar buttons -> window; Browse… buttons
    set_hooks(icon=bridge.icon_changed.emit, window=bridge.window_action.emit, pick=pick)

    def on_connection():
        c = server.nextPendingConnection()
        if c:
            c.readyRead.connect(c.readAll)
            c.disconnected.connect(c.deleteLater)
        win.quit_pending = False
        win.bring_up()
    server.newConnection.connect(on_connection)

    # Quit asked for while a game was running: quit once the game exits.
    watch = QTimer(app)
    watch.timeout.connect(lambda: (win.quit_pending and not win.isVisible() and backend.lib.running == 0)
                          and app.quit())
    watch.start(2000)

    code = app.exec()
    if win.tray:
        win.tray.icon.hide()
    handler.pool.shutdown(wait=False, cancel_futures=True)
    server.close()
    return code
