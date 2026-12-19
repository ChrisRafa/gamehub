<p align="center">
  <img src="ui/logo.png" alt="GameHub" width="260">
</p>

<h3 align="center">All your PC games in one place.</h3>

<p align="center">
  GameHub finds every game installed on your Windows PC, from every store, and launches them from one
  beautiful library: with covers, play time, favorites and a dedicated VR library.
</p>

<p align="center">
  <a href="https://github.com/ChrisRafa/gamehub/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/ChrisRafa/gamehub?style=flat-square&color=8b5cf6"></a>
  <a href="https://github.com/ChrisRafa/gamehub/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/ChrisRafa/gamehub/ci.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="https://github.com/ChrisRafa/gamehub/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/ChrisRafa/gamehub/total?style=flat-square&color=3b82f6"></a>
  <img alt="Windows 10 | 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4?style=flat-square&logo=windows11&logoColor=white">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=flat-square&logo=python&logoColor=white">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/github/license/ChrisRafa/gamehub?style=flat-square&color=22c55e"></a>
</p>

<p align="center">
  <a href="https://github.com/ChrisRafa/gamehub/releases/latest"><b>⬇️ Download for Windows</b></a>
  &nbsp;·&nbsp;
  <a href="#features">Features</a>
  &nbsp;·&nbsp;
  <a href="#installation">Install</a>
  &nbsp;·&nbsp;
  <a href="https://github.com/ChrisRafa/gamehub/issues/new/choose">Report a bug</a>
</p>

<p align="center">
  <img src="docs/screenshots/home.jpg" alt="GameHub home screen" width="900">
</p>

## Features

- 🔎 **Finds your games automatically.** Steam, Epic Games, Battle.net, GOG, Ubisoft Connect, EA app,
  Xbox / Microsoft Store, Amazon Games, itch.io, Rockstar, Riot, Minecraft, CurseForge, Roblox and
  Meta (Oculus), plus portable, repacked and cracked games found in your folders.
- 🖼️ **Beautiful covers.** Artwork is downloaded for you; pick your own or browse SteamGridDB's
  community art with one click.
- ⏱️ **Play time.** Imported from Steam, GOG Galaxy and itch.io, plus time tracked for everything
  you launch from GameHub.
- 🥽 **VR library.** VR games are detected and collected in their own library.
- ⭐ **Organize.** Favorites, recently played, groups, hide or remove games, and a **New** badge when
  a game is installed.
- ⌨️ **Fast.** Search everything with <kbd>Ctrl</kbd>+<kbd>K</kbd>; collapse the sidebar with
  <kbd>Ctrl</kbd>+<kbd>B</kbd>.
- 🧰 **Stays out of the way.** Tray icon with your recent games, optional start with Windows.
- 🔄 **Updates itself.** Shows what's new and installs new versions with one click; old files are
  removed so nothing is left behind.
- 🐞 **Built-in bug reporting.** *Report a problem* opens a pre-filled issue here, with your
  Windows user name removed.
- 🔒 **Private.** Your library stays on your PC. No account, no ads, no tracking.

<table>
  <tr>
    <td><img src="docs/screenshots/library.jpg" alt="Library"></td>
    <td><img src="docs/screenshots/game.jpg" alt="Game page"></td>
  </tr>
  <tr>
    <td align="center"><b>Library</b>, grouped by store</td>
    <td align="center"><b>Game page</b> with play time and customization</td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/screenshots/vr.jpg" alt="VR library"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><b>VR library</b></td>
  </tr>
</table>

## Installation

1. Download **`GameHub-Setup-vX.Y.Z.exe`** from the [latest release](https://github.com/ChrisRafa/gamehub/releases/latest).
2. Run it. If Windows shows *"Windows protected your PC"*, click **More info → Run anyway**
   (the installer isn't code-signed, which is normal for small free apps).
3. Click **Next → Install → Finish**. No administrator rights are needed.

GameHub scans your PC on first start. When a new version is released, GameHub offers to update itself
(your library and settings are kept). Full guide, including cracked / portable games and troubleshooting:
[packaging/README.md](packaging/README.md).

**Requirements:** Windows 10 (1809+) or Windows 11, 64-bit, ~500 MB disk space.

## Building from source

```powershell
git clone https://github.com/ChrisRafa/gamehub.git
cd gamehub
python -m pip install -r requirements-dev.txt   # Python 3.12+
pythonw launcher.py                              # run it
python -m pytest                                 # run the tests
python packaging\build.py                        # build the installer (needs Inno Setup 6)
```

See the [development guide](docs/DEVELOPMENT.md) for the architecture, tests and project layout.

## Contributing

Bug reports and pull requests are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md).
Security issues: see [SECURITY.md](SECURITY.md). Release history: [CHANGELOG.md](CHANGELOG.md).

## Privacy

GameHub reads where your games are installed from the launchers' own files on your PC. It only goes
online to download artwork and VR info from the Steam store and the Microsoft Store (only game names
or store IDs are sent), from SteamGridDB if you add your own API key, and asks GitHub whether a newer
GameHub version exists (nothing about you is sent). Online covers can be turned
off in Settings.

## AI disclaimer

GameHub was made with **heavy use of AI**: most of the code, the interface design, the logo and the
texts were generated with AI tools. A person directed the project, tested it on a real PC and adjusted
it, and it has an automated test suite, but it was not written or reviewed line by line by a
professional developer. It is provided **as is, with no warranty**. GameHub only reads where your
games are installed and never changes or deletes them.

## License

[MIT](LICENSE). Game names and artwork belong to their respective owners. GameHub is not affiliated
with Valve, Epic Games, Blizzard, GOG, Ubisoft, EA, Microsoft, Amazon, itch.io, Rockstar, Riot,
Mojang, CurseForge, Roblox or Meta. Built with Python and Qt (PySide6).
