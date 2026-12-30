"""Builds dist/IcarusServerManager.exe, one file that needs no Python.

    python build_exe.py            run the quick tests, then build
    python build_exe.py --no-test  build only
    python build_exe.py --admin    make the exe ask for administrator rights

PyInstaller is installed into a private .build-venv folder, so nothing changes
in your own Python.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".build-venv"
NAME = "IcarusServerManager"


def run(*cmd) -> None:
    subprocess.run([str(c) for c in cmd], cwd=ROOT, check=True)


def version_file(version: str) -> Path:
    numbers = tuple([*map(int, re.findall(r"\d+", version)), 0, 0, 0, 0][:4])
    strings = {"FileDescription": "Icarus Server Manager", "ProductName": "Icarus Server Manager",
               "FileVersion": version, "ProductVersion": version, "OriginalFilename": f"{NAME}.exe"}
    rows = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    out = ROOT / "build" / "version.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}), kids=["
                   f"StringFileInfo([StringTable('040904B0', [{rows}])]), "
                   f"VarFileInfo([VarStruct('Translation', [1033, 1200])])])", encoding="utf-8")
    return out


def main() -> int:
    p = argparse.ArgumentParser(description="Build the Icarus Server Manager exe.")
    p.add_argument("--no-test", action="store_true", help="skip the tests")
    p.add_argument("--admin", action="store_true", help="the exe asks for administrator rights when it starts")
    args = p.parse_args()
    if sys.platform != "win32" or sys.version_info < (3, 10):
        print("This needs Windows and Python 3.10 or newer.")
        return 1

    if not args.no_test:
        print("Testing...")
        run(sys.executable, "-m", "unittest", "tests.test_core")
    python = VENV / "Scripts" / "python.exe"
    if not python.exists():
        print("Preparing the build environment (first time only)...")
        venv.create(VENV, with_pip=True)
    run(python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "pyinstaller>=6.11,<7")
    if not (ROOT / "assets" / "icon.ico").exists():
        run(sys.executable, "tools/make_icon.py")

    print("Building...")
    sys.path.insert(0, str(ROOT))
    from icarus_manager import __version__
    run(python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed", "--log-level", "WARN",
        "--name", NAME, "--icon", ROOT / "assets" / "icon.ico", "--add-data", f"{ROOT / 'assets' / 'icon.ico'};assets",
        "--version-file", version_file(__version__), "--specpath", ROOT / "build",
        *(["--uac-admin"] if args.admin else []), "launcher.py")
    exe = ROOT / "dist" / f"{NAME}.exe"
    print(f"\nDone: {exe} ({exe.stat().st_size / 1048576:.1f} MB)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as e:
        print(f"\nThe build stopped: {Path(e.cmd[0]).name} failed with code {e.returncode}.")
        sys.exit(1)
