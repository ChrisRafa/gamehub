# GameHub (developer notes)

Scans your PC for every installed game (Steam, Epic, Battle.net, GOG, Ubisoft, EA, Xbox / Microsoft Store, Amazon,
itch.io, Rockstar, Riot, Minecraft, Roblox, Meta, and portable, repacked and cracked games) and launches them from
one library with cover art. Formerly called "Game Launcher": internal names such as the `%APPDATA%\GameLauncher`
data folder were kept so existing libraries keep working.

The UI is HTML/CSS (`ui/index.html`) shown in a native Qt window (PySide6 + Qt WebEngine). Requests go through a
private `gl://` URL scheme answered in-process, so there is no web server. Without PySide6 (or with `--browser`) it
falls back to a local server on 127.0.0.1 and an Edge/Chrome/Brave `--app` window.

Needs Python 3 and `pip install PySide6 PySide6-WebEngine`.

**Run from source:** `pythonw launcher.py`

**Install this copy for yourself:** `python install.py` (add `--desktop` for a Desktop shortcut). It copies the app
to `%LOCALAPPDATA%\Programs\GameHub` and adds it to the Start Menu and Installed apps. Run it again after changing
the code.

**Build the installer for others:** `python packaging\build.py` (needs PyInstaller and Inno Setup 6). The result
goes to `dist\` (setup .exe plus the instructions to send with it). `build\` and `dist\` are recreated on every build.

**New version:** change `VERSION` in `launcher.py`, `install.py` and `packaging\build.py`, `AppVersion` in
`packaging\GameHub.iss`, and the version / file name in the texts under `packaging\`.

**Bug reports:** the "Report a problem" page (`/api/report`, `bug_report()` in `launcher.py`) opens a pre-filled
issue at `ISSUES_URL` (github.com/ChrisRafa/gamehub). The repository must be **public** with Issues turned on,
otherwise people get a 404. PC info and log lines have the Windows user name replaced before they are shown or sent.

## Files

| File | What it does |
|---|---|
| `launcher.py` | entry point and API (state, settings, launching, artwork, startup with Windows) |
| `qtwin.py` | the Qt window: custom title bar, tray icon, graphics mode, single instance |
| `ui/index.html` | the whole interface |
| `scanner.py` | finds games (`python scanner.py` prints them without the UI) |
| `library.py` | saved library, launching, play time |
| `art.py` | cover / hero / logo art from Steam's cache or store |
| `sgdb.py` | SteamGridDB artwork picker |
| `icons.py` | extracts `.exe` icons to PNG |
| `appicon.py` | app icon choices (`icon_gamehub.png`, `icon.png`, `icon_classic.png`) |
| `install.py` / `uninstall.py` | per-user install / uninstall of the source version |
| `packaging/` | installer build script, Inno Setup script, and the docs sent with the installer |

## Data

Library, settings and play time: `%APPDATA%\GameLauncher\library.json`. Downloaded art: `%APPDATA%\GameLauncher\art`.
Log: `%APPDATA%\GameLauncher\log.txt`.
