# -*- coding: utf-8 -*-
"""Захват экрана на Windows через GDI (BitBlt) — ctypes, без внешних зависимостей.

Важно: захват ведётся в нативном разрешении монитора. Приложение НЕ меняет
системный масштаб/DPI основного экрана (Asus FX80). Для корректного пиксельного
захвата процесс объявляет DPI-awareness через SetProcessDPIAware().

На не-Windows системах (разработка/тесты) используется скриншот через mss,
если он установлен.
"""

import sys
import threading

IS_WINDOWS = sys.platform.startswith("win")

_dpi_lock = threading.Lock()
_dpi_set = False


def enable_dpi_aware():
    """Объявить процесс DPI-aware (чтобы BitBlt возвращал реальные пиксели,
    а не виртуализованное изображение). Не меняет настройки Windows."""
    global _dpi_set
    if not IS_WINDOWS or _dpi_set:
        return
    with _dpi_lock:
        if _dpi_set:
            return
        try:
            import ctypes
            # Win 8.1+: Per-Monitor v2 предпочтителен, но для захвата
            # достаточно системной осведомлённости о DPI.
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)  # SYSTEM_DPI_AWARE
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
        _dpi_set = True


class MonitorInfo(object):
    def __init__(self, index, name, left, top, right, bottom):
        self.index = index          # 1-based
        self.name = name
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top

    def __str__(self):
        return u"№%d %s (%dx%d) @ (%d,%d)" % (
            self.index, self.name, self.width, self.height, self.left, self.top)


def list_monitors():
    """Вернуть список подключённых мониторов (нативные разрешения)."""
    if not IS_WINDOWS:
        return _list_monitors_fallback()
    enable_dpi_aware()
    import ctypes
    from ctypes import wintypes

    monitors = []
    user32 = ctypes.windll.user32

    EnumProcType = ctypes.WINFUNCTYPE(
        ctypes.c_bool, wintypes.HMONITOR, wintypes.HDC,
        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    GetMonitorInfoW = user32.GetMonitorInfoW
    MONITORINFOEX_TYPE = None

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", ctypes.c_wchar * 32),
        ]

    def _cb(hmon, hdc, lprc, lparam):
        info = MONITORINFOEX()
        info.cbSize = ctypes.sizeof(MONITORINFOEX)
        if GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(info)):
            monitors.append(MonitorInfo(
                len(monitors) + 1,
                info.szDevice.replace(u"\\\\.\\", u""),
                info.rcMonitor.left, info.rcMonitor.top,
                info.rcMonitor.right, info.rcMonitor.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, EnumProcType(_cb), 0)
    return monitors


def _list_monitors_fallback():
    try:
        import mss
        with mss.mss() as sct:
            out = []
            for i, mon in enumerate(sct.monitors[1:], start=1):
                out.append(MonitorInfo(
                    i, "display-%d" % i,
                    mon["left"], mon["top"],
                    mon["left"] + mon["width"], mon["top"] + mon["height"]))
            return out
    except Exception:
        return [MonitorInfo(1, "primary", 0, 0, 1920, 1080)]


class ScreenCapturer(object):
    """Захват одного прямоугольника экрана -> JPEG (bytes).

    mode='monitor' — конкретный монитор по индексу;
    mode='all'     — виртуальный стол (все мониторы склейкой).
    """

    def __init__(self, monitor_index=1, quality=70, scale=1.0, mode="monitor"):
        self.monitor_index = max(1, int(monitor_index))
        self.quality = int(quality)
        self.scale = float(scale)
        self.mode = mode
        self._last_size = (0, 0)
        self._sct = None

    # ---------- public ----------
    def capture_jpeg(self):
        """Вернуть (jpeg_bytes, src_w, src_h, out_w, out_h)."""
        img, w, h = self._grab()
        ow, oh = w, h
        if self.scale != 1.0 and self.scale > 0:
            ow = max(64, int(round(w * self.scale)))
            oh = max(64, int(round(h * self.scale)))
            img = img.resize((ow, oh))
        import io
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.quality, optimize=False,
                 progressive=False)
        self._last_size = (ow, oh)
        return buf.getvalue(), w, h, ow, oh

    @property
    def last_size(self):
        return self._last_size

    # ---------- implementation ----------
    def _grab(self):
        if not IS_WINDOWS:
            return self._grab_mss()
        return self._grab_gdi()

    def _grab_gdi(self):
        import ctypes
        from ctypes import wintypes
        from PIL import Image

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
        SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
        SRCCOPY = 0x00CC0020
        CAPTUREBLT = 0x40000000

        mons = list_monitors()
        if self.mode == "all" or not mons:
            x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
            y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
            w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
            h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
            if w <= 0 or h <= 0:  # fallback
                w = user32.GetSystemMetrics(0)
                h = user32.GetSystemMetrics(1)
                x = y = 0
        else:
            idx = min(self.monitor_index, len(mons)) - 1
            m = mons[idx]
            x, y, w, h = m.left, m.top, m.width, m.height

        hwnd = user32.GetDesktopWindow()
        hdc_screen = user32.GetDC(hwnd)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
        old = gdi32.SelectObject(hdc_mem, hbmp)
        try:
            ok = gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y,
                              SRCCOPY | CAPTUREBLT)
            if not ok:
                raise OSError("BitBlt failed: %d" % ctypes.GetLastError())

            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD),
                    ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD),
                ]

            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h          # top-down
            bmi.biPlanes = 1
            bmi.biBitCount = 24
            bmi.biCompression = 0      # BI_RGB
            row = ((w * 3 + 3) & ~3)
            buffer_len = row * h
            buffer = ctypes.create_string_buffer(buffer_len)
            got = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buffer,
                                  ctypes.byref(bmi), 0)  # DIB_RGB_COLORS
            if got == 0:
                raise OSError("GetDIBits failed")

            img = Image.frombuffer("RGB", (w, h), buffer.raw[:buffer_len],
                                   "raw", "BGRX", 0, 1)
            return img, w, h
        finally:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hwnd, hdc_screen)

    def _grab_mss(self):
        import mss
        from PIL import Image
        if self._sct is None:
            self._sct = mss.mss()
        sct = self._sct
        if self.mode == "all":
            region = sct.monitors[0]
        else:
            idx = min(self.monitor_index, len(sct.monitors) - 1)
            region = sct.monitors[idx]
        shot = sct.grab(region)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return img, img.width, img.height


def draw_cursor_on(img, x, y):
    """Best-effort: нарисовать простой указатель на кадре (Windows)."""
    if not IS_WINDOWS:
        return img
    try:
        from PIL import ImageDraw
        d = ImageDraw.Draw(img)
        pts = [(x, y), (x, y + 14), (x + 4, y + 10), (x + 9, y + 14),
               (x + 11, y + 12), (x + 6, y + 8), (x + 11, y + 8)]
        d.polygon(pts, fill=(255, 255, 255), outline=(0, 0, 0))
    except Exception:
        pass
    return img


def get_cursor_pos():
    if not IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        pt = POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
    except Exception:
        pass
    return None
