<p align="center"><img src="../ui/logo.png" alt="GameHub" width="320"></p>

# GameHub 1.1

> **⚠️ AI disclaimer:** GameHub was made with **heavy use of AI**. Most of the code, the design and the logo were generated with AI tools, then tested and adjusted by a person. It's a free hobby project: it may have bugs, and you use it at your own risk. See [AI disclaimer](#ai-disclaimer) below.

**All your PC games in one place.** GameHub finds the games installed on your PC, from every store, and lets you launch them from one good-looking library, with covers, play time, favorites and a VR library.

**Download:** `GameHub-Setup-v1.2.0.exe` (123 MB), for Windows 10 and 11 (64-bit).

## Features

- **Finds your games automatically** from Steam, Epic Games, Battle.net, GOG, Ubisoft Connect, EA app, Xbox / Microsoft Store, Amazon Games, itch.io, Rockstar, Riot, Minecraft, CurseForge, Roblox and Meta (Oculus). It also finds portable games in your game folders, and you can add any `.exe` yourself.
- **Covers and backgrounds** are downloaded for you. You can pick your own, or browse SteamGridDB's community art with one click.
- **Play time** imported from Steam, GOG Galaxy and itch.io, plus time for everything you launch from GameHub.
- **VR library**, favorites, groups, recently played, and search with Ctrl+K.
- **"New" badge** when a newly installed game is detected.
- **Tray icon** with your recent games, if you want it to stay running.
- **Updates itself:** when a new version is out, GameHub shows what's new and installs it with one click.
- **Report a problem** button: describe a bug and GameHub opens a ready-filled GitHub issue (or saves it as a file you can send).
- **Private:** your library stays on your PC. No account, no ads, no tracking.

## Install

1. Download **GameHub-Setup-v1.2.0.exe** and double-click it.
2. If Windows says **"Windows protected your PC"**, click **More info → Run anyway**. The app isn't code-signed, which is normal for small free apps.
3. Click **Next → Install → Finish**. No administrator rights are needed.
4. GameHub opens and scans your PC for games.

It's then in the Start menu as **GameHub**. To have it open when Windows starts, tick **Open GameHub when Windows starts** in the setup, or turn on **Settings → Open when Windows starts** (optionally **Start minimized to tray**).

**Requirements:** Windows 10 (1809 or newer) or Windows 11, 64-bit, about 500 MB of free disk space. Nothing else to install.

## Cracked / portable games

Games without a launcher are found by looking in your folders. To make sure they're found and filed under **Cracked**:

1. Open **Settings → Cracked games folder** and click **Create …\Cracked Games**, or **Choose location…**. You can also make a folder named `Cracked Games` yourself.
2. Put **each game in its own folder** inside it. If a game comes with an installer, install it into `Cracked Games\<Game name>`.
   ```
   Cracked Games\
   ├── Hollow Knight\
   │   └── hollow_knight.exe
   └── Subnautica\
       └── Subnautica.exe
   ```
3. Click **Scan PC**. They appear under **Library → Cracked**.

Any folder with "crack" in its name works. If the wrong `.exe` was picked, open the game → **Customize** and choose the right one.

## Update

GameHub tells you when a new version is available. Press **Update now**: it downloads the new
version, closes, removes the old program files, installs the new one and opens again. Your library,
play time and settings are kept, and the downloaded setup file is deleted afterwards. After the update,
a **What's new** window shows what changed.

You can also check yourself in **Settings › About › Check for updates**, or download the newest setup
file from the releases page and run it.

## Uninstall

**Settings → Apps → Installed apps → GameHub → Uninstall.** You'll be asked whether to also delete your library and settings. Your games are never touched.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Windows protected your PC" | Click **More info → Run anyway**. |
| Antivirus blocks or removes the setup | Some antivirus tools distrust new Python-made apps. Re-download from the original link and allow it, or add an exception for `%LOCALAPPDATA%\Programs\GameHub`. |
| A game is missing | **Settings → Folders to scan → Add folder…**, then **Scan PC**. Or click **Add game** and pick its `.exe`. |
| A cracked game is missing | Put it in its own folder inside **Cracked Games** (see above), then **Scan PC**. |
| Wrong or missing cover | Open the game → **Artwork** → paste an image link, pick a file, or use **Browse SteamGridDB**. |
| No Epic Games play time | Epic stores play time only online. Time for games you launch from GameHub is counted. |
| Blank or black window | Update your graphics driver and reopen the app. If it stays black, turn off **Settings → Anti-flicker graphics mode** and reopen GameHub. |
| The window flickers or flashes | Make sure **Settings → Anti-flicker graphics mode** is on (it is by default), then quit GameHub from the tray icon and open it again. |
| Something else is wrong | Click **Report a problem** (bottom of the sidebar, or right-click a game). See [Reporting bugs](#reporting-bugs). |

Your data lives in `%APPDATA%\GameLauncher` (`library.json`). Copy that folder to back it up.

## Reporting bugs

Found a bug, a game that isn't detected, or a game that won't launch?

1. In GameHub, click **Report a problem** at the bottom of the sidebar (or right-click a game → **Report a problem with this game**, or press Ctrl+K and type "report").
2. Pick the kind of problem, then write a short title and what happened.
3. Click **Send on GitHub**. Your browser opens a new issue with everything filled in. Check it and press **Submit new issue** (needs a free GitHub account).
   No GitHub account? Click **Save as file** instead and send the file to whoever gave you GameHub.

The report can include basic PC info (GameHub and Windows version, graphics mode, how many games were found per store) and the last lines of GameHub's log. Your Windows user name is replaced with `<user>`, and you can untick both before sending. Click **See exactly what's included** to read it first. Nothing is sent until you press Submit on GitHub.

## What's new

**1.2.0**
- **Automatic updates:** GameHub tells you when a new version is out and installs it with one click.
- **What's new** window after every update.
- Fixed: Steam games with a placeholder name such as `appid_674940` (like **Stick Fight: The Game**) now show their real name.
- Updating removes the old version's files first, so nothing unnecessary is left behind.

**1.1.2**
- Fixed: games installed with the **new Epic Games launcher** showed up under **Misc** instead of **Epic**.

**1.1.1**
- Fixed: games whose name contains "crack" (like **Crackdown**) were wrongly put in the **Cracked** group.

**1.1.0**
- New **Report a problem** page for sending bug reports.
- **Anti-flicker graphics mode** (on by default): stops the window flashing on some graphics cards, and switches back by itself if it doesn't work on your PC.
- Smoother start: the window appears fully drawn instead of flashing in.

**1.0.0**
- First release.

## Privacy

GameHub reads where your games are installed from the launchers' own files on your PC. It only goes online to download artwork and VR info from the Steam store and the Microsoft Store (only game names or store IDs are sent), and from SteamGridDB if you add your own API key. It also asks GitHub whether a newer GameHub version exists
(nothing about you or your games is sent; you can turn this off in Settings › About). You can turn off online covers in Settings.

## AI disclaimer

GameHub was made with **heavy use of AI**:

- Most of the code (the game scanner, the app window, the installer) was written with an AI coding assistant.
- The user interface design was created with AI.
- The GameHub logo and app icon were generated with AI.
- The instructions and texts were largely written with AI.

A person directed the project, tested it on a real PC and adjusted it, but it was not written or reviewed line by line by a professional developer. GameHub is provided **as is, with no warranty**. It only reads where your games are installed and never changes or deletes them, but you use it at your own risk.

---

Game names and artwork belong to their respective owners. GameHub is not affiliated with Valve, Epic Games, Blizzard, GOG, Ubisoft, EA, Microsoft, Amazon, itch.io, Rockstar, Riot, Mojang, CurseForge, Roblox or Meta. Built with Python and Qt (PySide6); see `THIRD-PARTY-NOTICES.txt` in the install folder.
