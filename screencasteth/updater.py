# -*- coding: utf-8 -*-
"""Самообновление ScreenCastETH через GitHub Releases.

Схема: проверяем последний релиз -> если версия новее, скачиваем .exe с тем же
именем, что и у запущенного файла, сверяем размер и SHA-256 -> переименовываем
работающий .exe в .old (Windows это позволяет), ставим новый на его место и
запускаем его заново. Файл .old удаляется при следующем старте.

Только стандартная библиотека. Замена файла работает лишь в собранной
Windows-версии (PyInstaller); из исходников доступна только проверка.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request

from . import APP_NAME, __version__

REPO = "Fifenya/ScreenCastETH"
API_URL = "https://api.github.com/repos/%s/releases/latest"
USER_AGENT = "%s-updater/%s" % (APP_NAME, __version__)


class UpdateError(Exception):
    pass


class UpdateInfo(object):
    def __init__(self, version, tag, url, size, sha256, notes, page):
        self.version = version
        self.tag = tag
        self.url = url
        self.size = size
        self.sha256 = sha256
        self.notes = notes
        self.page = page


def parse_version(text):
    nums = [int(n) for n in re.findall(r"\d+", str(text))[:4]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def can_self_update():
    return is_frozen() and sys.platform.startswith("win")


def exe_path():
    return os.path.abspath(sys.executable)


def asset_name():
    """Имя файла в релизе = имя запущенного .exe (GUI или CLI)."""
    if is_frozen():
        return os.path.basename(exe_path())
    return APP_NAME + "-Server.exe"


def _open(url, timeout):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(timeout=10, current=None, api_url=None, name=None):
    """Вернуть UpdateInfo, если вышла более новая версия, иначе None."""
    current = current or __version__
    api_url = api_url or (API_URL % REPO)
    name = (name or asset_name()).lower()
    try:
        with _open(api_url, timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise UpdateError(u"Не удалось получить список релизов: %s" % e)

    tag = data.get("tag_name") or ""
    if parse_version(tag) <= parse_version(current):
        return None
    for a in data.get("assets", []):
        if (a.get("name") or "").lower() == name:
            digest = a.get("digest") or ""
            sha = digest.split(":", 1)[1].lower() if digest.startswith(
                "sha256:") else ""
            return UpdateInfo(tag.lstrip("vV"), tag,
                              a["browser_download_url"], int(a.get("size", 0)),
                              sha, data.get("body") or "",
                              data.get("html_url") or "")
    raise UpdateError(u"В релизе %s нет файла %s" % (tag, name))


def download(info, dest, progress=None, timeout=30):
    """Скачать и проверить файл обновления в dest. progress(done, total)."""
    part = dest + ".part"
    h = hashlib.sha256()
    done = 0
    try:
        with _open(info.url, timeout) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.size or 0)
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if info.size and done != info.size:
            raise UpdateError(u"Файл скачан не полностью (%d из %d байт)" %
                              (done, info.size))
        if info.sha256 and h.hexdigest() != info.sha256:
            raise UpdateError(u"Контрольная сумма не совпала — файл повреждён")
        with open(part, "rb") as f:
            if f.read(2) != b"MZ":
                raise UpdateError(u"Скачанный файл не является .exe")
        os.replace(part, dest)
    except UpdateError:
        _rm(part)
        raise
    except Exception as e:
        _rm(part)
        raise UpdateError(u"Ошибка загрузки: %s" % e)
    return dest


def _rm(path):
    try:
        os.remove(path)
    except OSError:
        pass


def cleanup_old():
    """Удалить остатки прошлого обновления (вызывать при старте)."""
    if is_frozen():
        for suffix in (".old", ".new", ".new.part"):
            _rm(exe_path() + suffix)


def download_target():
    return exe_path() + ".new"


def apply_and_restart(new_file, args=None, restart=True):
    """Подменить запущенный .exe новым и стартовать его. После вызова
    приложение должно завершиться."""
    if not can_self_update():
        raise UpdateError(u"Автозамена работает только в собранной "
                          u"Windows-версии (.exe)")
    exe = exe_path()
    old = exe + ".old"
    _rm(old)
    try:
        os.replace(exe, old)          # запущенный exe переименовать можно
    except OSError as e:
        raise UpdateError(u"Нет прав на замену файла (%s). Поместите программу "
                          u"в папку, доступную для записи." % e)
    try:
        os.replace(new_file, exe)
    except OSError as e:
        os.replace(old, exe)          # откат
        raise UpdateError(u"Не удалось установить обновление: %s" % e)

    if not restart:
        return
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"   # onefile: свежая распаковка
    flags = 0x00000008 | 0x00000200              # DETACHED | NEW_PROCESS_GROUP
    subprocess.Popen([exe] + list(args if args is not None else sys.argv[1:]),
                     env=env, close_fds=True, creationflags=flags,
                     cwd=os.path.dirname(exe))
