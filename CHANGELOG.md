# Changelog

All notable changes to GameHub are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.2.0] - 2026-12-19

### Added
- **Automatic updates.** GameHub checks for a new version by itself and shows what changed. Press
  **Update now** and it downloads the new version, closes, installs it and opens again. Your library,
  play time and settings are kept. You can turn the check off in **Settings › About**.
- **What's new** window that appears once after every update. Open it again any time from
  **Settings › About** or the search box (Ctrl+K).

### Fixed
- Steam games whose files only hold a placeholder name such as `appid_674940` (for example
  **Stick Fight: The Game**) now show their real name.

### Changed
- Updating now removes the old version's program files before installing the new one, and the
  downloaded setup file is deleted afterwards, so nothing unnecessary is left behind.
- New look for buttons, switches and checkboxes, with better spacing in settings boxes.
- Uninstalling only removes GameHub's own files, and only removes "Open when Windows starts" if it
  belongs to that copy.

## [1.1.2] - 2026-12-16

### Fixed
- Games installed with the **new Epic Games launcher** were listed under **Misc** instead of **Epic**.
  The new launcher installs per user and no longer writes the old ProgramData manifests; GameHub now
  also reads the games it registers with Windows, so they launch through Epic again.

## [1.1.1] - 2026-12-15

### Fixed
- Games whose name merely *contains* "crack" (for example **Crackdown**) were filed under **Cracked**.
  Only folders named with the word "crack", "cracked" or "cracks" count now.

### Added
- Automated test suite (scanner, library, API, SteamGridDB client, UI consistency, release checks)
  and GitHub Actions CI that runs lint and tests on every push.
- Issue templates, contributing guide, security policy and MIT license.

## [1.1.0] - 2026-12-15

### Added
- **Report a problem** page: describe a bug and GameHub opens a pre-filled GitHub issue, or saves the
  report as a file. Reachable from the sidebar, a game's right-click menu, Settings and Ctrl+K.
  Optional PC info and log lines, with the Windows user name hidden.
- **Anti-flicker graphics mode** (on by default): renders with OpenGL to stop window flashing on some
  graphics cards, with an automatic fallback to Direct3D if OpenGL fails to start.

### Fixed
- The window flashed and redrew in pieces while starting; it now appears fully drawn.
- Less flicker when switching between GameHub and a game.

## [1.0.0] - 2026-12-15

First public release.

### Added
- Detects games from Steam, Epic Games, Battle.net, GOG, Ubisoft Connect, EA app, Xbox / Microsoft
  Store, Amazon Games, itch.io, Rockstar, Riot, Minecraft, CurseForge, Roblox and Meta, plus portable
  and cracked games found in folders.
- "Cracked Games" folder support.
- Covers and backgrounds from Steam and the Microsoft Store, custom artwork, SteamGridDB picker.
- Play time imported from Steam, GOG Galaxy and itch.io, plus time tracked for games launched here.
- VR library, favorites, recently played, "New" badge, Ctrl+K search, hidden and removed games.
- Native Qt window with custom title bar, tray icon, optional start with Windows.
- Windows installer (Inno Setup).

[Unreleased]: https://github.com/ChrisRafa/gamehub/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/ChrisRafa/gamehub/compare/v1.1.2...v1.2.0
[1.1.2]: https://github.com/ChrisRafa/gamehub/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/ChrisRafa/gamehub/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/ChrisRafa/gamehub/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/ChrisRafa/gamehub/releases/tag/v1.0.0
