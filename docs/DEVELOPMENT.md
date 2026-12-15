# Development guide

GameHub was formerly called "Game Launcher". Internal names such as the `%APPDATA%\GameLauncher` data
folder and the installer `AppId` were kept so existing libraries and installs keep working.

## Architecture

```
┌──────────────────────── GameHub process ────────────────────────┐
│  qtwin.py  (PySide6)                                             │
│   ├─ frameless window, custom title bar, tray, single instance   │
│   └─ Qt WebEngine page ── ui/index.html (HTML/CSS/JS)            │
│                 │  fetch("gl://app/api/...")                      │
│                 ▼                                                │
│  launcher.Router ─► Backend ─► library.py  (library.json, launch) │
│                         ├────► scanner.py  (find games)          │
│                         ├────► art.py      (covers, VR info)     │
│                         └────► sgdb.py     (SteamGridDB)         │
└──────────────────────────────────────────────────────────────────┘
```

- The UI is one HTML file. Its requests go through a private `gl://` URL scheme answered in-process by
  `launcher.Router`, so there is no web server and no open port.
- Without PySide6 (or with `--browser`), the same Router is served on `127.0.0.1` with a random token,
  shown in an Edge / Chrome / Brave `--app` window.
- Graphics: OpenGL by default ("Anti-flicker graphics mode"); if the app fails to start with OpenGL,
  the next start falls back to Direct3D 11 automatically (`pick_graphics()` in `qtwin.py`).

## Running

```powershell
python -m pip install -r requirements-dev.txt
pythonw launcher.py                 # run from source
python install.py [--desktop]       # install this copy for yourself (Start Menu, Installed apps)
python scanner.py                   # print detected games without the UI
```

`install.py` copies the app to `%LOCALAPPDATA%\Programs\GameHub`; run it again after changing code.

## Testing

```powershell
python -m ruff check .
python -m pytest
```

| Test file | Covers |
|---|---|
| `tests/test_scanner.py` | name cleanup, Steam VDF parsing, exe picking, game-folder detection, cracked detection |
| `tests/test_library.py` | storage, scan merging, remove / restore, real launch with play-time tracking |
| `tests/test_api.py` | the Router API: auth, settings whitelist, secrets never in state, bug reports |
| `tests/test_sgdb.py` | SteamGridDB client against a fake server |
| `tests/test_ui.py` | every button / menu item / icon / command in the UI is wired up |
| `tests/test_release.py` | version numbers and docs agree, license and changelog present |

Tests use a temporary data folder and have network access blocked, so they never touch your real
library or go online. CI (`.github/workflows/ci.yml`) runs lint, a JS syntax check and the tests on
Windows with Python 3.12 and 3.13.

## Building the installer

```powershell
python packaging\build.py           # needs PyInstaller and Inno Setup 6
```

Output: `dist\GameHub-Setup-vX.Y.Z.exe` plus the docs sent with it. `build\` and `dist\` are recreated
on every build. See [CONTRIBUTING.md](../CONTRIBUTING.md#making-a-release) for the release checklist.

## Bug reports from the app

"Report a problem" (`/api/report`, `bug_report()` in `launcher.py`) opens a pre-filled issue at
`ISSUES_URL`. The repository must be public with Issues and blank issues enabled. The Windows user
name and profile path are replaced before anything is shown or sent, and the URL is kept under
7000 characters by trimming the log.

## Files

| File | What it does |
|---|---|
| `launcher.py` | entry point and API (state, settings, launching, artwork, startup with Windows, bug reports) |
| `qtwin.py` | the Qt window: custom title bar, tray icon, graphics mode, single instance |
| `ui/index.html` | the whole interface |
| `scanner.py` | finds games |
| `library.py` | saved library, launching, play time |
| `art.py` | cover / hero / logo art from Steam's cache or store |
| `sgdb.py` | SteamGridDB artwork picker |
| `icons.py` | extracts `.exe` icons to PNG |
| `appicon.py` | app icon choices (`icon_gamehub.png`, `icon.png`, `icon_classic.png`) |
| `install.py` / `uninstall.py` | per-user install / uninstall of the source version |
| `packaging/` | installer build script, Inno Setup script, and the docs sent with the installer |
| `tools/` | developer helpers (UI script extraction for CI) |
| `tests/` | automated tests |

## Data

| What | Where |
|---|---|
| Library, settings, play time | `%APPDATA%\GameLauncher\library.json` |
| Downloaded art | `%APPDATA%\GameLauncher\art` |
| Log | `%APPDATA%\GameLauncher\log.txt` |
| Qt profile / caches | `%LOCALAPPDATA%\GameLauncher` |
