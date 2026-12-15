# Security policy

## Supported versions

Only the [latest release](https://github.com/ChrisRafa/gamehub/releases/latest) gets fixes.

## Reporting a vulnerability

Please **don't** open a public issue for security problems. Use GitHub's
[private vulnerability reporting](https://github.com/ChrisRafa/gamehub/security/advisories/new) instead.
You should get an answer within a week.

## How GameHub handles your data

- Your library and settings stay in `%APPDATA%\GameLauncher` on your PC.
- The UI talks to the app in-process (`gl://` scheme). The fallback browser mode listens on
  `127.0.0.1` only and every request needs a random per-session token.
- Online requests: game artwork and VR info from the Steam store and Microsoft Store (only game names
  or store IDs are sent), and SteamGridDB if you add your own API key. The key is stored locally and is
  never sent to the UI or anywhere except SteamGridDB.
- **Report a problem** sends nothing by itself: it opens a GitHub page in your browser that you review
  and submit yourself. Your Windows user name is removed from the included log.
