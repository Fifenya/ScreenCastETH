# -*- coding: utf-8 -*-
"""Генерация фирменной иконки ScreenCastETH (без внешних файлов).

Рисует PNG через Pillow при первом запуске и кэширует в каталоге настроек;
на Windows дополнительно конвертирует в .ico для панели задач/ALT-TAB.
Если Pillow недоступен — возвращает None, приложение работает со стандартной.
"""

import os

from . import config as cfg_mod

SIZE = 256


def _draw(img):
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    W, H = img.size
    m = int(W * 0.06)

    # скруглённый тёмный фон
    r = int(W * 0.18)
    d.rounded_rectangle([m, m, W - m, H - m], radius=r,
                        fill=(46, 43, 61, 255),
                        outline=(124, 111, 230, 255), width=max(2, W // 64))

    # левый экран (основной ПК)
    def screen(box, accent):
        x0, y0, x1, y1 = box
        d.rounded_rectangle(box, radius=max(2, W // 48),
                            fill=(34, 31, 48, 255), outline=accent,
                            width=max(2, W // 96))
        d.rectangle([x0 + W // 32, y1 - W // 24, x1 - W // 32,
                     y1 - W // 32], fill=tuple(accent) + (255,))

    w1 = int(W * 0.30)
    h1 = int(H * 0.24)
    cx = W // 2
    cy = int(H * 0.42)
    screen((cx - w1 - int(W * 0.06), cy - h1 // 2, cx - int(W * 0.06),
            cy + h1 // 2), (150, 138, 240))
    screen((cx + int(W * 0.06), cy - h1 // 2,
            cx + int(W * 0.06) + w1, cy + h1 // 2), (111, 207, 166))

    # стрелка-поток Ethernet между экранами
    ay = int(cy)
    ax0 = int(cx - W * 0.045)
    ax1 = int(cx + W * 0.045)
    aw = max(3, W // 40)
    d.line([(ax0, ay), (ax1 - aw * 2, ay)], fill=(232, 180, 92, 255), width=aw)
    d.polygon([(ax1, ay), (ax1 - aw * 3, ay - aw * 2),
               (ax1 - aw * 3, ay + aw * 2)], fill=(232, 180, 92, 255))

    # точки-пакеты на линии
    for i in range(3):
        px = ax0 + (ax1 - ax0) * (i + 1) // 4
        d.ellipse([px - aw // 2, ay - aw - 4, px + aw // 2, ay - 4],
                  fill=(232, 180, 92, 255))
    return img


def icon_paths():
    base = cfg_mod.config_dir()
    return (os.path.join(base, "app_icon_v2.png"),
            os.path.join(base, "app_icon_v2.ico"))


def ensure_icons():
    """Создать png/ico при отсутствии. Вернуть (png_path|None, ico_path|None)."""
    png, ico = icon_paths()
    if os.path.exists(png) and os.path.exists(ico):
        return png, ico
    try:
        from PIL import Image
    except ImportError:
        return None, None
    try:
        os.makedirs(cfg_mod.config_dir(), exist_ok=True)
        img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        _draw(img)
        img.save(png)
        try:
            img.save(ico, sizes=[(16, 16), (32, 32), (48, 48), (64, 64),
                                 (128, 128), (256, 256)])
        except Exception:
            ico = None
        return png, ico
    except Exception:
        return None, None


def apply_to_tk(root):
    """Установить иконку окна Tk. Возвращает True/False."""
    png, ico = ensure_icons()
    try:
        if ico and os.path.exists(ico):
            root.iconbitmap(ico)          # Windows
        elif png:
            from PIL import ImageTk
            root._scet_icon = ImageTk.PhotoImage(file=png)
            root.iconphoto(True, root._scet_icon)
        else:
            return False
        return True
    except Exception:
        # запасной вариант: PhotoImage из PNG работает и на Windows (Tk 8.6+)
        try:
            if png:
                from PIL import ImageTk
                root._scet_icon = ImageTk.PhotoImage(file=png)
                root.iconphoto(True, root._scet_icon)
                return True
        except Exception:
            pass
    return False
