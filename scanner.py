"""
Game scanner: finds installed games on this PC.

Sources:
  * Steam            (libraryfolders.vdf + appmanifest_*.acf)
  * Epic Games       (ProgramData manifests + the new launcher's uninstall keys)
  * GOG              (registry)
  * Ubisoft Connect  (registry)
  * Xbox / MS Store  (Get-AppxPackage + MicrosoftGame.config)
  * Desktop / Start Menu shortcuts that point into a game folder
  * Windows "installed programs" entries whose folder looks like a game
  * Folder scan (finds portable / repacked / non-launcher games by looking
    for engine & game files: UnityPlayer.dll, steam_api64.dll, *.pak, ...)

Run `python scanner.py` to print what it finds without opening the UI.
"""

import ctypes
import glob
import json
import math
import os
import re
import shutil
import string
import subprocess
import urllib.parse
import urllib.request
import winreg
import xml.etree.ElementTree as ET

CREATE_NO_WINDOW = 0x08000000

# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def norm(p):
    return os.path.normcase(os.path.normpath(p)) if p else ""


def fixed_drives():
    drives = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << i):
            root = f"{letter}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                drives.append(root)
    return drives


def listdir(path):
    try:
        with os.scandir(path) as it:
            return list(it)
    except OSError:
        return []


def is_dir(entry):
    try:
        if hasattr(entry, "is_junction") and entry.is_junction():
            return False
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return False


def run_ps(script, timeout=90):
    """Run a PowerShell snippet and return parsed JSON (list) or []."""
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
        )
        out = r.stdout.decode("utf-8", "replace").strip().lstrip("\ufeff")
        if not out:
            return []
        data = json.loads(out)
        return data if isinstance(data, list) else [data]
    except Exception:
        return []


REG_VIEWS = (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY)


def reg_value(hive, path, name):
    for view in REG_VIEWS:
        try:
            with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            pass
    return None


def reg_subkeys(hive, path, view):
    """Yield (subkey_name, {value_name: value}) for each subkey."""
    try:
        root = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view)
    except OSError:
        return
    with root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            vals = {}
            try:
                with winreg.OpenKey(root, name) as sk:
                    j = 0
                    while True:
                        try:
                            vn, vv, _ = winreg.EnumValue(sk, j)
                        except OSError:
                            break
                        vals[vn.lower()] = vv
                        j += 1
            except OSError:
                continue
            yield name, vals


# --------------------------------------------------------------------------
# Name cleanup (repack / scene folder names -> readable titles)
# --------------------------------------------------------------------------

_SCENE = (r"fitgirl|dodi|codex|cpy|plaza|skidrow|empress|elamigos|flt|tenoke|razor1911|hoodlum|"
          r"reloaded|prophet|darksiders|gog|repack|steamrip|igg|online-?fix|goldberg|kaos|xatab|"
          r"chronos|tinyiso|doge|p2p|ali213|3dm|multi\d+|portable|anadius|rune")


def clean_name(s):
    orig = s
    s = re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]", " ", s)
    if " " not in s.strip():
        s = re.sub(r"[._]+", " ", s)
    else:
        s = s.replace("_", " ")
    s = re.sub(r"(?i)[-\s]+(" + _SCENE + r")\b.*$", "", s)
    s = re.sub(r"(?i)\b(v|ver|version)\s?\d+(\.\d+)+\w*", " ", s)
    s = re.sub(r"(?i)\bv\d+\b", " ", s)
    s = re.sub(r"(?i)\b(build|update)\s?\d{2,}\b.*$", " ", s)
    s = re.sub(r"(?i)\b(incl|including)\b.*$", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -_.+")
    return s or orig


# --------------------------------------------------------------------------
# Game-folder detection
# --------------------------------------------------------------------------

FILE_MARKERS = {
    # engines
    "unityplayer.dll": 3, "gameassembly.dll": 3, "data.win": 3, "options.ini": 0,
    # store / DRM SDKs
    "steam_api.dll": 3, "steam_api64.dll": 3, "steam_appid.txt": 2,
    "eossdk-win64-shipping.dll": 3, "eossdk-win32-shipping.dll": 3,
    "galaxy.dll": 3, "galaxy64.dll": 3,
    "uplay_r1_loader.dll": 3, "uplay_r1_loader64.dll": 3, "upc_r1_loader64.dll": 3,
    "uplay_r2_loader64.dll": 3,
    # emulators / cracks / fixes
    "steam_emu.ini": 3, "codex.ini": 3, "cpy.ini": 3, "onlinefix.ini": 3, "onlinefix64.dll": 3,
    "cream_api.ini": 3, "smartsteamemu.ini": 3, "3dmgame.dll": 3, "3dmgame.ini": 3, "ali213.ini": 3,
    "steam_api64.cdx": 3, "valve.ini": 2, "hlm.ini": 2, "empress.ini": 3, "steamless.ini": 2,
    "tenoke.ini": 3, "flt.ini": 3, "rune.ini": 3, "dodi.ini": 2, "steam_interfaces.txt": 2,
    # middleware
    "bink2w64.dll": 2, "binkw32.dll": 2, "bink2w32.dll": 2, "binkw64.dll": 2,
    "xinput1_3.dll": 1, "openal32.dll": 1, "sdl2.dll": 1, "unins000.exe": 1,
    "discord_game_sdk.dll": 2, "amd_ags_x64.dll": 2, "nvngx_dlss.dll": 3, "libxess.dll": 2,
    "ffx_fsr2_api_x64.dll": 2, "gfsdk_aftermath_lib.x64.dll": 2,
    # negative: regular desktop apps (Electron / Qt)
    "v8_context_snapshot.bin": -3, "qt5core.dll": -2, "qt6core.dll": -2,
}
FILE_PREFIX_MARKERS = (("goggame-", 3), ("fmod", 1), ("physx", 1), ("d3dx9_", 1), ("rgss", 3))
DIR_MARKERS = {"steam_settings": 3, "renpy": 3, "engine": 1, "__installer": 1,
               "_commonredist": 2, "commonredist": 2, "redist": 1, "mods": 1, "saves": 1}
ARCHIVE_EXT = {".pak", ".pck", ".vpk", ".bsa", ".ba2", ".forge", ".rpf", ".archive", ".big",
               ".assets", ".wad", ".cpk", ".sga", ".ff", ".ucas", ".utoc", ".rpa", ".rgssad",
               ".rgss2a", ".rgss3a", ".upk", ".gcf", ".esm", ".dcp", ".pkg", ".bnk", ".wem", ".fsb"}
ELECTRON_PAKS = {"chrome_100_percent.pak", "chrome_200_percent.pak", "resources.pak"}
LOOK_DIRS = {"bin", "bin64", "bin32", "binaries", "x64", "x86", "win64", "win32", "game", "retail",
             "release", "shipping", "_retail_", "x64_release", "win_x64", "64bit", "32bit", "exe",
             "system", "program", "final"}

BAD_EXE = re.compile(
    r"(unins|uninstall|setup|install|redist|vc_?redist|dxsetup|dxweb|directx|crash|report|bugsplat|"
    r"prereq|updat|patcher|dotnet|ndp\d|physx|easyanticheat|eac_|battleye|be_?service|cefprocess|"
    r"cefsharp|helper|sandbox|notif|overlay|touchup|cleanup|register|quicksfv|7z|unrar|winrar|"
    r"python|java|handler|crashpad|webview|activation|elevat|vconsole|dumper|repair|verify|"
    r"compiler|errorreporter|quickbms|oalinst|subprocess|dxdiag|zfgamebrowser|ue4editor|"
    r"unrealeditor|^vc_|dxwebsetup|steamless|keygen)", re.I)
LAUNCHER_EXES = {"steam.exe", "epicgameslauncher.exe", "galaxyclient.exe", "upc.exe",
                 "ubisoftconnect.exe", "eadesktop.exe", "origin.exe", "battle.net.exe",
                 "battle.net launcher.exe", "rockstarlauncher.exe", "playnite.desktopapp.exe",
                 "gamebar.exe", "xboxpcapp.exe", "amazon games ui.exe", "itch.exe",
                 "riotclientservices.exe", "riot client.exe"}


class Analysis:
    __slots__ = ("score", "exes", "entries", "markers")

    def __init__(self):
        self.score = 0
        self.exes = []       # (path, depth, size)
        self.entries = []    # DirEntry list of the folder itself
        self.markers = {}


def analyze(folder, max_entries=800):
    a = Analysis()
    found = a.markers

    def mark(key, w):
        if w > found.get(key, -99):
            found[key] = w

    def level(path, depth):
        entries = listdir(path)
        if depth == 0:
            a.entries = entries
        if len(entries) > max_entries:
            entries = entries[:max_entries]
        subdirs = []
        for e in entries:
            n = e.name.lower()
            if is_dir(e):
                if n in DIR_MARKERS:
                    mark("dir:" + n, DIR_MARKERS[n])
                if depth == 0 and n.endswith("_data"):
                    if os.path.exists(os.path.join(e.path, "globalgamemanagers")) or \
                       os.path.exists(os.path.join(e.path, "resources.assets")):
                        mark("unity_data", 3)
                if depth == 0 and n == "www":
                    for core in ("rpg_core.js", "rmmz_core.js"):
                        if os.path.exists(os.path.join(e.path, "js", core)):
                            mark("rpgmaker", 5)
                subdirs.append(e)
                continue
            ext = os.path.splitext(n)[1]
            if ext == ".exe":
                try:
                    size = e.stat().st_size
                except OSError:
                    size = 0
                a.exes.append((e.path, depth, size))
                if "-shipping" in n:
                    mark("ue_shipping", 3)
                continue
            if n in FILE_MARKERS:
                mark(n, FILE_MARKERS[n])
            elif ext in ARCHIVE_EXT and n not in ELECTRON_PAKS:
                mark("archives", 2)
            else:
                for pre, w in FILE_PREFIX_MARKERS:
                    if n.startswith(pre) and (ext == ".dll" or pre == "goggame-"):
                        mark("pre:" + pre, w)
        return subdirs

    top = level(folder, 0)
    names = {e.name.lower(): e for e in top}
    for e in top:
        n = e.name.lower()
        if n in LOOK_DIRS:
            for e2 in level(e.path, 1):
                if e2.name.lower() in LOOK_DIRS:
                    level(e2.path, 2)
    if "engine" in names:  # Unreal Engine layout: <Game>/Binaries/Win64/<Game>-Win64-Shipping.exe
        for e in top:
            if e.name.lower() == "engine":
                continue
            p = os.path.join(e.path, "Binaries", "Win64")
            if os.path.isdir(p):
                mark("unreal", 3)
                level(p, 2)
    if len([x for x in a.exes if x[1] == 0]) > 25:
        mark("too_many_exes", -3)
    a.score = sum(found.values())
    return a


def _tokens(s):
    return [t for t in re.split(r"[^a-z0-9]+", s.lower()) if len(t) > 1]


def pick_exe(folder_name, exes):
    """Choose the most likely main game executable."""
    fn = re.sub(r"[^a-z0-9]", "", clean_name(folder_name).lower())
    ftok = set(_tokens(clean_name(folder_name)))
    best, best_score = None, -1e9
    has_root_exe = any(d == 0 and not BAD_EXE.search(os.path.basename(p)) for p, d, _ in exes)
    for path, depth, size in exes:
        base = os.path.basename(path)
        stem = os.path.splitext(base)[0].lower()
        if BAD_EXE.search(base) or base.lower() in LAUNCHER_EXES:
            continue
        s = 0.0
        sn = re.sub(r"[^a-z0-9]", "", stem)
        if len(sn) >= 3 and fn and (sn in fn or fn in sn):
            s += 6
        s += 2 * len(ftok & set(_tokens(stem)))
        if depth == 0:
            s += 3
        if "-shipping" in stem:
            s += 1 if has_root_exe else 4
        if re.search(r"launcher|config|settings|setup", stem):
            s -= 3
        if re.search(r"server|dedicated|editor|modkit|sdk|tool|benchmark", stem):
            s -= 4
        if size > 0:
            s += min(max(math.log2(size / 1_000_000 + 1), 0), 9) * 0.6
        if s > best_score:
            best, best_score = path, s
    return best


def find_exe_in(folder):
    """Best exe for a known game folder (used for icons of launcher games)."""
    a = analyze(folder)
    exes = list(a.exes)
    if not [e for e in exes if not BAD_EXE.search(os.path.basename(e[0]))]:
        # Fallback: shallow walk
        stack = [(folder, 0)]
        while stack and len(exes) < 200:
            p, d = stack.pop()
            for e in listdir(p):
                if is_dir(e):
                    if d < 3:
                        stack.append((e.path, d + 1))
                elif e.name.lower().endswith(".exe"):
                    try:
                        exes.append((e.path, d, e.stat().st_size))
                    except OSError:
                        pass
    return pick_exe(os.path.basename(folder.rstrip("\\/")), exes)


THRESHOLD = 3


def detect_game(folder):
    """Return (exe, analysis) if folder looks like a game root, else (None, analysis)."""
    a = analyze(folder)
    if any(os.path.basename(p).lower() in LAUNCHER_EXES for p, _, _ in a.exes):
        return None, a  # it's a store launcher, not a game
    if a.score >= THRESHOLD and a.exes:
        exe = pick_exe(os.path.basename(folder.rstrip("\\/")), a.exes)
        if exe and os.path.basename(exe).lower() not in LAUNCHER_EXES:
            return exe, a
    return None, a


# --------------------------------------------------------------------------
# Launcher libraries
# --------------------------------------------------------------------------


def parse_vdf(text):
    root = {}
    stack = [root]
    key = None
    for m in re.finditer(r'"((?:[^"\\]|\\.)*)"|([{}])', text):
        brace = m.group(2)
        if brace == "{":
            d = {}
            stack[-1][(key or "").lower()] = d
            stack.append(d)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            s = re.sub(r'\\(["\\])', r"\1", m.group(1))
            if key is None:
                key = s
            else:
                stack[-1][key.lower()] = s
                key = None
    return root


def read_text(p):
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


STEAM_TOOL_IDS = {"228980", "1070560", "1391110", "1628350", "1493710", "1826330", "250820", "1007"}
STEAM_TOOL_RE = re.compile(r"redistributable|proton|steam linux runtime|steamworks|dedicated server|"
                           r"\bsdk\b|steamvr", re.I)


def steam_path():
    steam = reg_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath") or \
        reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")
    return os.path.normpath(steam) if steam and os.path.isdir(steam) else None


def steam_playtimes():
    """{appid: (seconds played, last played unix time)} from every Steam account on this PC.

    Steam keeps this in userdata\\<account>\\config\\localconfig.vdf. Time from several accounts
    is added up; the latest "last played" wins.
    """
    steam = steam_path()
    out = {}
    if not steam:
        return out
    for cfg in glob.glob(os.path.join(steam, "userdata", "*", "config", "localconfig.vdf")):
        apps = (parse_vdf(read_text(cfg)).get("userlocalconfigstore", {}).get("software", {})
                .get("valve", {}).get("steam", {}).get("apps", {}))
        for appid, v in apps.items():
            if not isinstance(v, dict):
                continue
            try:
                mins = int(v.get("playtime") or 0)
                last = int(v.get("lastplayed") or 0)
            except ValueError:
                continue
            if mins or last:
                secs, prev_last = out.get(appid, (0, 0))
                out[appid] = (secs + mins * 60, max(prev_last, last))
    return out


STEAM_PLACEHOLDER = re.compile(r"^appid_\d+$", re.I)


def name_from_dir(folder):
    """'StickFightTheGame' -> 'Stick Fight The Game' (folder names written without spaces)."""
    # Steam folders aren't repacks: no scene-tag / version stripping (that would turn "SniperEliteV2" into
    # "Sniper Elite"). Split only clear word boundaries, so "NBA2K24", "GTAV" and "iRacing" stay intact.
    name = folder.replace("_", " ")
    if " " not in name:
        name = re.sub(r"(?<=[A-Za-z][a-z])(?=[A-Z])"  # the|Hunter, Of|The (a lone "i" stays: iRacing)
                      r"|(?<=[A-Z])(?=[A-Z][a-z]{2})"  # DB|Xenoverse
                      r"|(?<=[a-z]{2})(?=\d)"          # Xenoverse|2, Left|4 (not after capitals: V2, NBA2K24)
                      r"|(?<=\d)(?=[A-Z][a-z])",       # 4|Dead
                      " ", name)
    return re.sub(r"\s{2,}", " ", name).strip() or folder


def scan_steam():
    games, libs_out = [], []
    steam = steam_path()
    if not steam:
        return games, libs_out
    libs = {norm(steam): steam}
    for vdf in (os.path.join(steam, "steamapps", "libraryfolders.vdf"),
                os.path.join(steam, "config", "libraryfolders.vdf")):
        data = parse_vdf(read_text(vdf)).get("libraryfolders", {})
        for k, v in data.items():
            path = v.get("path") if isinstance(v, dict) else (v if k.isdigit() else None)
            if path and os.path.isdir(path):
                libs[norm(path)] = os.path.normpath(path)
    for lib in libs.values():
        libs_out.append(lib)
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            st = parse_vdf(read_text(acf)).get("appstate", {})
            appid, name, inst = st.get("appid"), st.get("name"), st.get("installdir")
            if not (appid and name and inst):
                continue
            if appid in STEAM_TOOL_IDS or STEAM_TOOL_RE.search(name):
                continue
            try:
                if not int(st.get("stateflags", "4")) & 4:
                    continue  # not fully installed
            except ValueError:
                pass
            full = os.path.join(lib, "steamapps", "common", inst)
            if not os.path.isdir(full):
                continue
            g = {"id": f"steam:{appid}", "name": name, "source": "Steam", "install_dir": full, "appid": appid,
                 "exe": find_exe_in(full), "launch_uri": f"steam://rungameid/{appid}"}
            if STEAM_PLACEHOLDER.match(name):
                # Steam sometimes leaves "appid_674940" as the name: use the folder name for now, the app
                # looks up the real one on Steam's store afterwards
                g["name"], g["name_guess"] = name_from_dir(inst), True
            games.append(g)
    # Everything inside a Steam library is owned by Steam: don't folder-scan it again.
    return games, [steam] + [os.path.join(lib, "steamapps") for lib in libs_out]


def _epic_game(app, name, loc, exe, ns, cid):
    if exe and not os.path.isfile(exe):
        exe = None
    return {
        "id": f"epic:{app}", "name": name or app, "source": "Epic",
        "install_dir": loc, "exe": exe or find_exe_in(loc),
        "launch_uri": f"com.epicgames.launcher://apps/{ns}%3A{cid}%3A{app}?action=launch&silent=true",
    }


EPIC_UNINSTALL = ((winreg.HKEY_CURRENT_USER, winreg.KEY_WOW64_64KEY),
                  (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
                  (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY))


def scan_epic_registry(entries=None):
    """The new (2026) Epic Games Launcher installs per user and has no ProgramData manifests. Each game
    it installs gets an "EpicGames-<app>" uninstall key with EpicAppId = "namespace:catalogId:appName"."""
    if entries is None:
        entries = [v for hive, view in EPIC_UNINSTALL
                   for _, v in reg_subkeys(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", view)]
    games = []
    for v in entries:
        parts = str(v.get("epicappid") or "").split(":", 2)
        loc = v.get("installlocation") or ""
        if len(parts) != 3 or not all(parts) or not os.path.isdir(loc):
            continue
        ns, cid, app = parts
        icon = str(v.get("displayicon") or "").split(",")[0].strip('"')
        exe = icon if icon.lower().endswith(".exe") else None
        games.append(_epic_game(app, v.get("displayname"), loc, exe, ns, cid))
    return games


def scan_epic():
    games, known = [], set()  # known: apps whose manifest says they aren't a playable game
    pd = os.environ.get("ProgramData", r"C:\ProgramData")
    for item in glob.glob(os.path.join(pd, "Epic", "EpicGamesLauncher", "Data", "Manifests", "*.item")):
        try:
            with open(item, "r", encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        app = m.get("AppName")
        if not app:
            continue
        cats = [c.lower() for c in m.get("AppCategories", [])]
        if (m.get("MainGameAppName") and m.get("MainGameAppName") != app) or (cats and "games" not in cats):
            known.add(f"epic:{app}")  # DLC or not a game (engine, tool): not from the registry either
            continue
        if m.get("bIsIncompleteInstall"):  # half-installed here; a full install the registry knows still counts
            continue
        loc = m.get("InstallLocation", "")
        if not os.path.isdir(loc):
            continue
        exe = os.path.join(loc, m.get("LaunchExecutable", "")) if m.get("LaunchExecutable") else None
        games.append(_epic_game(app, m.get("DisplayName"), loc, exe,
                                m.get("CatalogNamespace", ""), m.get("CatalogItemId", "")))
    # Games installed by the new launcher (or both, after an upgrade): the manifest wins, it knows the exe
    seen = known | {g["id"] for g in games}
    for g in scan_epic_registry():
        if g["id"] not in seen:
            seen.add(g["id"])
            games.append(g)
    return games


def scan_gog():
    games, seen = [], set()
    for view in REG_VIEWS:
        for gid, v in reg_subkeys(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GOG.com\Games", view):
            if gid in seen:
                continue
            path = v.get("path")
            if not path or not os.path.isdir(path):
                continue
            if v.get("dependsOn".lower()):
                continue  # DLC
            seen.add(gid)
            exe = v.get("exe") if v.get("exe") and os.path.isfile(v.get("exe")) else find_exe_in(path)
            games.append({
                "id": f"gog:{gid}", "name": v.get("gamename") or os.path.basename(path), "source": "GOG",
                "install_dir": path, "exe": exe, "args": v.get("launchparam", "") or "",
                "workdir": v.get("workingdir") or "",
            })
    return games


def scan_ubisoft():
    games, seen = [], set()
    for view in REG_VIEWS:
        for gid, v in reg_subkeys(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Ubisoft\Launcher\Installs", view):
            path = v.get("installdir")
            if gid in seen or not path or not os.path.isdir(path):
                continue
            seen.add(gid)
            path = os.path.normpath(path)
            games.append({
                "id": f"ubisoft:{gid}", "name": clean_name(os.path.basename(path)), "source": "Ubisoft",
                "install_dir": path, "exe": find_exe_in(path), "launch_uri": f"uplay://launch/{gid}/0",
            })
    return games


def _sqlite_rows(path, sql):
    """Rows from a launcher's SQLite database, opened read-only (launchers keep it open)."""
    import sqlite3
    if not os.path.isfile(path):
        return []
    uri = "file:" + urllib.request.pathname2url(path)
    for mode in ("?mode=ro", "?mode=ro&immutable=1"):
        try:
            con = sqlite3.connect(uri + mode, uri=True, timeout=2)
            try:
                con.row_factory = sqlite3.Row
                return [dict(r) for r in con.execute(sql)]
            finally:
                con.close()
        except sqlite3.Error:
            continue
    return []


def scan_ea():
    """EA app / Origin games: registry entries + the __Installer\\installerdata.xml every EA game ships."""
    games, seen = [], set()
    dirs = []
    for root in (r"SOFTWARE\Electronic Arts", r"SOFTWARE\EA Games", r"SOFTWARE\Origin Games"):
        for view in REG_VIEWS:
            for key, v in reg_subkeys(winreg.HKEY_LOCAL_MACHINE, root, view):
                if key.lower() in ("ea desktop", "ea core", "origin", "ea app"):
                    continue
                d = v.get("install dir") or v.get("installdir") or v.get("install_dir")
                if d:
                    dirs.append((d, v.get("displayname") or key))
    for hive, path, view in UNINSTALL_KEYS:
        for _, v in reg_subkeys(hive, path, view):
            loc = v.get("installlocation")
            if loc and os.path.isfile(os.path.join(loc, "__Installer", "installerdata.xml")):
                dirs.append((loc, v.get("displayname") or ""))
    for d, title in dirs:
        d = os.path.normpath(d.strip().strip('"'))
        if not os.path.isdir(d) or norm(d) in seen:
            continue
        xml = read_text(os.path.join(d, "__Installer", "installerdata.xml"))
        if not xml and not title:
            continue
        seen.add(norm(d))
        m = re.search(r"<gameTitle[^>]*locale=\"en_US\"[^>]*>([^<]+)</gameTitle>", xml) or \
            re.search(r"<gameTitle[^>]*>([^<]+)</gameTitle>", xml)
        name = (m.group(1).strip() if m else "") or title or clean_name(os.path.basename(d))
        games.append({"id": "ea:" + norm(d), "name": name, "source": "EA", "install_dir": d, "exe": find_exe_in(d)})
    return games


def scan_amazon():
    """Amazon Games (Prime Gaming) library."""
    db = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Amazon Games", "Data", "Games", "Sql",
                      "GameInstallInfo.sqlite")
    games = []
    for r in _sqlite_rows(db, "SELECT * FROM DbSet"):
        path = r.get("InstallDirectory")
        if not r.get("Id") or not path or not os.path.isdir(path) or str(r.get("Installed", 1)) in ("0", "False"):
            continue
        games.append({"id": f"amazon:{r['Id']}", "name": r.get("ProductTitle") or clean_name(os.path.basename(path)),
                      "source": "Amazon", "install_dir": os.path.normpath(path), "exe": find_exe_in(path),
                      "launch_uri": f"amazon-games://play/{r['Id']}"})
    return games


def _iso_ts(s):
    """'2024-05-01 12:34:56.789+00:00' / ISO strings -> unix time (0 if unknown)."""
    import datetime
    try:
        dt = datetime.datetime.fromisoformat(str(s).strip().replace(" ", "T", 1))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return int(dt.timestamp())
    except (ValueError, TypeError):
        return 0


def scan_itch():
    """itch.io app installs ("caves"), with the play time the app records."""
    db = os.path.join(os.environ.get("APPDATA", ""), "itch", "db", "butler.db")
    games = []
    rows = _sqlite_rows(db, "SELECT c.id AS cave, c.game_id, c.install_folder_name AS folder, c.seconds_run, "
                            "c.last_touched_at, l.path AS loc, g.title, g.cover_url, g.classification "
                            "FROM caves c JOIN install_locations l ON l.id = c.install_location_id "
                            "LEFT JOIN games g ON g.id = c.game_id")
    for r in rows:
        path = os.path.join(r.get("loc") or "", r.get("folder") or "")
        if not r.get("folder") or not os.path.isdir(path):
            continue
        if r.get("classification") and r["classification"] not in ("game", "tool"):
            continue
        g = {"id": f"itch:{r['game_id']}", "name": r.get("title") or clean_name(r["folder"]), "source": "itch.io",
             "install_dir": os.path.normpath(path), "exe": find_exe_in(path),
             "launch_uri": f"itch://caves/{r['cave']}/launch",
             "launcher_time": [int(r.get("seconds_run") or 0), _iso_ts(r.get("last_touched_at"))]}
        if r.get("cover_url"):
            g["cover_url"] = r["cover_url"]
        games.append(g)
    return games


def scan_rockstar():
    """Rockstar Games Launcher titles (GTA V, Red Dead Redemption 2, …)."""
    games, seen = [], set()
    for view in REG_VIEWS:
        for key, v in reg_subkeys(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Rockstar Games", view):
            d = v.get("installfolder") or v.get("install folder")
            if key.lower() in ("launcher", "rockstar games social club", "social club") or not d:
                continue
            d = os.path.normpath(d.strip().strip('"'))
            if not os.path.isdir(d) or norm(d) in seen:
                continue
            seen.add(norm(d))
            games.append({"id": "rockstar:" + norm(d), "name": key, "source": "Rockstar", "install_dir": d,
                          "exe": find_exe_in(d)})
    return games


RIOT_PRODUCTS = {"valorant": "VALORANT", "league_of_legends": "League of Legends", "bacon": "Legends of Runeterra",
                 "lion": "2XKO"}


def scan_riot():
    """Riot Client games (VALORANT, League of Legends, …), launched through RiotClientServices."""
    pd = os.environ.get("ProgramData", r"C:\ProgramData")
    try:
        with open(os.path.join(pd, "Riot Games", "RiotClientInstalls.json"), "r", encoding="utf-8") as f:
            rc = json.load(f)
    except (OSError, ValueError):
        rc = {}
    client = next((p for p in (rc.get("rc_default"), rc.get("rc_live")) if p and os.path.isfile(p)), None)
    games = []
    for yaml in glob.glob(os.path.join(pd, "Riot Games", "Metadata", "*", "*.product_settings.yaml")):
        product, _, patchline = os.path.basename(os.path.dirname(yaml)).partition(".")
        if product == "riot_client":
            continue
        m = re.search(r'product_install_full_path:\s*"?([^"\r\n]+)"?', read_text(yaml))
        path = os.path.normpath(m.group(1).strip()) if m else ""
        if not path or not os.path.isdir(path):
            continue
        g = {"id": f"riot:{product}", "name": RIOT_PRODUCTS.get(product, clean_name(product.replace("_", " "))),
             "source": "Riot", "install_dir": path, "exe": find_exe_in(path)}
        if client:
            g["launcher_cmd"] = [client, f"--launch-product={product}", f"--launch-patchline={patchline or 'live'}"]
        games.append(g)
    return games


def gog_playtimes():
    """{gog product id: (seconds, last played)} from GOG Galaxy's database."""
    db = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "GOG.com", "Galaxy", "storage",
                      "galaxy-2.0.db")
    out = {}
    for r in _sqlite_rows(db, "SELECT releaseKey, SUM(minutesInGame) AS mins FROM GameTimes GROUP BY releaseKey"):
        key = str(r.get("releaseKey") or "")
        if key.startswith("gog_"):
            out[key[4:]] = [int(r.get("mins") or 0) * 60, 0]
    for r in _sqlite_rows(db, "SELECT gameReleaseKey AS k, lastPlayedDate AS d FROM LastPlayedDates"):
        key = str(r.get("k") or "")
        if key.startswith("gog_"):
            out.setdefault(key[4:], [0, 0])[1] = _iso_ts(r.get("d"))
    return {k: tuple(v) for k, v in out.items()}


def battlenet_lastplayed():
    """{product uid: last played unix time} from Battle.net.config (Battle.net keeps no hours locally)."""
    try:
        with open(os.path.join(os.environ.get("APPDATA", ""), "Battle.net", "Battle.net.config"), "r",
                  encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for uid, v in (cfg.get("Games") or {}).items():
        try:
            if isinstance(v, dict) and int(v.get("LastPlayed") or 0):
                out[uid.lower()] = int(v["LastPlayed"])
        except ValueError:
            pass
    return out


# Battle.net product uid -> (title, launch code for `Battle.net.exe --exec="launch <code>"`)
BNET_PRODUCTS = {
    "prometheus": ("Overwatch 2", "Pro"), "fenris": ("Diablo IV", "Fen"), "osi": ("Diablo II: Resurrected", "OSI"),
    "diablo3": ("Diablo III", "D3"), "wow": ("World of Warcraft", "WoW"), "hs_beta": ("Hearthstone", "WTCG"),
    "hero": ("Heroes of the Storm", "Hero"), "s2": ("StarCraft II", "S2"), "s1": ("StarCraft: Remastered", "S1"),
    "w3": ("Warcraft III: Reforged", "W3"), "anbs": ("Diablo Immortal", "ANBS"),
    "wlby": ("Crash Bandicoot 4: It's About Time", "WLBY"), "rtro": ("Blizzard Arcade Collection", "RTRO"),
    "auks": ("Call of Duty", "AUKS"), "lazarus": ("Call of Duty: Modern Warfare", "ODIN"),
    "fore": ("Call of Duty: Vanguard", "FORE"), "viper": ("Call of Duty: Black Ops 4", "VIPR"),
    "zeus": ("Call of Duty: Black Ops Cold War", "ZEUS"),
}
_bnet_exe = None


def battlenet_exe():
    global _bnet_exe
    if _bnet_exe is None:
        _bnet_exe = ""
        cands = []
        for hive, path, view in UNINSTALL_KEYS:
            for _, v in reg_subkeys(hive, path, view):
                if (v.get("displayname") or "").lower() == "battle.net" and v.get("installlocation"):
                    cands.append(v["installlocation"])
        cands += [os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Battle.net"),
                  os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Battle.net")]
        for d in cands:
            p = os.path.join(d, "Battle.net.exe")
            if os.path.isfile(p):
                _bnet_exe = p
                break
    return _bnet_exe or None


def bnet_product(folder):
    """Product uid from a Battle.net install's .build.info (pipe-separated table)."""
    lines = [ln for ln in read_text(os.path.join(folder, ".build.info")).splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    head = [h.split("!")[0].strip().lower() for h in lines[0].split("|")]
    rows = [dict(zip(head, ln.split("|"), strict=False)) for ln in lines[1:]]
    row = next((r for r in rows if r.get("active", "1").strip() == "1"), rows[0])
    return (row.get("product") or "").strip().lower() or None


def bnet_game(folder):
    if not os.path.isfile(os.path.join(folder, ".build.info")):
        return None
    uid = bnet_product(folder)
    if not uid or uid in ("agent", "bna", "battle.net"):
        return None
    exe = find_exe_in(folder)
    title, code = BNET_PRODUCTS.get(uid, (None, None))
    name = title or (product_name(exe) if exe else None) or clean_name(os.path.basename(folder))
    g = {"id": f"bnet:{uid}", "name": name, "source": "Battle.net", "install_dir": folder, "exe": exe}
    bn = battlenet_exe()
    if code and bn:
        g["launcher_cmd"] = [bn, f"--exec=launch {code}"]
    return g


def scan_minecraft():
    """Minecraft Java launchers/clients and CurseForge modpacks (Bedrock comes from scan_xbox)."""
    games = []
    home = os.path.expanduser("~")
    appdata = os.environ.get("APPDATA", "")
    local = os.environ.get("LOCALAPPDATA", "")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    cf_root = os.path.join(home, "curseforge", "minecraft")
    dot_mc = os.path.join(appdata, ".minecraft")

    java = next((p for p in (
        os.path.join(pf86, "Minecraft Launcher", "MinecraftLauncher.exe"),
        os.path.join(pf86, "Minecraft", "MinecraftLauncher.exe"),
        os.path.join(pf, "Minecraft Launcher", "MinecraftLauncher.exe"),
        os.path.join(cf_root, "Install", "minecraft.exe"),  # official launcher bundled with CurseForge
    ) if os.path.isfile(p)), None)
    if java:
        games.append({"id": "minecraft:java", "name": "Minecraft: Java Edition", "source": "Minecraft",
                      "install_dir": dot_mc if os.path.isdir(dot_mc) else os.path.dirname(java), "exe": java,
                      "art_lookup": False})

    clients = [
        ("lunar", "Lunar Client", os.path.join(local, "Programs", "Lunar Client", "Lunar Client.exe")),
        ("prism", "Prism Launcher", os.path.join(local, "Programs", "PrismLauncher", "prismlauncher.exe")),
        ("modrinth", "Modrinth App", os.path.join(local, "Modrinth App", "Modrinth App.exe")),
        ("tlauncher", "TLauncher", os.path.join(appdata, ".minecraft", "TLauncher.exe")),
        ("atlauncher", "ATLauncher", os.path.join(appdata, "ATLauncher", "ATLauncher.exe")),
        ("feather", "Feather Client", os.path.join(local, "Programs", "feather-launcher", "Feather Launcher.exe")),
        ("badlion", "Badlion Client", os.path.join(pf, "Badlion Client", "Badlion Client.exe")),
    ]
    for key, name, exe in clients:
        if os.path.isfile(exe):
            games.append({"id": f"minecraft:{key}", "name": name, "source": "Minecraft",
                          "install_dir": os.path.dirname(exe), "exe": exe, "art_lookup": False})

    cf_exe = os.path.join(local, "Programs", "CurseForge Windows", "CurseForge.exe")
    inst_root = os.path.join(cf_root, "Instances")
    if os.path.isfile(cf_exe) and os.path.isdir(inst_root):
        for e in listdir(inst_root):
            f = os.path.join(e.path, "minecraftinstance.json")
            if not is_dir(e) or not os.path.isfile(f):
                continue
            try:
                with open(f, "r", encoding="utf-8-sig") as fh:
                    j = json.load(fh)
            except (OSError, ValueError):
                continue
            g = {"id": f"curseforge:{j.get('guid') or e.name}", "name": j.get("name") or e.name,
                 "source": "CurseForge", "install_dir": e.path, "exe": cf_exe, "launcher_cmd": [cf_exe],
                 "art_lookup": False, "subtitle": f"Minecraft {j.get('gameVersion', '')} modpack".replace("  ", " ")}
            thumb = (j.get("installedModpack") or {}).get("thumbnailUrl")
            if thumb and thumb.startswith("https://"):
                g["cover_url"] = thumb
            games.append(g)
    return games


def scan_roblox():
    """Roblox: one entry that opens the Roblox app (same as its Start Menu shortcut)."""
    exe = None
    for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Classes\roblox-player\shell\open\command"),
                      (winreg.HKEY_CLASSES_ROOT, r"roblox-player\shell\open\command")):
        try:
            with winreg.OpenKey(hive, key) as k:
                cmd = winreg.QueryValue(k, None)
            m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd or "")
            cand = m and (m.group(1) or m.group(2))
            if cand and os.path.isfile(cand):
                exe = cand
                break
        except OSError:
            pass
    if not exe:  # newest installed version
        vers = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Roblox", "Versions")
        found = [os.path.join(e.path, "RobloxPlayerBeta.exe") for e in listdir(vers) if is_dir(e)]
        found = [p for p in found if os.path.isfile(p)]
        if found:
            exe = max(found, key=os.path.getmtime)
    if not exe:
        return []
    # Roblox is a game in its own right (not a store), so it's listed with the regular games
    return [{"id": "roblox:player", "name": "Roblox", "source": "Local", "install_dir": os.path.dirname(exe),
             "exe": exe, "art_lookup": False}]


def _oculus_libraries():
    base = reg_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Oculus VR, LLC\Oculus", "Base")
    libs = []
    if base:
        libs.append(base)
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Oculus VR, LLC\Oculus\Libraries")
    except OSError:
        root = None
    if root:
        with root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub) as k:
                        for name in ("OriginalPath", "Path"):
                            try:
                                p = winreg.QueryValueEx(k, name)[0]
                            except OSError:
                                continue
                            if p and os.path.isdir(p):
                                libs.append(p)
                                break
                except OSError:
                    pass
    out, seen = [], set()
    for p in libs:
        if norm(p) not in seen:
            seen.add(norm(p))
            out.append(p)
    return out, base


def scan_meta(libraries=None):
    """Meta Horizon (Oculus) PC VR games: <library>\\Manifests\\*.json -> <library>\\Software\\<name>."""
    libs, base = _oculus_libraries() if libraries is None else (libraries, None)
    games = []
    for lib in libs:
        for mf in glob.glob(os.path.join(lib, "Manifests", "*.json")):
            try:
                with open(mf, "r", encoding="utf-8-sig") as f:
                    m = json.load(f)
            except (OSError, ValueError):
                continue
            canon = m.get("canonicalName") or ""
            if not canon or m.get("isCore") or m.get("packageType") not in (None, "APP") \
                    or m.get("parentCanonicalName") or canon.startswith("oculus-"):
                continue
            inst = os.path.join(lib, "Software", canon)
            exe = os.path.join(inst, m.get("launchFile") or "")
            if not m.get("launchFile") or not os.path.isfile(exe):
                continue
            name = product_name(exe) or " ".join(w.capitalize() for w in re.split(r"[-_]+", canon) if w)
            g = {"id": f"meta:{m.get('appId') or canon}", "name": name, "source": "Meta", "install_dir": inst,
                 "exe": exe, "args": m.get("launchParameters") or "", "art_lookup": False}
            assets = os.path.join(base or lib, "CoreData", "Software", "StoreAssets", canon + "_assets")
            for key, files in (("cover_path", ("cover_square_image.jpg", "icon_image.jpg")),
                               ("hero_path", ("cover_landscape_image_large.png", "cover_landscape_image.jpg",
                                              "original.jpg"))):
                p = next((os.path.join(assets, f) for f in files if os.path.isfile(os.path.join(assets, f))), None)
                if p:
                    g[key] = p
            games.append(g)
    return games


# Microsoft's own casual games: recognised even when the Store catalog can't be reached
MS_CASUAL = ("microsoft.microsoftsolitairecollection", "microsoft.microsoftminesweeper", "microsoft.microsoftmahjong",
             "microsoft.microsoftjigsaw", "microsoft.microsoftsudoku", "microsoft.microsoftultimatewordgames",
             "microsoft.microsofttreasurehunt", "microsoft.microsoftbingo", "microsoft.microsoftpinball",
             "microsoft.mahjong", "microsoft.minesweeper", "microsoft.microsoftwordament")
# never games: skip without asking the Store
_NOT_GAME = re.compile(r"^(microsoft\.(windows|xbox|gaming|language|vclibs|net\.|ui\.|services|desktopappinstaller|"
                       r"store|getHelp|bing|people|yourphone|zune|screensketch|sechealth|ink\.|winget|widgets|"
                       r"applicationcompat|webmedia|webp|heif|raw|av1|avc|vp9|mpeg2|hevc|outlook|todos|office|"
                       r"powerautomate|copilot|edge|onedrive|teams|paint|devhome)|microsoftwindows\.|"
                       r"microsoftcorporationii\.|windows\.|nvidiacorp\.|realtek|appup\.|dolby|"
                       r"pythonsoftwarefoundation\.)|extension$", re.I)


def _store_kinds(pfns):
    """{package family name: True if the Microsoft Store lists it as a game}. Cached on disk."""
    path = os.path.join(os.environ.get("APPDATA", ""), "GameLauncher", "storekinds.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    todo = [p for p in pfns if p not in cache]

    def ask(pfn):
        q = urllib.parse.urlencode({"alternateId": "PackageFamilyName", "value": pfn, "market": "US",
                                    "languages": "en-US", "fieldsTemplate": "details"})
        req = urllib.request.Request("https://displaycatalog.mp.microsoft.com/v7.0/products/lookup?" + q,
                                     headers={"User-Agent": "Mozilla/5.0 GameLauncher/2.0"})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                prods = json.load(r).get("Products") or []
        except Exception:
            return pfn, None  # offline: ask again next scan
        p = prods[0] if prods else {}
        title = ((p.get("LocalizedProperties") or [{}])[0]).get("ProductTitle") or ""
        return pfn, {"game": p.get("ProductKind") == "Game", "title": title}

    if todo:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(8) as ex:
            for pfn, res in ex.map(ask, todo):
                if res is not None:
                    cache[pfn] = res
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cache, f)
        except OSError:
            pass
    return cache


def _appx_logo(loc):
    """Square tile logo from AppxManifest.xml (resolving .scale-200 style variants)."""
    try:
        man = ET.parse(os.path.join(loc, "AppxManifest.xml")).getroot()
    except Exception:
        return None
    for el in man.iter():
        if el.tag.split("}")[-1] == "VisualElements":
            lg = el.get("Square150x150Logo") or el.get("Square44x44Logo")
            if not lg:
                return None
            p = os.path.join(loc, lg)
            if os.path.isfile(p):
                return p
            base, ext = os.path.splitext(p)
            variants = glob.glob(glob.escape(base) + ".*" + ext)
            # prefer the biggest plain (non contrast/target) variant
            variants = [v for v in variants if "contrast" not in v.lower() and "targetsize" not in v.lower()] or variants
            return max(variants, key=os.path.getsize) if variants else None
    return None


def scan_xbox():
    """Xbox app / Microsoft Store games: Game Pass style games (MicrosoftGame.config) plus classic Store
    games like Microsoft Solitaire Collection, recognised through the Store catalog."""
    games = []
    rows = run_ps(
        "$apps=@{}; Get-StartApps | ForEach-Object { $pf=($_.AppID -split '!')[0]; if(-not $apps[$pf]){$apps[$pf]=$_} };"
        "Get-AppxPackage | Where-Object { -not $_.IsFramework -and $_.InstallLocation -and "
        "$_.SignatureKind -eq 'Store' } | ForEach-Object { $s=$apps[$_.PackageFamilyName];"
        "[pscustomobject]@{Name=$_.Name;PackageFamilyName=$_.PackageFamilyName;InstallLocation=$_.InstallLocation;"
        "Config=(Test-Path -LiteralPath (Join-Path $_.InstallLocation 'MicrosoftGame.config'));"
        "StartName=$(if($s){$s.Name});AppID=$(if($s){$s.AppID})} } | ConvertTo-Json -Compress")
    if isinstance(rows, dict):
        rows = [rows]
    others = [r for r in rows if not r.get("Config") and r.get("AppID") and r.get("PackageFamilyName")
              and not _NOT_GAME.search(r.get("Name") or "")]
    kinds = _store_kinds([r["PackageFamilyName"] for r in others]) if others else {}
    for r in rows:
        loc, pfn = r.get("InstallLocation"), r.get("PackageFamilyName")
        if not loc or not pfn:
            continue
        if not r.get("Config"):
            if r not in others:
                continue
            info = kinds.get(pfn)
            known = (r.get("Name") or "").lower() in MS_CASUAL
            if not (info and info.get("game")) and not (info is None and known):
                continue
            app_id = r["AppID"].split("!", 1)[1]
            name = (info or {}).get("title") or r.get("StartName") or r.get("Name")
            games.append({
                "id": f"xbox:{pfn}", "name": name, "source": "Xbox", "install_dir": loc, "exe": None,
                "launch_uri": f"shell:AppsFolder\\{pfn}!{app_id}", "logo": _appx_logo(loc),
            })
            continue
        name, app_id, exe, logo = None, "Game", None, None
        try:
            cfg = ET.parse(os.path.join(loc, "MicrosoftGame.config")).getroot()
            for el in cfg.iter():
                tag = el.tag.split("}")[-1]
                if tag == "ShellVisuals":
                    name = el.get("DefaultDisplayName") or name
                    lg = el.get("Square150x150Logo") or el.get("Square44x44Logo")
                    if lg and lg.lower().endswith(".png"):
                        logo = os.path.join(loc, lg)
                elif tag == "Executable" and not exe:
                    exe = os.path.join(loc, el.get("Name", ""))
                    app_id = el.get("Id") or app_id
        except Exception:
            pass
        try:
            man = ET.parse(os.path.join(loc, "AppxManifest.xml")).getroot()
            for el in man.iter():
                if el.tag.split("}")[-1] == "Application" and el.get("Id"):
                    app_id = el.get("Id")
                    break
        except Exception:
            pass
        name = name or r.get("Name")
        # Minecraft (Bedrock) belongs with the other Minecraft editions, not under Xbox
        source = "Minecraft" if "minecraft" in (name + (r.get("Name") or "")).lower() else "Xbox"
        games.append({
            "id": f"xbox:{pfn}", "name": name, "source": source, "install_dir": loc,
            "exe": exe if exe and os.path.isfile(exe) else None,
            "launch_uri": f"shell:AppsFolder\\{pfn}!{app_id}",
            "logo": logo if logo and os.path.isfile(logo) else None,
        })
    return games


# --------------------------------------------------------------------------
# Shortcuts, uninstall entries and folder walk
# --------------------------------------------------------------------------

STOP_PARENTS = {"program files", "program files (x86)", "games", "common", "steamapps", "desktop",
                "downloads", "documents", "users", "xboxgames", "epic games", "gog games", "steamlibrary"}


def _climb_for_game(start, max_up=2):
    """From a folder, look at it and a couple of parents for a game root."""
    d = start
    for _ in range(max_up + 1):
        if not d or os.path.dirname(d) == d:
            return None
        if os.path.basename(d).lower() in STOP_PARENTS:
            return None
        a = analyze(d)
        if a.score >= THRESHOLD:
            return d
        d = os.path.dirname(d)
    return None


def scan_shortcuts():
    games = []
    rows = run_ps(
        "$sh=New-Object -ComObject WScript.Shell;"
        "$dirs=@([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('CommonDesktopDirectory'),"
        "[Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('CommonPrograms'));"
        "$out=@();foreach($d in $dirs){if($d -and (Test-Path -LiteralPath $d)){"
        "Get-ChildItem -LiteralPath $d -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | ForEach-Object {"
        "try{$l=$sh.CreateShortcut($_.FullName);$out+=[pscustomobject]@{name=$_.BaseName;target=$l.TargetPath;"
        "args=$l.Arguments;wd=$l.WorkingDirectory}}catch{}}}};"
        "if($out.Count){$out | ConvertTo-Json -Compress}")
    for r in rows:
        t = r.get("target") or ""
        if not t.lower().endswith(".exe") or not os.path.isfile(t):
            continue
        base = os.path.basename(t)
        if BAD_EXE.search(base) or base.lower() in LAUNCHER_EXES:
            continue
        root = _climb_for_game(os.path.dirname(t))
        if not root:
            continue
        games.append({
            "id": "local:" + norm(root), "name": r.get("name") or clean_name(os.path.basename(root)),
            "source": "Local", "install_dir": root, "exe": t, "args": r.get("args") or "",
            "workdir": r.get("wd") or "",
        })
    return games


UNINSTALL_KEYS = [
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_32KEY),
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY),
]


def scan_uninstall():
    games, seen = [], set()
    windir = norm(os.environ.get("SystemRoot", r"C:\Windows"))
    for hive, path, view in UNINSTALL_KEYS:
        for _, v in reg_subkeys(hive, path, view):
            name = v.get("displayname")
            if not name or v.get("systemcomponent") == 1:
                continue
            loc = (v.get("installlocation") or "").strip().strip('"')
            icon = (v.get("displayicon") or "").split(",")[0].strip().strip('"')
            if not loc and icon.lower().endswith(".exe"):
                loc = os.path.dirname(icon)
            if not loc or not os.path.isdir(loc):
                continue
            loc = os.path.normpath(loc)
            key = norm(loc)
            if key in seen or key.startswith(windir) or os.path.dirname(loc) == loc:
                continue
            if os.path.basename(loc).lower() in STOP_PARENTS:
                continue
            seen.add(key)
            exe, a = detect_game(loc)
            if not exe:
                continue
            if icon.lower().endswith(".exe") and os.path.isfile(icon) and norm(icon).startswith(key) \
                    and not BAD_EXE.search(os.path.basename(icon)) \
                    and os.path.basename(icon).lower() not in LAUNCHER_EXES:
                exe = icon
            games.append({"id": "local:" + key, "name": name, "source": "Local", "install_dir": loc, "exe": exe})
    return games


SKIP_DIRS = {
    "windows", "$recycle.bin", "system volume information", "programdata", "appdata", "recovery",
    "perflogs", "msocache", "$windows.~bt", "$windows.~ws", "$winreagent", "windowsapps", "xboxgames",
    "node_modules", ".git", ".svn", ".hg", "__pycache__", "site-packages", ".vs", ".vscode", ".idea",
    ".cache", ".gradle", ".m2", ".nuget", ".cargo", ".rustup", "intel", "amd", "nvidia",
    "nvidia corporation", "common files", "microsoft", "microsoft office", "microsoft visual studio",
    "windows kits", "windows defender", "windows nt", "windowspowershell", "windows mail",
    "windows media player", "windows photo viewer", "windows sidebar", "dotnet", "reference assemblies",
    "internet explorer", "msbuild", "microsoft sdks", "microsoft sql server", "shadercache", "workshop",
    "downloading", "temp", "tmp", "compatdata", "_commonredist", "commonredist", "redist", "directx",
    "vcredist", "prerequisites", "$sxs", "onedrive", "google", "mozilla firefox", "java", "jdk",
    "python", "anaconda3", "miniconda3", "msys64", "cygwin64", "android", "sdk", "wsl", "docker",
    "packages", "modifiablewindowsapps", "steam", "epic games launcher", "gog galaxy",
    "ubisoft game launcher", "ea desktop", "electronic arts\\ea desktop", "origin", "battle.net",
    "riot client", "rockstar games launcher", "config.msi", "boot", "efi", "msys2",
}

GAMEY_ROOT = re.compile(r"game|steam|epic|gog|repack|crack|fitgirl|dodi|ubisoft|origin|\bea\b|"
                        r"riot|battle\.?net|blizzard|rockstar|emulat|igry|juegos|jeux|spiele|"
                        r"παιχν|torrent", re.I)


# "Cracked Games", "Cracked", "My_Cracks"...: games inside go to Cracked. Whole word only, so a game
# called "Crackdown" isn't treated as cracked.
CRACKED_DIR = re.compile(r"(?<![a-z0-9])crack(?:ed|s)?(?![a-z0-9])", re.I)
CRACKED_DEPTH = 4
CRACKED_FOLDER_NAME = "Cracked Games"


def cracked_folders(extra_folders=()):
    """Existing 'Cracked Games' style folders: at the top of a drive, in the user's folders, or added in Settings."""
    found = []
    for base in fixed_drives() + _user_dirs():
        for e in listdir(base):
            if is_dir(e) and CRACKED_DIR.search(e.name):
                found.append(os.path.normpath(e.path))
    for f in extra_folders or []:
        if os.path.isdir(f) and any(CRACKED_DIR.search(p) for p in os.path.normpath(f).split(os.sep)):
            found.append(os.path.normpath(f))
    out, seen = [], set()
    for f in found:
        if norm(f) not in seen:
            seen.add(norm(f))
            out.append(f)
    return out


def suggest_cracked_folder():
    """Where to create the folder: the top of the fixed drive with the most free space (games are big)."""
    best, free = None, -1
    for d in fixed_drives():
        try:
            f = shutil.disk_usage(d).free
        except OSError:
            continue
        if f > free:
            best, free = d, f
    return os.path.join(best or "C:\\", CRACKED_FOLDER_NAME)


def _user_dirs():
    home = os.path.expanduser("~")
    out = []
    for sub in ("Desktop", "Downloads", "Documents", "Games", os.path.join("OneDrive", "Desktop")):
        p = os.path.join(home, sub)
        if os.path.isdir(p):
            out.append(p)
    return out


def scan_roots(extra_folders, deep):
    roots = []  # (path, max_depth)
    drives = fixed_drives()
    if deep:
        roots += [(d, 7) for d in drives]
    else:
        for d in drives:
            for e in listdir(d):
                n = e.name.lower()
                if not is_dir(e) or n in SKIP_DIRS or n.startswith(("$", ".")):
                    continue
                if n in ("program files", "program files (x86)", "users"):
                    continue  # handled below
                # Folders named like game folders get a deep look, everything else a shallower one
                roots.append((e.path, 4 if GAMEY_ROOT.search(e.name) else 2))
            for pf in ("Program Files", "Program Files (x86)"):
                p = os.path.join(d, pf)
                if os.path.isdir(p):
                    roots.append((p, 3))
        roots += [(p, 3) for p in _user_dirs()]
        itch = os.path.join(os.environ.get("APPDATA", ""), "itch", "apps")
        if os.path.isdir(itch):
            roots.append((itch, 2))
    for f in extra_folders or []:
        if os.path.isdir(f):
            roots.append((f, 6))
    return roots


def walk_for_games(roots, skip_trees, progress, cancel):
    games = []
    visited = set()
    skip = {norm(p) for p in skip_trees}
    windir = norm(os.environ.get("SystemRoot", r"C:\Windows"))
    for root, root_depth in roots:
        stack = [(root, 0, root_depth)]
        while stack:
            if cancel():
                return games
            path, depth, max_depth = stack.pop()
            key = norm(path)
            if key in visited or key in skip or key == windir:
                continue
            visited.add(key)
            progress(path)
            bg = bnet_game(path)
            if bg:
                games.append(bg)
                continue
            is_drive_root = os.path.dirname(path.rstrip("\\/")) == path.rstrip("\\/") or len(key) <= 3
            exe, a = (None, analyze(path)) if is_drive_root else detect_game(path)
            if exe:
                games.append({
                    "id": "local:" + key, "name": clean_name(os.path.basename(path.rstrip("\\/"))),
                    "source": "Local", "install_dir": path, "exe": exe,
                })
                continue
            if depth >= max_depth:
                continue
            for e in a.entries:
                n = e.name.lower()
                if n in SKIP_DIRS or n.startswith((".", "$")) or not is_dir(e):
                    continue
                # A "Cracked Games" folder (anywhere) is always searched a few levels further
                deeper = max(max_depth, depth + 1 + CRACKED_DEPTH) if CRACKED_DIR.search(e.name) else max_depth
                stack.append((e.path, depth + 1, deeper))
    return games


# --------------------------------------------------------------------------
# Combine everything
# --------------------------------------------------------------------------


def _related(a, b):
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def scan_all(extra_folders=(), deep=False, progress=lambda m: None, cancel=lambda: False):
    launcher, skip_trees = [], []

    steps = [("Steam", scan_steam), ("Epic Games", scan_epic), ("GOG", scan_gog),
             ("Ubisoft Connect", scan_ubisoft), ("Xbox / Microsoft Store", scan_xbox),
             ("Amazon Games", scan_amazon), ("itch.io", scan_itch), ("Riot Client", scan_riot),
             ("Minecraft", scan_minecraft), ("Roblox", scan_roblox), ("Meta Horizon", scan_meta)]
    for label, fn in steps:
        if cancel():
            return []
        progress(f"Reading {label} library…")
        try:
            res = fn()
        except Exception:
            res = []
        if fn is scan_steam:
            res, steam_dirs = res
            skip_trees += steam_dirs
        launcher += res
    skip_trees += [g["install_dir"] for g in launcher]

    # EA / Rockstar also register games bought on Steam or Epic: only keep the ones not found above
    registered = []
    for label, fn in (("EA app", scan_ea), ("Rockstar Games", scan_rockstar)):
        if cancel():
            return []
        progress(f"Reading {label} library…")
        try:
            registered += fn()
        except Exception:
            pass

    progress("Reading desktop & start-menu shortcuts…")
    shortcuts = scan_shortcuts() if not cancel() else []
    progress("Reading installed programs…")
    uninstall = scan_uninstall() if not cancel() else []
    progress("Scanning folders…")
    folders = walk_for_games(scan_roots(extra_folders, deep), skip_trees,
                             lambda p: progress("Scanning " + p), cancel)

    # Battle.net games come out of the folder walk but rank like launcher games
    bnet = [g for g in folders if g["source"] == "Battle.net"]
    folders = [g for g in folders if g["source"] != "Battle.net"]
    seen_bnet = set()
    for g in bnet:
        if g["id"] in seen_bnet:  # same product installed twice: keep the first
            g["id"] += ":" + norm(g["install_dir"])
        seen_bnet.add(g["id"])
    launcher += bnet
    accepted = list(launcher)
    for g in launcher:
        g["_key"] = norm(g["install_dir"])
    skip_keys = [norm(p) for p in skip_trees]
    for g in registered + shortcuts + uninstall + folders:
        k = norm(g["install_dir"])
        if any(k == s or k.startswith(s + os.sep) for s in skip_keys):
            continue
        hit = next((x for x in accepted if _related(k, x["_key"])), None)
        if hit is None:
            g["_key"] = k
            accepted.append(g)
        elif hit["source"] == "Local" and len(k) < len(hit["_key"]):
            # Found an outer folder for an already known local game: use it as the install dir.
            hit["_key"], hit["install_dir"], hit["id"] = k, g["install_dir"], "local:" + k
    for g in accepted:
        g.pop("_key", None)
        g["install_dir"] = os.path.normpath(g["install_dir"])
        if g.get("exe"):
            g["exe"] = os.path.normpath(g["exe"])
        if g["source"] == "Local" and _codey(g["name"]) and g.get("exe"):
            pn = product_name(g["exe"])
            if pn:
                g["name"] = pn
        if g["source"] == "Local":
            g["source"] = "Cracked" if is_cracked(g["install_dir"]) else "Misc"
    return accepted


CRACK_MARKERS = {"steam_emu.ini", "codex.ini", "cpy.ini", "onlinefix.ini", "onlinefix64.dll", "cream_api.ini",
                 "smartsteamemu.ini", "3dmgame.dll", "3dmgame.ini", "ali213.ini", "steam_api64.cdx", "empress.ini",
                 "tenoke.ini", "flt.ini", "rune.ini", "steamless.ini", "dir:steam_settings"}


def is_cracked(folder):
    """In a folder like 'E:\\Cracked Games\\...' or ships crack / Steam-emulator files."""
    parts = os.path.normpath(folder).split(os.sep)
    if any(CRACKED_DIR.search(p) for p in parts):
        return True
    return bool(CRACK_MARKERS & set(analyze(folder).markers))


def _codey(name):
    """Folder names like '_CP2077_', 'BET', 'GTAV_x64' that aren't nice titles."""
    return " " not in name.strip() and (len(name) <= 6 or re.search(r"\d|_", name) or name.isupper())


_GENERIC_PRODUCT = re.compile(r"unity|unreal|ue4|ue5|bootstrap|launcher|engine|^game$|player|"
                              r"microsoft|windows|\.exe", re.I)


def product_name(exe):
    """ProductName / FileDescription from the exe's version resource."""
    try:
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(exe, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(exe, 0, size, buf):
            return None
        ptr, ln = ctypes.c_void_p(), ctypes.c_uint()
        if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) \
                or ln.value < 4:
            langs = [(0x0409, 0x04B0)]
        else:
            arr = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort * 2)).contents
            langs = [(arr[0], arr[1]), (0x0409, 0x04B0)]
        for field in ("ProductName", "FileDescription"):
            for lang, cp in langs:
                q = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\{field}"
                if ver.VerQueryValueW(buf, q, ctypes.byref(ptr), ctypes.byref(ln)) and ln.value > 1:
                    s = ctypes.wstring_at(ptr.value, ln.value - 1).strip()
                    if 2 < len(s) < 60 and not _GENERIC_PRODUCT.search(s):
                        return s
    except Exception:
        pass
    return None


if __name__ == "__main__":
    import sys
    import time
    t = time.time()
    deep = "--deep" in sys.argv
    res = scan_all(deep=deep, progress=lambda m: None)
    for g in sorted(res, key=lambda g: (g["source"], g["name"].lower())):
        print(f"[{g['source']:7}] {g['name']}\n           {g.get('exe') or g.get('launch_uri')}")
    print(f"\n{len(res)} games in {time.time() - t:.1f}s")
