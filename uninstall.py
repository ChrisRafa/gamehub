"""Uninstaller for GameHub (run from Settings > Apps > Installed apps).

Removes the shortcuts, the Installed-apps entry and the program folder.
Your game library in %APPDATA%\\GameLauncher is kept unless you choose to delete it.
"""

import ctypes
import os
import shutil
import subprocess
import winreg

APP_NAME = "GameHub"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\GameLauncher"
INSTALL_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(os.environ.get("APPDATA", ""), "GameLauncher")

MB_YESNO, MB_ICONQUESTION, MB_ICONINFO, IDYES = 0x4, 0x20, 0x40, 6


def box(text, flags):
    return ctypes.windll.user32.MessageBoxW(None, text, f"Uninstall {APP_NAME}", flags)


def known_folder(name):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{name}')"],
                       capture_output=True, text=True, creationflags=0x08000000)
    return r.stdout.strip()


def main():
    if box(f"Remove {APP_NAME} from this PC?\n\nYour games are not affected.", MB_YESNO | MB_ICONQUESTION) != IDYES:
        return
    for folder in ("Programs", "Desktop"):
        for name in (APP_NAME, "Game Launcher"):  # also the name before 1.0
            lnk = os.path.join(known_folder(folder), name + ".lnk")
            if os.path.isfile(lnk):
                os.remove(lnk)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass
    try:  # "Open when Windows starts"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, APP_NAME)
    except OSError:
        pass
    if os.path.isdir(DATA_DIR) and box("Also delete your saved library (favorites, renames, playtime)?",
                                       MB_YESNO | MB_ICONQUESTION) == IDYES:
        shutil.rmtree(DATA_DIR, ignore_errors=True)
    # This script lives inside the folder, so delete it from a separate process after we exit.
    if os.path.basename(INSTALL_DIR) in (APP_NAME, "Game Launcher"):
        subprocess.Popen(f'cmd /c timeout /t 2 /nobreak >nul & rmdir /s /q "{INSTALL_DIR}"',
                         creationflags=0x08000000, close_fds=True)
    box(f"{APP_NAME} was uninstalled.", MB_ICONINFO)


if __name__ == "__main__":
    main()
