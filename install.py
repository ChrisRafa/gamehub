"""Installs GameHub as a regular Windows app (per-user, no admin needed).

  * copies the app to  %LOCALAPPDATA%\\Programs\\GameHub
  * creates a Start Menu shortcut (add --desktop for a Desktop one too)
  * registers it in Settings > Apps > Installed apps, with a working Uninstall button
  * makes sure Qt (PySide6 + Qt WebEngine) is installed for the app window

Run it again after changing the code to update the installed copy:  python install.py
Your library (%APPDATA%\\GameLauncher) is never touched by install/uninstall.
"""

import json
import os
import shutil
import subprocess
import sys
import winreg

import appicon

HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "GameHub"
OLD_NAME = "Game Launcher"  # the name before 1.0: its shortcuts and folder are replaced
VERSION = "1.2.0"
INSTALL_DIR = os.path.join(os.environ["LOCALAPPDATA"], "Programs", APP_NAME)
APP_FILES = ["launcher.py", "scanner.py", "library.py", "icons.py", "art.py", "sgdb.py", "appicon.py", "qtwin.py",
             "updater.py", "icon.png", "icon_classic.png", "icon_gamehub.png", "uninstall.py", "CHANGELOG.md", os.path.join("ui", "index.html"), os.path.join("ui", "logo.png")]
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\GameLauncher"


def pythonw():
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return exe if os.path.isfile(exe) else shutil.which("pythonw") or "pythonw.exe"


def make_shortcut(folder_id, target, args, icon):
    ps = (f"$p = Join-Path ([Environment]::GetFolderPath('{folder_id}')) '{APP_NAME}.lnk';"
          f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut($p);"
          f"$l.TargetPath = '{target}'; $l.Arguments = '{args}'; $l.WorkingDirectory = '{INSTALL_DIR}';"
          f"$l.IconLocation = '{icon},0'; $l.Description = 'Launch all your installed games'; $l.Save(); $p")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True)
    return (r.stdout or r.stderr).strip()


def register(pyw, icon):
    size_kb = 0
    for root, _d, files in os.walk(INSTALL_DIR):
        size_kb += sum(os.path.getsize(os.path.join(root, f)) for f in files) // 1024
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
        for name, val in [("DisplayName", APP_NAME), ("DisplayVersion", VERSION), ("Publisher", APP_NAME),
                          ("DisplayIcon", icon), ("InstallLocation", INSTALL_DIR),
                          ("UninstallString", f'"{pyw}" "{os.path.join(INSTALL_DIR, "uninstall.py")}"')]:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
        for name, val in [("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", max(size_kb, 1))]:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)


QT_PACKAGES = ["PySide6-Essentials", "PySide6-WebEngine"]


def ensure_qt():
    """The window uses Qt (PySide6 + Qt WebEngine). Install it for this user if it's missing."""
    probe = [sys.executable, "-c", "import PySide6.QtWebEngineWidgets"]
    if subprocess.run(probe, capture_output=True).returncode == 0:
        return True
    print("Installing Qt (PySide6, one-time download of a few hundred MB)…")
    subprocess.run([sys.executable, "-m", "pip", "install", "--user", "--disable-pip-version-check",
                    "--no-warn-script-location", *QT_PACKAGES])
    ok = subprocess.run(probe, capture_output=True).returncode == 0
    if not ok:
        print("Qt could not be installed: the app will open in a Chrome/Edge window instead.")
    return ok


def remove_old_name():
    """Drop the "Game Launcher" shortcuts / program folder of an install from before the rename."""
    had_desktop = False
    for folder_id in ("Programs", "Desktop"):
        r = subprocess.run(["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{folder_id}')"],
                           capture_output=True, text=True)
        lnk = os.path.join(r.stdout.strip(), OLD_NAME + ".lnk")
        if os.path.isfile(lnk):
            had_desktop |= folder_id == "Desktop"
            os.remove(lnk)
    old_dir = os.path.join(os.environ["LOCALAPPDATA"], "Programs", OLD_NAME)
    if os.path.isfile(os.path.join(old_dir, "launcher.py")):
        shutil.rmtree(old_dir, ignore_errors=True)
    return had_desktop


def main():
    had_desktop = remove_old_name()
    if "--no-qt" not in sys.argv:
        ensure_qt()
    for f in APP_FILES:
        dst = os.path.join(INSTALL_DIR, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(HERE, f), dst)
    data_dir = os.path.join(os.environ.get("APPDATA", ""), "GameLauncher")
    style = appicon.DEFAULT
    try:  # keep the icon the user picked in Settings
        with open(os.path.join(data_dir, "library.json"), encoding="utf-8") as f:
            style = json.load(f).get("settings", {}).get("app_icon", style)
    except (OSError, ValueError):
        pass
    if style not in appicon.ICONS:
        style = appicon.DEFAULT
    icon = os.path.join(INSTALL_DIR, f"launcher-{style}.ico")
    print(f"Building icon ({style})…")
    appicon.write_ico(icon, style)
    # refresh the in-app favicon too
    fav = os.path.join(data_dir, "favicon.png")
    os.makedirs(data_dir, exist_ok=True)
    appicon.write_png(fav, 128, style)
    pyw = pythonw()
    args = f'"{os.path.join(INSTALL_DIR, "launcher.py")}"'
    print("Installed to   ", INSTALL_DIR)
    print("Start Menu     ", make_shortcut("Programs", pyw, args, icon))
    if "--desktop" in sys.argv or had_desktop:
        print("Desktop        ", make_shortcut("Desktop", pyw, args, icon))
    register(pyw, icon)
    print("Registered in Settings > Apps > Installed apps")


if __name__ == "__main__":
    main()
