"""Builds the GameHub setup wizard you can share:  dist\\GameHub-Setup-v1.2.0.exe

    python packaging\\build.py

Needs (one-time):  pip install pyinstaller PySide6-Essentials PySide6-WebEngine
                   and Inno Setup 6 (https://jrsoftware.org/isdl.php, or: winget install JRSoftware.InnoSetup)

Steps: app icon -> PyInstaller bundle (Python + Qt included, so friends don't need Python)
       -> Inno Setup wizard -> copies the instructions next to it in dist\\.
"""

import glob
import os
import shutil
import subprocess
import sys

PKG = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PKG)
BUILD = os.path.join(ROOT, "build")
DIST = os.path.join(ROOT, "dist")
VERSION = "1.2.0"
sys.path.insert(0, ROOT)

import appicon  # noqa: E402

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0), prodvers=({v}, 0), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'GameHub'),
      StringStruct('FileDescription', 'GameHub'),
      StringStruct('FileVersion', '{s}'),
      StringStruct('InternalName', 'GameHub'),
      StringStruct('OriginalFilename', 'GameHub.exe'),
      StringStruct('ProductName', 'GameHub'),
      StringStruct('ProductVersion', '{s}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""


def find_iscc():
    for p in [shutil.which("ISCC"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Programs\Inno Setup 6\ISCC.exe"),
              os.path.join(os.environ.get("ProgramFiles(x86)", ""), r"Inno Setup 6\ISCC.exe"),
              os.path.join(os.environ.get("ProgramFiles", ""), r"Inno Setup 6\ISCC.exe")]:
        if p and os.path.isfile(p):
            return p
    sys.exit("Inno Setup 6 not found. Install it with:  winget install JRSoftware.InnoSetup")


def step(msg):
    print(f"\n=== {msg}", flush=True)


def main():
    iscc = find_iscc()
    for d in (BUILD, DIST):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)

    step("App icon")
    ico = os.path.join(BUILD, "app.ico")
    appicon.write_ico(ico, appicon.DEFAULT)
    ver = os.path.join(BUILD, "version.txt")
    with open(ver, "w", encoding="utf-8") as f:
        f.write(VERSION_INFO.format(v=", ".join(VERSION.split(".")), s=VERSION))

    step("Bundling the app with PyInstaller (takes a few minutes)")
    data = [(os.path.join(ROOT, "ui"), "ui"), (os.path.join(ROOT, "icon.png"), "."),
            (os.path.join(ROOT, "icon_classic.png"), "."), (os.path.join(ROOT, "icon_gamehub.png"), "."),
            (os.path.join(ROOT, "CHANGELOG.md"), ".")]  # the in-app "What's new" window reads it
    cmd = [sys.executable, "-m", "PyInstaller", os.path.join(ROOT, "launcher.py"),
           "--name", "GameHub", "--windowed", "--noconfirm", "--clean", "--log-level", "WARN",
           "--icon", ico, "--version-file", ver,
           "--distpath", os.path.join(BUILD, "dist"), "--workpath", os.path.join(BUILD, "work"),
           "--specpath", BUILD,
           "--exclude-module", "tkinter", "--exclude-module", "unittest", "--exclude-module", "pydoc"]
    for src, dst in data:
        cmd += ["--add-data", f"{src}{os.pathsep}{dst}"]
    subprocess.run(cmd, check=True, cwd=ROOT)
    exe = os.path.join(BUILD, "dist", "GameHub", "GameHub.exe")
    if not os.path.isfile(exe):
        sys.exit("PyInstaller did not produce GameHub.exe")

    step("Removing parts of Qt the app doesn't use")
    qt = os.path.join(BUILD, "dist", "GameHub", "_internal", "PySide6")
    saved = 0
    junk = glob.glob(os.path.join(qt, "resources", "qtwebengine_devtools_resources*.pak"))  # web dev tools
    junk += [os.path.join(qt, "qml")]                                     # Qt Quick / QML: not used
    junk += glob.glob(os.path.join(qt, "translations", "*.qm"))          # Qt's own UI translations
    for p in junk:
        if os.path.isdir(p):
            saved += sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(p) for f in fs)
            shutil.rmtree(p)
        elif os.path.isfile(p):
            saved += os.path.getsize(p)
            os.remove(p)
    print(f"  removed {saved / 1024 / 1024:.0f} MB")

    step("Making the setup wizard with Inno Setup")
    subprocess.run([iscc, "/Q", os.path.join(PKG, "GameHub.iss")], check=True)

    step("Adding the instructions")
    for name in ("How to install.txt", "AI-DISCLAIMER.txt"):
        shutil.copy2(os.path.join(PKG, name), os.path.join(DIST, name))
    # README.md shows the logo from ../ui/ in the repository; next to the setup file it sits beside it
    with open(os.path.join(PKG, "README.md"), encoding="utf-8") as f:
        readme = f.read().replace('src="../ui/logo.png"', 'src="logo.png"')
    with open(os.path.join(DIST, "README.md"), "w", encoding="utf-8", newline="") as f:
        f.write(readme)
    shutil.copy2(os.path.join(ROOT, "ui", "logo.png"), os.path.join(DIST, "logo.png"))  # shown by README.md

    setup = glob.glob(os.path.join(DIST, "GameHub-Setup-*.exe"))[0]
    print(f"\nDone:\n  {setup}  ({os.path.getsize(setup) / 1024 / 1024:.0f} MB)")
    for name in ("How to install.txt", "README.md", "AI-DISCLAIMER.txt", "logo.png"):
        print(f"  {os.path.join(DIST, name)}")


if __name__ == "__main__":
    main()
