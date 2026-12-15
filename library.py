"""Game library storage + launching."""

import json
import os
import subprocess
import threading
import time
import uuid

APP_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "GameLauncher")
LIB_PATH = os.path.join(APP_DIR, "library.json")
ICON_DIR = os.path.join(APP_DIR, "icons")

# Fields the user owns: kept across rescans.
USER_KEYS = ("custom_name", "exe_override", "args_override", "favorite", "hidden", "last_played",
             "play_count", "playtime", "added", "icon_override", "vr_override", "source_override",
             "vr_support_override", "cover_override", "hero_override", "logo_override",
             "direct_launch", "new")

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def display_name(g):
    return g.get("custom_name") or g.get("name") or "Unknown"


def fmt_playtime(sec):
    sec = int(sec or 0)
    if sec < 60:
        return ""
    h, m = divmod(sec // 60, 60)
    return f"{h}h {m}m" if h else f"{m}m"


def fmt_ago(ts):
    if not ts:
        return "never"
    d = time.time() - ts
    if d < 120:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    if d < 86400 * 30:
        return f"{int(d // 86400)} days ago"
    return time.strftime("%d %b %Y", time.localtime(ts))


class Library:
    def __init__(self):
        self.games = {}
        self.ignored = []
        self.removed = {}  # id -> snapshot of a game the user removed (for "restore")
        self.settings = {"extra_folders": [], "deep_scan": False}
        self.lock = threading.RLock()
        self.running = 0  # games we're tracking playtime for
        self.load()

    # ---------------------------------------------------------------- storage
    def load(self):
        try:
            with open(LIB_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.games = data.get("games", {})
            self.ignored = data.get("ignored", [])
            self.removed = data.get("removed", {})
            self.settings.update(data.get("settings", {}))
        except (OSError, ValueError):
            pass

    def save(self):
        with self.lock:
            os.makedirs(APP_DIR, exist_ok=True)
            tmp = LIB_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"games": self.games, "ignored": self.ignored, "removed": self.removed,
                           "settings": self.settings},
                          f, indent=1, ensure_ascii=False)
            os.replace(tmp, LIB_PATH)

    # ---------------------------------------------------------------- scanning
    def merge_scan(self, found):
        """Merge a fresh scan. Returns (added, removed) counts."""
        with self.lock:
            ignored = set(self.ignored)
            found_ids = set()
            added = 0
            fresh = set()
            first_scan = not self.games  # the very first scan finds everything: nothing is "new" yet
            for g in found:
                gid = g["id"]
                if gid in ignored:
                    if gid not in self.removed:  # removed before snapshots existed: remember its name now
                        self.removed[gid] = {**g, "removed_at": 0}
                    continue
                found_ids.add(gid)
                old = self.games.get(gid)
                if old:
                    g = {**g, **{k: old[k] for k in USER_KEYS if k in old}}
                else:
                    g = {**g, "added": time.time()}
                    fresh.add(gid)
                    if not first_scan:
                        g["new"] = True  # shown with a "New" badge until it's opened or played
                    added += 1
                self.games[gid] = g
            removed = 0

            def _k(p):
                return os.path.normcase(os.path.normpath(p)) if p else ""

            def _related(a, b):
                return a and b and (a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep))
            found_dirs = [(gid, _k(self.games[gid].get("install_dir"))) for gid in found_ids]
            for gid, g in list(self.games.items()):
                if g.get("source") == "Manual" or gid in found_ids:
                    continue
                # Same folder now detected under another id (e.g. Local -> Battle.net): merge into it
                d = _k(g.get("install_dir"))
                twin = next((fid for fid, fd in found_dirs if _related(d, fd)), None)
                if twin:
                    new = self.games[twin]
                    new["playtime"] = new.get("playtime", 0) + g.get("playtime", 0)
                    new["play_count"] = new.get("play_count", 0) + g.get("play_count", 0)
                    new["last_played"] = max(new.get("last_played") or 0, g.get("last_played") or 0) or None
                    if twin in fresh:  # same game under a new id, not a new install
                        fresh.discard(twin)
                        new.pop("new", None)
                        added -= 1
                        new["added"] = g.get("added") or new.get("added")
                    for k in ("favorite", "hidden", "custom_name", "args_override"):
                        if g.get(k) and not new.get(k):
                            new[k] = g[k]
                    del self.games[gid]
                    removed += 1
                    continue
                # Only forget games whose folder is really gone (e.g. not an unplugged drive).
                d = g.get("install_dir") or ""
                drive_present = os.path.exists(os.path.splitdrive(d)[0] + "\\") if d else True
                if drive_present and not os.path.isdir(d):
                    del self.games[gid]
                    removed += 1
            return added, removed

    def add_manual(self, name, exe, args=""):
        gid = "manual:" + uuid.uuid4().hex[:12]
        self.games[gid] = {"id": gid, "name": name, "source": "Manual", "install_dir": os.path.dirname(exe),
                           "exe": exe, "args": args, "added": time.time()}
        return self.games[gid]

    def remove(self, gid):
        """Take a game off the list. A snapshot is kept so it can be restored later from Settings."""
        g = self.games.pop(gid, None)
        if not g:
            return
        self.removed[gid] = {**g, "removed_at": time.time()}
        if g.get("source") != "Manual" and gid not in self.ignored:
            self.ignored.append(gid)  # don't bring it back on the next scan

    def removed_list(self):
        """Removed games, newest first: [{id, name, source, removed_at}]."""
        out = []
        for gid in self.ignored + [k for k in self.removed if k not in self.ignored]:
            snap = self.removed.get(gid)
            out.append({"id": gid, "name": display_name(snap) if snap else gid.split(":", 1)[-1],
                        "source": (snap or {}).get("source_override") or (snap or {}).get("source")
                        or gid.split(":", 1)[0].capitalize(),
                        "removed_at": (snap or {}).get("removed_at") or 0})
        return sorted(out, key=lambda r: -r["removed_at"])

    def restore(self, ids):
        """Put removed games back right away. Returns the restored game dicts."""
        back = []
        for gid in ids:
            if gid in self.ignored:
                self.ignored.remove(gid)
            snap = self.removed.pop(gid, None)
            if snap and gid not in self.games:
                snap.pop("removed_at", None)
                snap.pop("new", None)
                self.games[gid] = snap
                back.append(snap)
        return back

    # ---------------------------------------------------------------- launching
    def launch(self, g, on_exit=None):
        exe = g.get("exe_override")
        args = g.get("args_override")
        if args is None:
            args = g.get("args", "") or ""
        uri = g.get("launch_uri")
        # "Launch directly" toggle: skip Steam / Epic / … and run the game's own .exe
        direct = bool(g.get("direct_launch")) and (g.get("exe") or "").lower().endswith(".exe") \
            and os.path.isfile(g.get("exe") or "")

        g["last_played"] = time.time()
        g["play_count"] = g.get("play_count", 0) + 1
        g.pop("new", None)
        self.save()

        if not exe and not direct and g.get("launcher_cmd"):  # e.g. Battle.net.exe --exec="launch Pro"
            subprocess.Popen(g["launcher_cmd"], creationflags=DETACHED_PROCESS)
            return
        if not exe and not direct and uri:
            if uri.lower().startswith("shell:"):
                subprocess.Popen(["explorer.exe", uri])
            else:
                os.startfile(uri)
            return
        exe = exe or g.get("exe")
        if not exe or not os.path.exists(exe):
            raise FileNotFoundError(f"Executable not found:\n{exe or '(none set)'}\n\n"
                                    "Right-click the game > Properties to pick the right .exe.")
        if os.path.splitext(exe)[1].lower() != ".exe":
            os.startfile(exe)
            return
        cwd = (g.get("workdir") if not g.get("exe_override") else "") or os.path.dirname(exe)
        if not os.path.isdir(cwd):
            cwd = os.path.dirname(exe)
        try:
            proc = subprocess.Popen(f'"{exe}" {args}'.strip(), cwd=cwd,
                                    creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        except OSError as e:
            if getattr(e, "winerror", None) == 740:  # needs admin: let Windows show the UAC prompt
                os.startfile(exe, "open", args, cwd)
                return
            raise
        with self.lock:
            self.running += 1
        threading.Thread(target=self._track, args=(g, proc, on_exit), daemon=True).start()

    def _track(self, g, proc, on_exit):
        start = time.time()
        proc.wait()
        spent = time.time() - start
        with self.lock:
            self.running -= 1
            g["playtime"] = g.get("playtime", 0) + spent
            self.save()
        if on_exit:
            on_exit(g)
