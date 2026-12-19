"""GameHub (formerly Game Launcher) - entry point.

Shows the UI (ui/index.html) in a native Qt window (qtwin.py, PySide6 + Qt WebEngine); the page's
requests are answered in-process by Router. Without PySide6 it falls back to a small local web
server (127.0.0.1 only, random token) and a chromeless Edge / Chrome / Brave --app window.
The app quits when the window is closed (but keeps running while a game it tracks is open,
so playtime gets saved).
"""

import glob
import hashlib
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import appicon
import icons
import scanner
import sgdb
import updater
from art import Art, _norm as art_norm
from library import APP_DIR, ICON_DIR, Library, display_name

FROZEN = bool(getattr(sys, "frozen", False))  # running as the packaged GameLauncher.exe
HERE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
UI_FILE = os.path.join(HERE, "ui", "index.html")
CHANGELOG_FILE = os.path.join(HERE, "CHANGELOG.md")  # bundled: the "What's new" window reads it
SERVER_FILE = os.path.join(APP_DIR, "server.json")
LOG_FILE = os.path.join(APP_DIR, "log.txt")
FAVICON = os.path.join(APP_DIR, "favicon.png")
VERSION = "1.2.0"
APP_NAME = "GameHub"  # data folders, registry keys etc. keep the old internal name "GameLauncher"
ISSUES_URL = "https://github.com/ChrisRafa/gamehub/issues/new"  # where "Report a problem" sends people
REPORT_KINDS = {"bug": "Bug", "missing": "Game not found", "launch": "Game won't launch",
                "display": "Window / display problem", "idea": "Idea"}


def log(msg):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


class Backend:
    def __init__(self):
        self.lib = Library()
        self.lib.settings.setdefault("covers_online", True)
        self.art = Art()
        self.token = secrets.token_urlsafe(24)
        self.last_ping = time.time()
        self.scanning = False
        self.scan_msg = ""
        self.scan_result = None
        self.cancel_evt = threading.Event()
        self.vr_pending = False
        self._fill_lock = threading.Lock()
        self._fill_again = False
        self.start_vr_fill()
        # "What's new": shown once after GameHub was updated. Not on the very first start (empty library),
        # and not after going back to an older version.
        st = self.lib.settings
        seen = st.get("seen_version")
        if (not seen and not self.lib.games) or (updater.parse_version(seen) and updater.is_newer(seen, VERSION)):
            with self.lib.lock:
                st["seen_version"] = VERSION
                self.lib.save()
        self.update_info = None  # the latest release, when it's newer than this copy
        self.download = updater.Download()
        self.update_wake = threading.Event()  # set to check again right away (the setting was turned on)

    def start_update_loop(self):
        updater.cleanup()  # a setup left from the last update (before anything new can be downloaded)
        threading.Thread(target=self._update_loop, daemon=True).start()

    # ---------------------------------------------------------------- updates
    @property
    def whats_new_pending(self):
        return self.lib.settings.get("seen_version") != VERSION

    def whats_new(self):
        try:
            with open(CHANGELOG_FILE, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = ""
        return {"version": VERSION,
                "sections": updater.notes_since(text, self.lib.settings.get("seen_version"), VERSION)}

    def check_update(self, auto=False):
        info = updater.check(VERSION)
        # an automatic check that finishes after the user turned checks off must not bring the button back
        if not (auto and self.lib.settings.get("update_check", True) is False):
            self.update_info = info if info["available"] else None
        return info

    def _update_loop(self):
        """Check for a new version a little after start, then every 6 hours (or right away when the
        setting is turned back on). Setups left over from earlier updates are deleted."""
        time.sleep(8)
        while True:
            self.update_wake.clear()
            self.download.cleanup_if_idle()
            if self.lib.settings.get("update_check", True) is not False:
                try:
                    self.check_update(auto=True)
                except Exception as e:  # offline, GitHub down...: try again later
                    log(f"Update check failed: {e}")
            self.update_wake.wait(6 * 3600)

    def app_update(self, data):
        action = data.get("action")
        if action == "check":
            info = self.check_update()
            return {k: v for k, v in info.items() if k != "asset"}
        if action == "status":
            return self.download.status()
        if action == "cancel":
            return self.download.stop()
        if action == "page":
            webbrowser.open((self.update_info or {}).get("page") or updater.RELEASES_PAGE)
            return {"ok": True}
        if action in ("download", "install"):
            if not FROZEN:
                raise ValueError("This copy runs from the source code: download the new version from GitHub.")
            if self.lib.running > 0:
                raise ValueError("Close your game first: GameHub has to restart to update.")
            if action == "download":
                info = self.update_info
                if not info:
                    raise ValueError("GameHub is already up to date.")
                if not info.get("verified"):
                    raise ValueError("This update can't be checked automatically. Download it from the GitHub page instead.")
                return self.download.start(info["asset"])  # the state, also if it was already downloaded
            path = self.download.take_for_install()  # only once, even if asked twice
            log(f"Installing update {(self.update_info or {}).get('version')}")
            try:
                updater.install(path)
            except Exception:
                self.download._set(status="ready")
                raise
            return {"ok": True}
        raise ValueError("Unknown update action")

    # ---------------------------------------------------------------- VR
    def vr_support(self, g):
        """'only' | 'supported' | 'none' | '' (not known yet), from Steam's store categories."""
        if g.get("vr_support_override") in ("only", "supported", "none"):
            return g["vr_support_override"]
        if g.get("source") == "Meta":
            return "only"
        appid = g.get("appid") or (g["id"][6:] if g["id"].startswith("steam:") else None)
        if not appid and g.get("art_lookup") is not False and not g.get("cover_url"):
            appid = self.art.appids.get(art_norm(display_name(g)))
        return (self.art.vr_category(appid) or "") if appid else ""

    def auto_vr(self, g):
        cat = self.vr_support(g)
        # "VR Only" on Steam, or "VR Supported" with VR in the title (VRChat, "... VR")
        return cat == "only" or (cat == "supported" and bool(re.search(r"\bVR|VR\b", display_name(g))))

    def is_vr(self, g):
        return bool(g["vr_override"]) if g.get("vr_override") is not None else self.auto_vr(g)

    def start_vr_fill(self):
        if not self.lib.settings.get("covers_online", True):
            return
        with self._fill_lock:
            if self.vr_pending:
                self._fill_again = True  # e.g. a scan finished meanwhile: go over the (new) library once more
                return
            self.vr_pending = True
        threading.Thread(target=self._vr_fill, daemon=True).start()

    def _vr_fill(self):
        """Fetch Steam store VR categories for games we don't know yet (only app ids are sent), and the
        real names of Steam games whose files only say "appid_123"."""
        while True:
            try:
                for gid in list(self.lib.games):
                    g = self.lib.games.get(gid)
                    if g and g.get("name_guess") and g.get("appid"):
                        name = self.art.fetch_steam_name(g["appid"])
                        if name:
                            with self.lib.lock:
                                cur = self.lib.games.get(gid)  # a scan may have replaced the entry meanwhile
                                if cur and cur.get("name_guess"):
                                    cur["name"] = name
                                    cur.pop("name_guess", None)
                                    self.lib.save()
                for g in list(self.lib.games.values()):
                    appid = self.art.appid_of(g, online=True)
                    if appid and self.art.vr_category(appid) is None:
                        self.art.fetch_vr_category(appid)
            except Exception:
                log(traceback.format_exc())
            with self._fill_lock:
                if not self._fill_again:
                    self.vr_pending = False
                    return
                self._fill_again = False

    # ---------------------------------------------------------------- launcher play time
    def steam_times(self):
        """Steam's own play time per app id, re-read only when Steam's files change."""
        steam = scanner.steam_path()
        files = glob.glob(os.path.join(steam, "userdata", "*", "config", "localconfig.vdf")) if steam else []
        sig = tuple(sorted((f, os.path.getmtime(f)) for f in files if os.path.isfile(f)))
        if sig != getattr(self, "_steam_sig", None):
            try:
                self._steam_times = scanner.steam_playtimes()
            except Exception:
                log(traceback.format_exc())
                self._steam_times = {}
            self._steam_sig = sig
        return self._steam_times

    def _cached(self, name, files, loader):
        """Run loader() again only when one of its source files changed."""
        sig = tuple((f, os.path.getmtime(f)) for f in files if os.path.isfile(f))
        cache = self.__dict__.setdefault("_file_cache", {})
        if name not in cache or cache[name][0] != sig:
            try:
                cache[name] = (sig, loader())
            except Exception:
                log(traceback.format_exc())
                cache[name] = (sig, {})
        return cache[name][1]

    def launcher_time(self, g):
        """(seconds, last played, launcher name) recorded by the game's store launcher, or None.

        Steam, GOG Galaxy and itch.io keep hours on the PC; Battle.net only a last-played date.
        Epic keeps play time on its servers only.
        """
        gid, src = g["id"], g.get("source")
        if src == "Steam":
            appid = g.get("appid") or (gid[6:] if gid.startswith("steam:") else None)
            t = self.steam_times().get(str(appid)) if appid else None
            return (t[0], t[1], "Steam") if t else None
        if gid.startswith("gog:"):
            db = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "GOG.com", "Galaxy", "storage",
                              "galaxy-2.0.db")
            t = self._cached("gog", [db, db + "-wal"], scanner.gog_playtimes).get(gid[4:])
            return (t[0], t[1], "GOG Galaxy") if t else None
        if gid.startswith("itch:") and g.get("launcher_time"):
            secs, last = g["launcher_time"]
            return secs, last, "itch.io"
        if gid.startswith("bnet:"):
            cfg = os.path.join(os.environ.get("APPDATA", ""), "Battle.net", "Battle.net.config")
            last = self._cached("bnet", [cfg], scanner.battlenet_lastplayed).get(gid.split(":")[1])
            return (0, last, "Battle.net") if last else None
        return None

    @staticmethod
    def can_direct(g):
        """True when a game normally starts through its launcher but could also run its .exe directly."""
        via_launcher = bool(g.get("launch_uri") or g.get("launcher_cmd"))
        # Store apps, modpacks and Riot games (anti-cheat) only start their own way
        special = g["id"].startswith(("xbox:", "curseforge:", "riot:"))
        exe = g.get("exe") or ""
        return via_launcher and not special and exe.lower().endswith(".exe") and os.path.isfile(exe)

    # ---------------------------------------------------------------- data
    def game_json(self, g):
        lt = self.launcher_time(g)
        own_time, own_last = int(g.get("playtime", 0)), g.get("last_played") or 0
        exe = g.get("exe_override") or g.get("exe") or ""
        iv = hashlib.md5((g.get("icon_override") or exe or g.get("logo") or "").encode("utf-8")).hexdigest()[:8]
        return {
            "id": g["id"], "name": display_name(g), "original_name": g.get("name", ""),
            "source": g.get("source_override") or g.get("source", ""), "detected_source": g.get("source", ""),
            "vr_support_custom": g.get("vr_support_override") or "", "favorite": bool(g.get("favorite")), "hidden": bool(g.get("hidden")),
            # the launcher also counts sessions started from here, so the larger number is the real total
            "last_played": max(own_last, lt[1] if lt else 0), "play_count": g.get("play_count", 0),
            "playtime": max(own_time, lt[0] if lt else 0), "playtime_here": own_time,
            "playtime_launcher": lt[0] if lt else 0, "time_source": lt[2] if lt and lt[0] else "",
            "can_direct": self.can_direct(g), "direct_launch": bool(g.get("direct_launch")) and self.can_direct(g),
            "added": g.get("added") or 0, "new": bool(g.get("new")),
            "install_dir": g.get("install_dir", ""), "exe": g.get("exe") or "",
            "exe_override": g.get("exe_override") or "", "args": g.get("args") or "",
            "args_override": g.get("args_override"),
            # truthy when the game normally starts through its store app (Steam, Battle.net, CurseForge…)
            "launch_uri": g.get("launch_uri") or (" ".join(g["launcher_cmd"]) if g.get("launcher_cmd") else ""),
            "subtitle": g.get("subtitle") or "",
            "vr": self.is_vr(g),
            "vr_support": self.vr_support(g),
            "iv": iv,
            "cover_override": g.get("cover_override") or "", "hero_override": g.get("hero_override") or "",
            "logo_override": g.get("logo_override") or "",
            # changes whenever custom artwork changes, so the UI can bust its image cache
            "av": hashlib.md5(f"{g.get('cover_override')}|{g.get('hero_override')}|{g.get('logo_override')}"
                              .encode("utf-8")).hexdigest()[:8],
        }

    def state(self):
        with self.lib.lock:
            return {
                "games": [self.game_json(g) for g in self.lib.games.values()],
                "settings": {
                    "extra_folders": self.lib.settings.get("extra_folders", []),
                    "deep_scan": bool(self.lib.settings.get("deep_scan")),
                    "covers_online": bool(self.lib.settings.get("covers_online", True)),
                    "close_action": self.lib.settings.get("close_action") or "ask",  # ask | tray | quit
                    "sort": self.lib.settings.get("sort", "name"),
                    "app_icon": self.lib.settings.get("app_icon", appicon.DEFAULT),
                    "autostart": get_autostart(),
                    "start_minimized": bool(self.lib.settings.get("start_minimized")),
                    "opengl": (self.lib.settings.get("opengl", True) is not False
                               and not self.lib.settings.get("opengl_failed")),
                    "opengl_failed": bool(self.lib.settings.get("opengl_failed")),
                    "sgdb": bool(self.lib.settings.get("sgdb_key")),  # the key itself never leaves the server
                    "update_check": self.lib.settings.get("update_check", True) is not False,  # stored as a bool
                },
                "whats_new": self.whats_new_pending,
                "update": ({k: v for k, v in self.update_info.items() if k != "asset"}
                           if self.update_info else None),
                "can_self_update": FROZEN,  # installed with the setup (not running from the source code)
                "icons": [{"id": k, "label": v[0]} for k, v in appicon.ICONS.items()
                          if os.path.isfile(os.path.join(HERE, v[1]))],
                "removed": self.lib.removed_list(),
                "ignored": len(self.lib.removed_list()),
                "vr_pending": self.vr_pending,
                "library_path": os.path.join(APP_DIR, "library.json"),
                "version": VERSION,
                "scan": self.scan_status(),
            }

    def scan_status(self):
        return {"running": self.scanning, "message": self.scan_msg,
                "result": self.scan_result if not self.scanning else None}

    # ---------------------------------------------------------------- scan
    def start_scan(self):
        if self.scanning:
            return
        self.scanning = True
        self.scan_msg = "Starting scan…"
        self.scan_result = None
        self.cancel_evt = threading.Event()
        st = self.lib.settings
        threading.Thread(target=self._scan, args=(list(st.get("extra_folders", [])), bool(st.get("deep_scan"))),
                         daemon=True).start()

    def _scan(self, extra, deep):
        try:
            def progress(m):
                self.scan_msg = m
            found = scanner.scan_all(extra, deep, progress, self.cancel_evt.is_set)
            if self.cancel_evt.is_set():
                self.scan_result = {"status": "cancelled"}
                return
            for g in found:  # real names looked up earlier for "appid_123" Steam games
                name = self.art.steam_name(g["appid"]) if g.get("name_guess") else None
                if name:
                    g["name"] = name
                    del g["name_guess"]
            with self.lib.lock:
                added, removed = self.lib.merge_scan(found)
                self.lib.save()
            self.scan_result = {"status": "ok", "found": len(found), "added": added, "removed": removed}
            self.start_vr_fill()
        except Exception:
            log(traceback.format_exc())
            self.scan_result = {"status": "error", "error": traceback.format_exc(limit=3)}
        finally:
            self.scanning = False

    # ---------------------------------------------------------------- images
    def icon_path(self, g):
        if g.get("icon_override") and os.path.isfile(g["icon_override"]):
            return g["icon_override"]
        exe = g.get("exe_override") or g.get("exe")
        if exe and exe.lower().endswith(".exe"):
            p = icons.icon_for(exe, ICON_DIR, 128)
            if p:
                return p
        if g.get("logo") and os.path.isfile(g["logo"]):
            return g["logo"]
        return None

    # ---------------------------------------------------------------- actions
    def update(self, gid, data):
        with self.lib.lock:
            g = self.lib.games.get(gid)
            if not g:
                raise KeyError("Game not found")
            if "favorite" in data:
                g["favorite"] = bool(data["favorite"])
            if "direct_launch" in data:
                g["direct_launch"] = bool(data["direct_launch"]) or None
            if "hidden" in data:
                g["hidden"] = bool(data["hidden"])
            if "group" in data:
                grp = re.sub(r"\s+", " ", str(data["group"] or "")).strip()[:32]
                g["source_override"] = None if not grp or grp == g.get("source") else grp
            if "vr_support" in data:
                v = data["vr_support"]
                g["vr_support_override"] = v if v in ("only", "supported", "none") else None
            if "vr" in data:
                want = bool(data["vr"])
                g["vr_override"] = None if want == self.auto_vr(g) else want
            if "name" in data:
                n = (data["name"] or "").strip()
                g["custom_name"] = None if not n or n == g.get("name") else n
            if "exe" in data:
                exe = (data["exe"] or "").strip().strip('"')
                if exe and not os.path.exists(exe):
                    raise ValueError(f"File not found: {exe}")
                default = "" if (g.get("launch_uri") or g.get("launcher_cmd")) else (g.get("exe") or "")
                g["exe_override"] = exe if exe and os.path.normcase(exe) != os.path.normcase(default) else None
                g.pop("icon_override", None)
            if "args" in data:
                a = data["args"] or ""
                g["args_override"] = None if a == (g.get("args") or "") else a
            for kind in ("cover", "hero", "logo"):  # custom artwork: an image file or a web link
                if kind in data:
                    v = (data[kind] or "").strip().strip('"')
                    if v and not re.match(r"https?://", v, re.I) and not os.path.isfile(v):
                        raise ValueError(f"Image not found: {v}")
                    g[kind + "_override"] = v or None
            self.lib.save()
            return self.game_json(g)


def pick_path(kind, initial=""):
    """Native file/folder dialog: Qt's own in the Qt window, else tkinter in a helper process."""
    if PICK_HOOK:
        p = PICK_HOOK(kind, initial if initial and os.path.isdir(initial) else "")
        return os.path.normpath(p) if p else ""
    if kind == "folder":
        call = "f.askdirectory(parent=r, title='Choose a folder that contains games'%s)"
    elif kind == "image":
        call = ("f.askopenfilename(parent=r, title='Choose an image', filetypes=[('Images',"
                "'*.jpg *.jpeg *.png *.webp *.gif'),('All files','*.*')]%s)")
    else:
        call = ("f.askopenfilename(parent=r, title=\"Choose the game's .exe\", filetypes=[('Programs & shortcuts',"
                "'*.exe *.lnk *.bat *.cmd *.url'),('All files','*.*')]%s)")
    init = f", initialdir={initial!r}" if initial and os.path.isdir(initial) else ""
    code = ("import sys,tkinter as t,tkinter.filedialog as f;r=t.Tk();r.withdraw();r.attributes('-topmost',1);"
            f"p={call % init};sys.stdout.write(p or '')")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, env=env, creationflags=0x08000000)
    p = r.stdout.decode("utf-8", "replace").strip()
    return os.path.normpath(p) if p else ""


def open_in_explorer(g):
    exe = g.get("exe_override") or g.get("exe")
    if exe and os.path.isfile(exe):
        subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(exe)])
    elif g.get("install_dir") and os.path.isdir(g["install_dir"]):
        os.startfile(g["install_dir"])
    else:
        raise FileNotFoundError("The install folder doesn't exist anymore.")


# ---------------------------------------------------------------- "Report a problem"
def _private(text):
    """Hide the Windows user name / profile folder before anything is shown or sent."""
    home = os.path.expanduser("~")
    user = os.environ.get("USERNAME") or os.path.basename(home)
    text = re.sub(re.escape(home), "%USERPROFILE%", text, flags=re.I)
    if user and len(user) > 2:
        text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(user) + r"(?![A-Za-z0-9])", "<user>", text, flags=re.I)
    return text


def system_info():
    import platform
    try:
        from PySide6 import __version__ as qt_ver
    except ImportError:
        qt_ver = "none (browser window)"
    games = [g for g in B.lib.games.values() if not g.get("hidden")]
    by_src = {}
    for g in games:
        by_src[g.get("source", "?")] = by_src.get(g.get("source", "?"), 0) + 1
    st = B.lib.settings
    gfx = os.environ.get("QSG_RHI_BACKEND") or "d3d11"
    lines = [
        f"GameHub: {VERSION} ({'installer' if FROZEN else 'from source'})",
        f"Windows: {platform.release()} build {platform.version()} ({platform.machine()})",
        f"Qt: {qt_ver}",
        f"Graphics: {gfx}{' (OpenGL failed, fell back)' if st.get('opengl_failed') else ''}",
        f"Games: {len(games)} (" + ", ".join(f"{k} {v}" for k, v in sorted(by_src.items())) + ")",
        f"Deep scan: {'on' if st.get('deep_scan') else 'off'}, extra folders: {len(st.get('extra_folders', []))}",
    ]
    return _private("\n".join(lines))


def recent_log(n=40):
    try:
        with open(LOG_FILE, encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-n:]
    except OSError:
        return ""
    return _private("".join(tail).rstrip())


def bug_report(data):
    """{action: info|open|save, kind, title, details, steps, include_info, include_log}"""
    action = data.get("action", "info")
    if action == "info":
        return {"info": system_info(), "log": recent_log(), "kinds": REPORT_KINDS, "url": ISSUES_URL}
    kind = REPORT_KINDS.get(data.get("kind"), "Bug")
    title = re.sub(r"\s+", " ", str(data.get("title") or "")).strip()[:120]
    details = str(data.get("details") or "").strip()[:4000]
    if not title or not details:
        raise ValueError("Please write a short title and describe what happened.")
    body = [f"**Type:** {kind}", "", "### What happened", details]
    steps = str(data.get("steps") or "").strip()[:2000]
    if steps:
        body += ["", "### Steps to make it happen", steps]
    if data.get("include_info", True):
        body += ["", "### PC info", "```", system_info(), "```"]
    log_text = recent_log() if data.get("include_log", True) else ""
    full_title = f"[{kind}] {title}"

    if action == "save":
        text = full_title + "\n\n" + "\n".join(body).replace("**", "")
        if log_text:
            text += "\n\n### Log\n" + log_text
        desk = os.path.join(os.path.expanduser("~"), "Desktop")
        path = os.path.join(desk if os.path.isdir(desk) else APP_DIR,
                            "GameHub problem report " + time.strftime("%Y-%m-%d %H-%M") + ".txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        subprocess.Popen(["explorer.exe", "/select,", path])
        return {"path": _private(path)}

    # open: a pre-filled "new issue" page on GitHub. Browsers / GitHub cut very long links,
    # so the log is trimmed from the top until the address fits.
    def url_for(log_lines):
        b = list(body)
        if log_lines:
            b += ["", "<details><summary>Log (last lines)</summary>", "", "```", "\n".join(log_lines), "```", "</details>"]
        return ISSUES_URL + "?" + urllib.parse.urlencode({"title": full_title, "body": "\n".join(b)})
    lines = log_text.splitlines()
    url = url_for(lines)
    while lines and len(url) > 7000:
        lines = lines[max(1, len(lines) // 4):]
        url = url_for(lines)
    if len(url) > 7000:
        url = url_for([])
    webbrowser.open(url)
    log(f"Problem report opened on GitHub ({kind})")
    return {"ok": True, "url": ISSUES_URL}


B = None  # Backend instance
ICON_HOOK = None  # set by the Qt window: called with the new icon file when the app icon changes
WINDOW_HOOK = None  # set by the Qt window: called with "min" / "max" / "close" from the title bar
PICK_HOOK = None  # set by the Qt window: (kind, initial dir) -> chosen path, using Qt's file dialogs


class Router:
    """Answers one request from the UI. Transport-free: used by the Qt window (gl:// scheme) and by
    the fallback HTTP server. handle() returns (status, content type, body bytes, cache header)."""

    def __init__(self, method, path, headers, body=b""):
        self.method, self.path, self.body = method, path, body or b""
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.result = None

    def handle(self):
        (self.do_POST if self.method == "POST" else self.do_GET)()
        return self.result or (404, "text/plain", b"not found", None)

    def _hdr(self, name):
        return self.headers.get(name.lower()) or ""

    def _send(self, code, body, ctype, cache=None):
        self.result = (code, ctype, body, cache)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, path, cache="private, max-age=86400"):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self._send(404, b"", "text/plain")
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        self._send(200, data, ctype, cache)

    def _authed(self, q):
        tok = self._hdr("X-Token") or (q.get("t") or [""])[0]
        return secrets.compare_digest(tok, B.token)

    def _game(self, gid):
        g = B.lib.games.get(gid)
        if not g:
            raise KeyError("Game not found")
        return g

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        p = u.path
        try:
            if p in ("/", "/index.html"):
                return self._file(UI_FILE, cache="no-store")
            if p == "/favicon.png":
                return self._file(FAVICON, cache="no-cache")
            if p == "/logo.png":  # the full GameHub logo (welcome screen, About)
                return self._file(os.path.join(os.path.dirname(UI_FILE), "logo.png"))
            if not self._authed(q):
                return self._send(403, b"forbidden", "text/plain")
            if p.startswith("/app-icon/"):
                choice = appicon.ICONS.get(p.rsplit("/", 1)[1])
                if choice:
                    return self._file(os.path.join(HERE, choice[1]))
                return self._send(404, b"not found", "text/plain")
            if p == "/api/ping":
                B.last_ping = time.time()
                return self._json({"ok": True})
            if p == "/api/state":
                B.last_ping = time.time()
                return self._json(B.state())
            if p == "/api/scan/status":
                return self._json(B.scan_status())
            parts = p.split("/", 3)
            if p.startswith("/icon/"):
                path = B.icon_path(self._game(urllib.parse.unquote(p[6:])))
                return self._file(path) if path else self._send(404, b"", "text/plain")
            if p.startswith("/art/") and len(parts) == 4 and parts[2] in ("cover", "hero", "logo"):
                g = self._game(urllib.parse.unquote(parts[3]))
                path = B.art.get(g, parts[2], online=B.lib.settings.get("covers_online", True))
                return self._file(path) if path else self._send(404, b"", "text/plain")
            self._send(404, b"not found", "text/plain")
        except KeyError as e:
            self._json({"error": str(e)}, 404)
        except Exception as e:
            log(traceback.format_exc())
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if not self._authed(q) or self._hdr("Content-Type").split(";")[0] != "application/json":
            return self._send(403, b"forbidden", "text/plain")
        try:
            data = json.loads(self.body) if self.body.strip() else {}
            if not isinstance(data, dict):
                raise ValueError("Bad request")
            for k in ("id", "action"):
                if k in data and not isinstance(data[k], str):
                    raise ValueError(f"Bad request: {k}")
            for k in ("name", "path", "kind", "query"):  # text fields; null means "not given"
                if data.get(k) is not None and not isinstance(data[k], str):
                    raise ValueError(f"Bad request: {k}")
            if "ids" in data and data["ids"] is not None and not (
                    isinstance(data["ids"], list) and all(isinstance(i, str) for i in data["ids"])):
                raise ValueError("Bad request: ids")
            p = u.path
            lib = B.lib
            if p == "/api/scan":
                B.start_scan()
                return self._json(B.scan_status())
            if p == "/api/scan/cancel":
                B.cancel_evt.set()
                B.scan_msg = "Cancelling…"
                return self._json({"ok": True})
            if p == "/api/launch":
                g = self._game(data["id"])
                lib.launch(g)
                return self._json(B.game_json(g))
            if p == "/api/update":
                return self._json(B.update(data["id"], data))
            if p == "/api/window":  # Qt window: title bar buttons, and the answer to "exit or tray?"
                action = data.get("action")
                if action in ("tray", "quit") and data.get("remember"):
                    with lib.lock:
                        lib.settings["close_action"] = action
                        lib.save()
                if WINDOW_HOOK and action in ("min", "max", "close", "tray", "quit"):
                    WINDOW_HOOK(action)
                return self._json({"ok": True})
            if p == "/api/seen":  # clear the "New" badge: {"ids": [...]} or {"all": true}
                with lib.lock:
                    ids = list(lib.games) if data.get("all") else data.get("ids") or []
                    changed = [gid for gid in ids if lib.games.get(gid, {}).pop("new", None)]
                    if changed:
                        lib.save()
                return self._json({"cleared": changed})
            if p == "/api/remove":
                with lib.lock:
                    lib.remove(data["id"])
                    lib.save()
                return self._json({"ok": True})
            if p == "/api/open-folder":
                open_in_explorer(self._game(data["id"]))
                return self._json({"ok": True})
            if p == "/api/cracked-folder":
                # The "Cracked Games" folder: games put inside it are found and filed under Cracked
                action = data.get("action", "info")
                extra = list(lib.settings.get("extra_folders", []))
                if action == "info":
                    return self._json({"folders": scanner.cracked_folders(extra),
                                       "suggest": scanner.suggest_cracked_folder()})
                if action == "choose":  # pick where to make it
                    parent = pick_path("folder")
                    if not parent:
                        return self._json({"path": ""})
                    target = parent if scanner.CRACKED_DIR.search(os.path.basename(parent)) \
                        else os.path.join(parent, scanner.CRACKED_FOLDER_NAME)
                else:
                    target = data.get("path") or scanner.suggest_cracked_folder()
                target = os.path.normpath(target)
                if action in ("create", "choose"):
                    if not scanner.CRACKED_DIR.search(os.path.basename(target)):
                        raise ValueError("The folder name must contain the word \"Cracked\".")
                    os.makedirs(target, exist_ok=True)
                    if all(scanner.norm(f) != scanner.norm(target) for f in extra):
                        with lib.lock:
                            lib.settings["extra_folders"] = extra + [target]
                            lib.save()
                elif not os.path.isdir(target):
                    raise ValueError("That folder doesn't exist any more.")
                os.startfile(target)
                return self._json({"path": target, "folders": scanner.cracked_folders(lib.settings.get("extra_folders", [])),
                                   "extra_folders": lib.settings.get("extra_folders", [])})
            if p == "/api/pick":
                path = pick_path(data.get("kind", "file"), data.get("initial", ""))
                suggestion = ""
                if path and data.get("kind") != "folder":
                    if path.lower().endswith(".exe"):
                        suggestion = scanner.product_name(path) or \
                            scanner.clean_name(os.path.basename(os.path.dirname(path)))
                    else:
                        suggestion = os.path.splitext(os.path.basename(path))[0]
                return self._json({"path": path, "name": suggestion})
            if p == "/api/add":
                path, name = data.get("path", ""), (data.get("name") or "").strip()
                if not path or not os.path.exists(path):
                    raise ValueError("File not found")
                with lib.lock:
                    g = lib.add_manual(name or os.path.splitext(os.path.basename(path))[0], path)
                    lib.save()
                return self._json(B.game_json(g))
            if p == "/api/settings":
                if "sgdb_key" in data:  # check the key works before keeping it
                    key = re.sub(r"\s+", "", str(data["sgdb_key"] or ""))
                    if key:
                        sgdb.check_key(key)
                    with lib.lock:
                        lib.settings["sgdb_key"] = key or None
                        lib.save()
                with lib.lock:
                    if "autostart" in data:
                        set_autostart(bool(data["autostart"]))
                    for k in ("extra_folders", "deep_scan", "covers_online", "sort", "start_minimized", "opengl"):
                        if k in data:
                            lib.settings[k] = data[k]
                    if "update_check" in data:
                        lib.settings["update_check"] = data["update_check"] is True
                        if lib.settings["update_check"]:
                            B.update_wake.set()  # check now instead of in up to 6 hours
                        else:
                            B.update_info = None  # hide the sidebar's "Update to X" button
                    if data.get("opengl"):  # trying again after an automatic fallback
                        lib.settings.pop("opengl_failed", None)
                    if data.get("close_action") in ("ask", "tray", "quit"):
                        lib.settings["close_action"] = data["close_action"]
                    style = data.get("app_icon")
                    if style in appicon.ICONS:
                        lib.settings["app_icon"] = style
                    lib.save()
                if style in appicon.ICONS:
                    apply_app_icon(style)
                return self._json({"ok": True})
            if p == "/api/sgdb/games":
                # SteamGridDB entries for a game: exact Steam match first, then a name search
                key = lib.settings.get("sgdb_key")
                query = (data.get("query") or "").strip()
                found = []
                if not query and data.get("id"):
                    g = self._game(data["id"])
                    appid = g.get("appid") or (g["id"][6:] if g["id"].startswith("steam:") else None)
                    if appid and g.get("source") == "Steam":
                        hit = sgdb.by_steam(key, appid)
                        if hit:
                            found.append(hit)
                    query = display_name(g)
                for r in sgdb.search(key, query):
                    if all(r["id"] != f["id"] for f in found):
                        found.append(r)
                return self._json({"games": found, "query": query})
            if p == "/api/sgdb/images":
                kind = data.get("kind")
                if kind not in sgdb.KINDS:
                    raise ValueError("Unknown artwork type")
                return self._json({"images": sgdb.images(lib.settings.get("sgdb_key"), data.get("game_id"), kind)})
            if p == "/api/report":  # "Report a problem" page
                return self._json(bug_report(data))
            if p == "/api/whats-new":  # {"action": "get"} -> notes; {"action": "seen"} -> don't show again
                if data.get("action") == "seen":
                    with lib.lock:
                        lib.settings["seen_version"] = VERSION
                        lib.save()
                    return self._json({"ok": True})
                return self._json(B.whats_new())
            if p == "/api/app-update":  # check / download / install a new GameHub version
                return self._json(B.app_update(data))
            if p == "/api/restore":
                with lib.lock:
                    ids = data.get("ids")
                    if ids is None:  # no selection given: restore everything
                        ids = [r["id"] for r in lib.removed_list()]
                    back = lib.restore([str(i) for i in ids])
                    lib.save()
                    return self._json({"games": [B.game_json(g) for g in back],
                                       "pending": len(ids) - len(back), "removed": lib.removed_list()})
            self._send(404, b"not found", "text/plain")
        except KeyError as e:
            self._json({"error": f"Not found: {e}"}, 404)
        except (ValueError, FileNotFoundError, OSError) as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:
            log(traceback.format_exc())
            self._json({"error": str(e)}, 500)


class Handler(BaseHTTPRequestHandler):
    """Fallback transport (no Qt): serves the Router over 127.0.0.1 for a Chrome --app window."""
    protocol_version = "HTTP/1.1"
    server_version = "GameLauncher"

    def log_message(self, *a):
        pass

    MAX_BODY = 1024 * 1024  # the UI never sends more than a few KB

    def _serve(self, method):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > self.MAX_BODY:
            code, ctype, data, cache = 413, "text/plain", b"request too large", None
            self.close_connection = True
        else:
            body = self.rfile.read(n) if n else b""
            code, ctype, data, cache = Router(method, self.path, dict(self.headers.items()), body).handle()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache or "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")


# -------------------------------------------------------------------- window
def find_browser():
    pf = [os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
          os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")]
    cands = []
    for exe in ("msedge.exe", "chrome.exe", "brave.exe"):
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    cands.append(winreg.QueryValue(k, None))
            except OSError:
                pass
        rel = {"msedge.exe": r"Microsoft\Edge\Application", "chrome.exe": r"Google\Chrome\Application",
               "brave.exe": r"BraveSoftware\Brave-Browser\Application"}[exe]
        cands += [os.path.join(base, rel, exe) for base in pf if base]
    for c in cands:
        if c and os.path.isfile(c.strip('"')):
            return c.strip('"')
    return None


def open_window(url):
    browser = find_browser()
    if not browser:
        webbrowser.open(url)
        return None
    profile = os.path.join(os.environ.get("LOCALAPPDATA", APP_DIR), "GameLauncher", "window")
    args = [browser, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1440,900",
            "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions",
            "--disable-background-networking", "--disable-features=Translate,TranslateUI,msEdgeSidebarV2",
            "--disable-component-update", "--force-dark-mode"]
    return subprocess.Popen(args, creationflags=0x08000000)


def existing_instance():
    try:
        with open(SERVER_FILE, "r", encoding="utf-8") as f:
            info = json.load(f)
        url = f"http://127.0.0.1:{info['port']}/api/ping?t={info['token']}"
        with urllib.request.urlopen(url, timeout=0.6) as r:
            if r.status == 200:
                return f"http://127.0.0.1:{info['port']}/?t={info['token']}"
    except Exception:
        pass
    return None


def installed_dir():
    """The folder of an installed copy (setup wizard or install.py), or None when running from the project.

    The project folder has uninstall.py too, but also pyproject.toml, which install.py doesn't copy.
    """
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    if os.path.isfile(os.path.join(HERE, "uninstall.py")) and not os.path.isfile(os.path.join(HERE, "pyproject.toml")):
        return HERE
    return None


def is_inside(path, folder):
    """True if path is in folder (or one of its subfolders); case-insensitive like Windows."""
    path, folder = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
    return path.startswith(folder.rstrip("\\/") + os.sep)


def apply_app_icon(style, window=True):
    """Re-render the in-app favicon and point the Start Menu / Desktop shortcuts at the new icon.

    Explorer caches shortcut icons by file path, so each style gets its own .ico file and the
    shortcuts are re-targeted to it (rewriting the same file is often ignored by the Start Menu).
    """
    if window:  # window=False: background re-apply at start, while the window may be loading FAVICON
        tmp = FAVICON + ".tmp"  # write then swap, so the favicon is never read half-written
        appicon.write_png(tmp, 128, style)
        os.replace(tmp, FAVICON)
        if ICON_HOOK:
            ICON_HOOK(FAVICON)  # Qt window + taskbar icon
    app_dir = installed_dir()
    if not app_dir:
        return  # running from the project: no shortcuts to update
    ico = os.path.join(app_dir, f"launcher-{style}.ico")
    appicon.write_ico(ico, style)
    links = [os.path.join(folder, name + ".lnk")
             for folder in (os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
                            os.path.join(os.path.expanduser("~"), "Desktop"))
             for name in (APP_NAME, "Game Launcher")]  # "Game Launcher" = the name before 1.0
    ps = "$s = New-Object -ComObject WScript.Shell; " + "; ".join(
        f"if (Test-Path -LiteralPath '{p}') {{ $l = $s.CreateShortcut('{p}'); $l.IconLocation = '{ico},0'; $l.Save() }}"
        for p in links)
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, timeout=30, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        pass
    # "Installed apps" entry: install.py writes "GameLauncher", the setup wizard "GameLauncher_is1"
    for name in ("GameLauncher", "GameLauncher_is1"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{name}", 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, ico)
        except OSError:
            pass
    try:  # tell Explorer that icons changed, so the Start Menu redraws them
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
        subprocess.Popen(["ie4uinit.exe", "-show"], creationflags=0x08000000)
    except (OSError, AttributeError):
        pass


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command():
    """What Windows runs at sign-in: the installed exe, or pythonw + this script."""
    if FROZEN:
        return f'"{os.path.abspath(sys.executable)}" --startup'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pyw):
        pyw = sys.executable
    return f'"{pyw}" "{os.path.abspath(__file__)}" --startup'


def autostart_value():
    """The command in the Run key, or "" when "Open when Windows starts" is off."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return str(winreg.QueryValueEx(k, APP_NAME)[0] or "")
    except OSError:
        return ""


def get_autostart():
    return bool(autostart_value())


def autostart_target(cmd):
    """The file a Run command starts: the exe, or the script for '"pythonw.exe" "launcher.py" --startup'."""
    parts = re.findall(r'"([^"]*)"|(\S+)', cmd or "")
    parts = [q or w for q, w in parts]
    if len(parts) > 1 and re.match(r"pythonw?(\.exe)?$", os.path.basename(parts[0]), re.I):
        return parts[1]
    return parts[0] if parts else ""


def set_autostart(on):
    """Open GameHub when Windows starts (per user, the usual Run key; shows in Task Manager > Startup apps)."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except FileNotFoundError:
                pass


def repoint_autostart():
    """"Open when Windows starts" is on: keep it pointing at this copy (it may have moved).

    Only an installed copy does this, and only for an entry that is broken or already points into
    its own folder, so it never takes over another copy's autostart (or the project's, when testing).
    """
    app_dir, target = installed_dir(), autostart_target(autostart_value())
    if app_dir and target and (not os.path.exists(target) or is_inside(target, app_dir)):
        set_autostart(True)


def _make_backend():
    global B
    B = Backend()
    B.start_update_loop()
    try:
        repoint_autostart()
    except OSError:
        pass
    # Keep the window / in-app icon in step with the chosen icon (or the default, which changed
    # to the GameHub logo in 1.0 for people who never picked one).
    st = B.lib.settings
    style = st.get("app_icon") if st.get("app_icon") in appicon.ICONS else appicon.DEFAULT
    if not os.path.isfile(FAVICON) or st.get("favicon_style") != style:
        try:
            appicon.write_png(FAVICON, 128, style)
            with B.lib.lock:
                st["favicon_style"] = style
                B.lib.save()
        except Exception:
            log(traceback.format_exc(limit=2))
    # The setup rewrites the Start Menu / Desktop shortcuts on every install (also an automatic update):
    # point them at the chosen icon again, once per version.
    if FROZEN and style != appicon.DEFAULT and st.get("icon_version") != VERSION:
        def reapply():
            try:
                apply_app_icon(style, window=False)
                with B.lib.lock:
                    st["icon_version"] = VERSION
                    B.lib.save()
            except Exception:
                log(traceback.format_exc(limit=2))
        threading.Thread(target=reapply, daemon=True).start()
    return B


def _set_hooks(icon=None, window=None, pick=None):
    global ICON_HOOK, WINDOW_HOOK, PICK_HOOK
    ICON_HOOK, WINDOW_HOOK, PICK_HOOK = icon, window, pick


def main():
    os.makedirs(APP_DIR, exist_ok=True)
    url = existing_instance()
    if url:  # an older browser-mode copy is running: just bring up another window
        open_window(url)
        return
    # Native Qt window (default). Falls back to a Chrome/Edge app window if PySide6 isn't installed.
    if "--browser" not in sys.argv and "--no-window" not in sys.argv:
        try:
            import qtwin
        except ImportError:
            log("PySide6 not available, using a browser window:\n" + traceback.format_exc(limit=1))
        else:
            qtwin.run(_make_backend, lambda m, p, h, b: Router(m, p, h, b).handle(), FAVICON, log, _set_hooks)
            return
    _make_backend()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    with open(SERVER_FILE, "w", encoding="utf-8") as f:
        json.dump({"port": port, "token": B.token, "pid": os.getpid()}, f)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/?t={B.token}"
    if "--no-window" in sys.argv:
        print(url, flush=True)
        proc = None
    else:
        proc = open_window(url)
    started = time.time()

    # Lifetime: stay up while the app window is open, or (no window process to watch) while
    # the page keeps pinging; always stay up while a tracked game is running.
    while True:
        time.sleep(1)
        if B.lib.running > 0:
            continue
        if proc is not None:
            if proc.poll() is None:
                continue
            if time.time() - started > 8:
                break  # window was closed
            proc = None  # browser handed off to an existing process: fall back to pings
        if time.time() - B.last_ping > 120 and time.time() - started > 60:
            break
    srv.shutdown()
    try:
        os.remove(SERVER_FILE)
    except OSError:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        raise
