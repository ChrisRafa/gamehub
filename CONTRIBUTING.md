# Contributing to GameHub

Thanks for helping! Bug reports, ideas and pull requests are all welcome.

## Reporting bugs

Use **Report a problem** at the bottom of GameHub's sidebar: it opens a GitHub issue with your
version and log already filled in. You can also [open an issue](https://github.com/ChrisRafa/gamehub/issues/new/choose)
directly.

## Development setup

Requirements: Windows 10/11, Python 3.12 or newer.

```powershell
git clone https://github.com/ChrisRafa/gamehub.git
cd gamehub
python -m pip install -r requirements-dev.txt
pythonw launcher.py          # run the app from source
```

## Before you open a pull request

```powershell
python -m ruff check .       # lint
python -m pytest             # tests (they never touch your real library or the network)
```

Both also run automatically on GitHub for every push and pull request.

- Keep changes focused: one fix or feature per pull request.
- Add a test for bug fixes where you can (see `tests/`).
- Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
- UI changes: include a screenshot.

## Project layout

See the **Files** table in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## Making a release

1. Bump `VERSION` in `launcher.py`, `install.py`, `packaging/build.py`, `pyproject.toml` and
   `AppVersion` in `packaging/GameHub.iss`; update the setup file name in `packaging/README.md` and
   `packaging/How to install.txt`. `tests/test_release.py` checks they all match.
2. Move the **Unreleased** notes in `CHANGELOG.md` under the new version.
3. `python packaging\build.py` → `dist\GameHub-Setup-vX.Y.Z.exe`.
4. Tag `vX.Y.Z` and create a GitHub release with the setup file and the changelog section.
