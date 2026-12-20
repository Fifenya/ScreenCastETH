# -*- coding: utf-8 -*-
"""Сборка ScreenCastETH в .exe (PyInstaller).

    python build.py              # оба приложения
    python build.py --only server   # только Server (или: client)
    python build.py --onedir     # папка вместо одного файла (быстрее старт)
    python build.py --clean      # удалить build/, dist/ и временные файлы

Результат в dist/:
    ScreenCastETH-Server.exe  — для Asus FX80 (основной ПК, источник экрана)
    ScreenCastETH-Client.exe  — для HP ProBook 530 (второй монитор)
Собирать нужно на Windows; для Windows 8.1 используйте Python 3.9–3.12
(3.13+ требует Windows 10).
"""

import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from screencasteth import APP_NAME, __version__  # noqa: E402

BUILD_DIR = os.path.join(ROOT, "build")
DIST_DIR = os.path.join(ROOT, "dist")
ICON_PATH = os.path.join(BUILD_DIR, "app_icon.ico")
VERSION_FILE = os.path.join(BUILD_DIR, "version_info.txt")


def make_icon():
    """Нарисовать иконку тем же кодом, что и приложение, и сохранить как .ico."""
    from PIL import Image
    from screencasteth import icons

    os.makedirs(BUILD_DIR, exist_ok=True)
    img = Image.new("RGBA", (icons.SIZE, icons.SIZE), (0, 0, 0, 0))
    icons._draw(img)
    img.save(ICON_PATH, sizes=[(16, 16), (32, 32), (48, 48), (64, 64),
                               (128, 128), (256, 256)])
    return ICON_PATH


def make_version_file():
    """Ресурс версии для свойств .exe (Windows)."""
    parts = [int(p) for p in (__version__.split(".") + ["0", "0", "0"])[:4]]
    tup = tuple(parts)
    text = u"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=%(t)s, prodvers=%(t)s, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable(u'040904B0', [
      StringStruct(u'CompanyName', u''),
      StringStruct(u'FileDescription', u'%(n)s - second monitor over Ethernet'),
      StringStruct(u'FileVersion', u'%(v)s'),
      StringStruct(u'InternalName', u'%(n)s'),
      StringStruct(u'OriginalFilename', u'%(n)s.exe'),
      StringStruct(u'ProductName', u'%(n)s'),
      StringStruct(u'ProductVersion', u'%(v)s')])]),
    VarFileInfo([VarStruct(u'Translation', [1033, 1200])])
  ]
)
""" % {"t": tup, "n": APP_NAME, "v": __version__}
    os.makedirs(BUILD_DIR, exist_ok=True)
    with open(VERSION_FILE, "w", encoding="utf-8") as f:
        f.write(text)
    return VERSION_FILE


APPS = {
    "server": ("ScreenCastETH-Server", "run_server.py"),
    "client": ("ScreenCastETH-Client", "run_client.py"),
}


def run_pyinstaller(name, script, onedir, icon, version):
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--name", name,
        "--distpath", DIST_DIR,
        "--workpath", os.path.join(BUILD_DIR, name),
        "--specpath", BUILD_DIR,
        "--onedir" if onedir else "--onefile",
        "--windowed",
        "--icon", icon,
        # модули импортируются лениво внутри функций — подстрахуемся
        "--hidden-import", "PIL.ImageTk",
        "--hidden-import", "PIL.ImageDraw",
        "--hidden-import", "tkinter.colorchooser",
        "--hidden-import", "tkinter.messagebox",
        "--exclude-module", "numpy",
        "--exclude-module", "matplotlib",
        "--exclude-module", "pytest",
    ]
    if sys.platform.startswith("win"):
        cmd += ["--version-file", version]
    cmd.append(os.path.join(ROOT, script))
    print(u">>> " + u" ".join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)


def clean():
    for p in (BUILD_DIR, DIST_DIR):
        shutil.rmtree(p, ignore_errors=True)
    for f in os.listdir(ROOT):
        if f.endswith(".spec"):
            os.remove(os.path.join(ROOT, f))
    print("Очищено.")


def main():
    for stream in (sys.stdout, sys.stderr):  # кириллица в консоли CI (cp1252)
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Сборка ScreenCastETH (PyInstaller)")
    ap.add_argument("--only", choices=sorted(APPS),
                    help="собрать только одно приложение")
    ap.add_argument("--onedir", action="store_true",
                    help="собрать папкой, а не одним .exe")
    ap.add_argument("--clean", action="store_true",
                    help="удалить результаты сборки и выйти")
    args = ap.parse_args()

    if args.clean:
        clean()
        return 0

    if not sys.platform.startswith("win"):
        print("ВНИМАНИЕ: сборка не на Windows даст не-Windows бинарник; "
              "целевой .exe нужно собирать на Windows.", file=sys.stderr)

    try:
        import PyInstaller  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        print("Установите зависимости: pip install -r requirements-build.txt",
              file=sys.stderr)
        return 1

    icon = make_icon()
    version = make_version_file()
    for role in ([args.only] if args.only else ["server", "client"]):
        name, script = APPS[role]
        run_pyinstaller(name, script, args.onedir, icon, version)

    print("\nГотово. Результат в: " + DIST_DIR)
    for item in sorted(os.listdir(DIST_DIR)):
        print("  " + item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
