"""In-app updates and the "What's new" notes.

* check():    asks GitHub for the latest GameHub release (no personal data is sent, only a generic
              User-Agent) and says whether it is newer than this copy.
* Download:   fetches the setup file into %TEMP%\\GameHub-update, checks its size and SHA-256
              (GitHub publishes a digest for every release file) and only then marks it ready.
* install():  runs the setup silently. The setup closes GameHub, deletes the old program files,
              installs the new version and opens GameHub again (see packaging\\GameHub.iss).
* cleanup():  removes the downloaded setup once it isn't needed any more, so nothing is left behind.
* changelog_sections(): the release notes bundled with the app (CHANGELOG.md) for "What's new".
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request

REPO = "ChrisRafa/gamehub"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"  # the only place setups are taken from
UA = {"User-Agent": "GameHub-updater", "Accept": "application/vnd.github+json"}
DOWNLOAD_DIR = os.path.join(tempfile.gettempdir(), "GameHub-update")
SETUP_RE = re.compile(r"^GameHub-Setup-v(\d+\.\d+\.\d+)\.exe$", re.I)
MAX_SETUP = 600 * 1024 * 1024


def parse_version(s):
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)\s*$", str(s or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(candidate, current):
    a, b = parse_version(candidate), parse_version(current)
    return bool(a and b and a > b)


def app_notes(body):
    """Release notes as shown inside the app: the changes only, without the install steps / links
    that the GitHub release page adds below them."""
    out = []
    for line in (body or "").replace("\r\n", "\n").lstrip("﻿").split("\n"):
        if re.match(r"^\s*(\*\*Full changes|#+\s*Install\b|>\s*⚠)", line):
            break
        out.append(line)
    text = "\n".join(out).strip()
    return re.sub(r"^#+\s*What'?s new\b[^\n]*\n*", "", text, flags=re.I)  # the window has its own title


SHA256_RE = re.compile(r"^sha256:([0-9a-f]{64})$", re.I)


def _pick_asset(rel):
    assets = rel.get("assets")
    for a in assets if isinstance(assets, list) else []:
        if not isinstance(a, dict):
            continue
        m = SETUP_RE.match(str(a.get("name") or ""))
        url = str(a.get("browser_download_url") or "")
        if m and url.startswith(DOWNLOAD_PREFIX):
            size = a.get("size")
            digest = SHA256_RE.match(str(a.get("digest") or ""))
            return {"name": a["name"], "version": m.group(1), "url": url,
                    # bool is an int in Python: True must not pass as a size of 1 byte
                    "size": size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else 0,
                    "sha256": digest.group(1).lower() if digest else ""}
    return None


def check(current, timeout=10):
    """{"available", "verified", "version", "notes", "page", "size"} for the latest release.
    Raises on network errors. "verified": GitHub published the size and SHA-256 of the setup, so it can be
    downloaded and installed automatically (otherwise the app only offers the download page)."""
    with urllib.request.urlopen(urllib.request.Request(LATEST_API, headers=UA), timeout=timeout) as r:
        rel = json.load(r)
    if not isinstance(rel, dict):
        raise ValueError("Unexpected answer from GitHub")
    asset = _pick_asset(rel)
    version = (asset or {}).get("version") or str(rel.get("tag_name") or "").lstrip("v")
    page = str(rel.get("html_url") or "")
    return {
        "available": bool(asset) and is_newer(version, current) and not rel.get("draft") and not rel.get("prerelease"),
        "verified": bool(asset and asset["size"] and asset["sha256"]),
        "version": version, "current": current,
        "title": str(rel.get("name") or f"GameHub {version}"),
        "notes": app_notes(rel.get("body") if isinstance(rel.get("body"), str) else ""),
        "page": page if page.startswith(f"https://github.com/{REPO}/") else RELEASES_PAGE,
        "size": (asset or {}).get("size", 0),
        "asset": asset,
    }


class Download:
    """Downloads one setup file in the background; status() is polled by the UI."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"status": "idle", "done": 0, "total": 0, "error": "", "path": ""}
        self.cancel = threading.Event()

    def status(self):
        with self.lock:
            return dict(self.state)

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def start(self, asset):
        """Start downloading `asset`; returns the state. A setup that is already downloaded (e.g. the install
        was refused with "Close your game first") is kept instead of being fetched again."""
        with self.lock:
            st = self.state
            if st["status"] == "downloading" and self.cancel.is_set():  # the old download is still stopping
                raise ValueError("Still cancelling the last download, try again in a moment.")  # a 400 with this message in the UI
            if st["status"] in ("downloading", "installing"):
                return dict(st)
            if st["status"] == "ready":
                if st.get("url") == asset.get("url") and os.path.isfile(st["path"]):
                    return dict(st)
                _remove(st["path"])  # an older release's setup
            self.cancel = threading.Event()  # a fresh flag per download: an old cancel can't stop a new one
            self.state = {"status": "downloading", "done": 0, "total": asset.get("size") or 0, "error": "", "path": "",
                          "url": asset.get("url") or ""}
            cancel = self.cancel
            state = dict(self.state)
        threading.Thread(target=self._run, args=(asset, cancel), daemon=True).start()
        return state

    def _run(self, asset, cancel):
        try:
            path = fetch(asset, lambda done: self._set(done=done), cancel.is_set)
        except Exception as e:  # shown to the user as is
            self._set(status="cancelled" if cancel.is_set() else "error", error=str(e))
            return
        with self.lock:
            if cancel.is_set():  # cancelled right as it finished
                self.state.update(status="cancelled", error="Download cancelled.")
                _remove(path)
            else:
                self.state.update(status="ready", path=path)

    def stop(self):
        """Cancel the download; a finished but not yet installed setup is deleted too."""
        with self.lock:
            self.cancel.set()
            if self.state["status"] == "ready":
                _remove(self.state["path"])
                self.state.update(status="cancelled", error="Download cancelled.", path="")
            return dict(self.state)

    def take_for_install(self):
        """The verified setup's path, marking it as being installed so it can only be started once."""
        with self.lock:
            if self.state["status"] == "installing":
                raise ValueError("The update is already being installed.")
            if self.state["status"] != "ready":
                raise ValueError("The update hasn't finished downloading.")
            self.state["status"] = "installing"
            return self.state["path"]

    def busy(self):
        with self.lock:
            return self.state["status"] in ("downloading", "ready", "installing")

    def cleanup_if_idle(self):
        """cleanup(), but only while nothing is being downloaded, waiting or installed. Holds the lock, so
        a download can't start between the check and the delete."""
        with self.lock:
            if self.state["status"] not in ("downloading", "ready", "installing"):
                cleanup()


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def fetch(asset, progress=lambda done: None, cancelled=lambda: False, timeout=30):
    """Download a release setup into DOWNLOAD_DIR and verify it. Returns the file path."""
    if not (asset and SETUP_RE.match(asset.get("name") or "") and str(asset.get("url")).startswith(DOWNLOAD_PREFIX)):
        raise ValueError("That isn't a GameHub setup file.")
    if not (asset.get("size") and asset.get("sha256")):  # nothing to check the download against: don't run it
        raise ValueError("This update can't be checked automatically. Download it from the GitHub page instead.")
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    final = os.path.join(DOWNLOAD_DIR, asset["name"])
    part = final + ".part"
    sha, done = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(urllib.request.Request(asset["url"], headers={"User-Agent": UA["User-Agent"]}),
                                    timeout=timeout) as r, open(part, "wb") as f:
            while True:
                if cancelled():
                    raise RuntimeError("Download cancelled.")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_SETUP:
                    raise ValueError("The download is bigger than expected.")
                sha.update(chunk)
                f.write(chunk)
                progress(done)
        if done != asset["size"]:
            raise ValueError("The download was incomplete. Check your internet connection and try again.")
        if sha.hexdigest() != asset["sha256"]:
            raise ValueError("The download is damaged (checksum mismatch). Try again.")
        os.replace(part, final)
        return final
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise


def install(path):
    """Start the downloaded setup silently. It closes GameHub, replaces it and opens it again."""
    same_dir = os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(DOWNLOAD_DIR))
    if not (os.path.isfile(path) and same_dir and SETUP_RE.match(os.path.basename(path))):
        raise ValueError("The update file is missing. Download it again.")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: outlives GameHub
    subprocess.Popen([path, "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL", "/UPDATE=1"],
                     creationflags=flags, close_fds=True, cwd=DOWNLOAD_DIR, env=_clean_env())


def _clean_env():
    """os.environ without PyInstaller's own variables: the setup restarts GameHub, and that new GameHub
    must unpack and set itself up from scratch instead of reusing this (soon deleted) copy's settings."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def cleanup():
    """Delete downloaded setups. While a setup is still running its file is locked: that's fine, the
    next start removes it. Returns True when nothing is left."""
    if not os.path.isdir(DOWNLOAD_DIR):
        return True
    shutil.rmtree(DOWNLOAD_DIR, ignore_errors=True)
    return not os.path.isdir(DOWNLOAD_DIR)


# ---------------------------------------------------------------- "What's new"
def changelog_sections(text):
    """[(version, date, markdown body)] from a Keep-a-Changelog file, newest first."""
    out, cur = [], None
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^## \[(\d+\.\d+\.\d+)\](?:\s*-\s*(\S+))?", line)
        if m:
            cur = [m.group(1), m.group(2) or "", []]
            out.append(cur)
        elif line.startswith("## ") or re.match(r"^\[[^\]]+\]:\s", line):
            cur = None  # [Unreleased] or the link list at the bottom
        elif cur is not None:
            cur[2].append(line)
    return [(v, d, "\n".join(b).strip()) for v, d, b in out]


def notes_since(text, seen, current, limit=4):
    """Changelog sections newer than `seen` up to `current` (just `current` when seen is unknown)."""
    upto = [s for s in changelog_sections(text) if not is_newer(s[0], current)]
    secs = [s for s in upto if is_newer(s[0], seen)] if parse_version(seen) else []
    if not secs:  # opened again later, a downgrade, or the version before is unknown: this version's notes
        secs = [s for s in upto if s[0] == current]
    return [{"version": v, "date": d, "notes": b} for v, d, b in secs[:limit]]
