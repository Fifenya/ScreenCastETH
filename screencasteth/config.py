# -*- coding: utf-8 -*-
"""Хранение настроек приложения (JSON в %APPDATA%/ScreenCastETH на Windows,
в ~/.config/screencasteth на других ОС — для разработки/тестов)."""

import json
import os
import sys
import threading

APP_DIR_NAME = "ScreenCastETH"

DEFAULTS = {
    # --- Параметры подключения ---
    "host": "0.0.0.0",          # адрес, на котором сервер ждёт HP 530
    "port": 51234,              # TCP-порт (одинаковый порт можно менять)
    "client_host": "",          # IP сервера (Asus FX80) для клиента
    "auto_connect": False,      # клиент подключается автоматически при старте
    "start_role": "",           # "" | "server" | "client" — что запускать сразу

    # --- Захват / трансляция (сервер) ---
    "monitor_index": 1,         # 1-based индекс монитора для захвата
    "capture_all": False,       # транслировать все экраны склейкой
    "fps": 15,                  # целевая частота кадров
    "quality": 70,              # качество JPEG 10..95
    "scale": 1.0,               # масштаб передаваемого изображения (0.25..1.0)
    "send_cursor": True,        # рисовать курсор на кадрах (best effort)

    # --- Дизайн (клиент + интерфейс) ---
    "fit_mode": "fit",          # fit (letterbox) | fill (без полей, обрезка) | stretch
    "background": "#000000",    # цвет фоновой области при letterbox
    "fullscreen": True,         # показывать на весь экран HP
    "hide_mouse": True,         # прятать мышь в полноэкранном окне
    "theme": "dark",            # dark | light
    "accent": "#7c6fe6",        # цвет акцента интерфейса
    "ui_scale": 1.0,            # визуальный масштаб интерфейса приложения
                                # (НЕ влияет на системный масштаб Windows)

    # --- Прочее ---
    "show_fps_overlay": True,   # счётчик FPS в углу окна клиента
    "last_test_target": "",     # хост последнего теста подключения
    "auto_update": True,        # проверять обновления при запуске
}

_lock = threading.Lock()
_profile = ""   # "" | "server" | "client" — у каждой роли свой файл настроек


def set_profile(role):
    """Раздельные настройки для Server/Client (удобно, если оба на одном ПК)."""
    global _profile
    _profile = role or ""


def config_dir():
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_DIR_NAME)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config")
    return os.path.join(base, "screencasteth")


def config_path():
    name = "settings-%s.json" % _profile if _profile else "settings.json"
    return os.path.join(config_dir(), name)


def load():
    """Загрузить настройки; недостающие ключи дополнить значениями по умолчанию."""
    with _lock:
        cfg = dict(DEFAULTS)
        try:
            with open(config_path(), "r", encoding="utf-8") as f:
                user = json.load(f)
            if isinstance(user, dict):
                for k, v in user.items():
                    if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
                        cfg[k] = v
                    elif k in DEFAULTS:
                        try:  # мягкая конвертация чисел/строк
                            d = DEFAULTS[k]
                            if isinstance(d, bool):
                                cfg[k] = bool(v)
                            elif isinstance(d, int):
                                cfg[k] = int(v)
                            elif isinstance(d, float):
                                cfg[k] = float(v)
                            else:
                                cfg[k] = str(v)
                        except (TypeError, ValueError):
                            pass
        except (OSError, ValueError):
            pass
        if str(cfg.get("accent", "")).lower() == "#2e86de":
            cfg["accent"] = DEFAULTS["accent"]   # прежний синий -> новый мягкий
        return cfg


def save(cfg):
    """Сохранить настройки атомарно (запись во временный файл + replace)."""
    with _lock:
        os.makedirs(config_dir(), exist_ok=True)
        tmp = config_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, config_path())


def clamp_cfg(cfg):
    """Привести значения к допустимым диапазонам."""
    cfg["port"] = max(1024, min(65535, int(cfg["port"])))
    cfg["fps"] = max(1, min(60, int(cfg["fps"])))
    cfg["quality"] = max(10, min(95, int(cfg["quality"])))
    cfg["scale"] = max(0.25, min(1.0, float(cfg["scale"])))
    cfg["ui_scale"] = max(0.75, min(2.0, float(cfg["ui_scale"])))
    cfg["monitor_index"] = max(1, int(cfg["monitor_index"]))
    if cfg["fit_mode"] not in ("fit", "fill", "stretch"):
        cfg["fit_mode"] = "fit"
    if cfg["theme"] not in ("dark", "light"):
        cfg["theme"] = "dark"
    return cfg
