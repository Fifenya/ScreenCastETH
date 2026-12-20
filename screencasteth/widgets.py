# -*- coding: utf-8 -*-
"""Мягкие самодельные виджеты: кнопка-«таблетка», круг-индикатор состояния
и карточка статуса. Только Tkinter, без внешних зависимостей."""

import math
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont


def mix(a, b, t):
    """Смешать цвета a и b (hex). t=0 -> a, t=1 -> b."""
    try:
        pa = [int(a.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
        pb = [int(b.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
        return "#%02x%02x%02x" % tuple(
            int(round(x + (y - x) * t)) for x, y in zip(pa, pb))
    except Exception:
        return a


class PillButton(tk.Canvas):
    """Кнопка со скруглением на всю высоту. Понимает text/state/command."""

    def __init__(self, master, text="", command=None, fill="#7c6fe6",
                 fg="#ffffff", bg="#ffffff", font=("Segoe UI", 11),
                 height=46, minwidth=200, padx=30):
        tk.Canvas.__init__(self, master, height=height, width=minwidth,
                           bg=bg, highlightthickness=0, bd=0, cursor="hand2",
                           takefocus=1)
        self._text, self._cmd = text, command
        self._fill, self._fg, self._bgc = fill, fg, bg
        self._font = tkfont.Font(font=font)
        self._h, self._minw, self._padx = height, minwidth, padx
        self._state, self._hover, self._down, self._focus = (
            "normal", False, False, False)
        self._fit()
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False, down=False))
        self.bind("<ButtonPress-1>", lambda e: self._set(down=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda e: self._set(focus=True))
        self.bind("<FocusOut>", lambda e: self._set(focus=False))
        self.bind("<Return>", lambda e: self._invoke())
        self.bind("<space>", lambda e: self._invoke())
        self._draw()

    # --- поведение
    def _set(self, hover=None, down=None, focus=None):
        if hover is not None:
            self._hover = hover
        if down is not None:
            self._down = down
        if focus is not None:
            self._focus = focus
        self._draw()

    def _release(self, e):
        was = self._down
        self._set(down=False)
        if was and 0 <= e.x <= self.winfo_width() and \
                0 <= e.y <= self.winfo_height():
            self._invoke()

    def _invoke(self):
        if self._state != "disabled" and self._cmd:
            self._cmd()

    def _fit(self):
        w = max(self._minw, self._font.measure(self._text) + 2 * self._padx)
        tk.Canvas.configure(self, width=w)
        self._pw = w

    # --- рисование
    def _draw(self):
        tk.Canvas.delete(self, "all")
        w, h = self._pw, self._h
        fill = self._fill
        if self._state == "disabled":
            fill = mix(fill, self._bgc, 0.6)
        elif self._down:
            fill = mix(fill, "#000000", 0.14)
        elif self._hover:
            fill = mix(fill, "#ffffff", 0.14)
        m = 3 if self._focus else 1
        if self._focus:
            self._pill(1, 1, w - 1, h - 1, mix(fill, self._bgc, 0.55))
        self._pill(m + 2, m + 2, w - m - 2, h - m - 2, fill)
        fg = self._fg if self._state != "disabled" else mix(
            self._fg, fill, 0.35)
        tk.Canvas.create_text(self, w // 2, h // 2, text=self._text,
                              fill=fg, font=self._font)

    def _pill(self, x0, y0, x1, y1, color):
        r = (y1 - y0) / 2.0
        tk.Canvas.create_oval(self, x0, y0, x0 + 2 * r, y1, fill=color,
                              outline=color)
        tk.Canvas.create_oval(self, x1 - 2 * r, y0, x1, y1, fill=color,
                              outline=color)
        tk.Canvas.create_rectangle(self, x0 + r, y0, x1 - r, y1, fill=color,
                                   outline=color)

    # --- совместимость с ttk.Button
    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        redraw = False
        if "text" in kw:
            self._text = kw.pop("text")
            self._fit()
            redraw = True
        if "command" in kw:
            self._cmd = kw.pop("command")
        if "state" in kw:
            st = kw.pop("state")
            self._state = "disabled" if "disabled" in str(st) else "normal"
            self.configure_cursor()
            redraw = True
        for key, attr in (("fill", "_fill"), ("fg", "_fg")):
            if key in kw:
                setattr(self, attr, kw.pop(key))
                redraw = True
        if "bg" in kw:
            self._bgc = kw["bg"]
            redraw = True
        if kw:
            tk.Canvas.configure(self, **kw)
        if redraw:
            self._draw()

    config = configure

    def configure_cursor(self):
        tk.Canvas.configure(self, cursor="arrow" if self._state == "disabled"
                            else "hand2")

    def restyle(self, fill, fg, bg):
        self._fill, self._fg, self._bgc = fill, fg, bg
        tk.Canvas.configure(self, bg=bg)
        self._draw()


class Orb(tk.Canvas):
    """Мягкий круг-индикатор: idle / wait (пульсирует) / ok (галочка)."""

    def __init__(self, master, bg, colors, size=128):
        tk.Canvas.__init__(self, master, width=size, height=size, bg=bg,
                           highlightthickness=0, bd=0)
        self._size, self._bgc, self._colors = size, bg, colors
        self.state = "idle"
        self._phase = 0.0
        self._job = None
        self.bind("<Destroy>", lambda e: self._stop())
        self._draw()

    def set_state(self, state):
        if state == self.state:
            return
        self.state = state
        self._stop()
        self._phase = 0.0
        self._draw()
        if state == "wait":
            self._pulse()

    def restyle(self, bg, colors):
        self._bgc, self._colors = bg, colors
        tk.Canvas.configure(self, bg=bg)
        self._draw()

    def _stop(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _pulse(self):
        self._phase += 0.18
        self._draw()
        self._job = self.after(80, self._pulse)

    def _draw(self):
        self.delete("all")
        s = self._size
        c = self._colors.get(self.state, self._colors["idle"])
        cx = cy = s / 2.0
        breathe = (math.sin(self._phase) + 1) / 2 if self.state == "wait" else 0
        for r, t in ((s * (0.44 + 0.04 * breathe), 0.84),
                     (s * 0.34, 0.62)):
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             fill=mix(c, self._bgc, t), outline="")
        r = s * 0.23
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=c, outline="")
        hr = s * 0.06
        hx, hy = cx - r * 0.45, cy - r * 0.5
        self.create_oval(hx - hr, hy - hr, hx + hr, hy + hr,
                         fill=mix(c, "#ffffff", 0.45), outline="")
        if self.state == "ok":
            k = s * 0.07
            self.create_line(cx - k * 1.5, cy + k * 0.1, cx - k * 0.4,
                             cy + k * 1.2, cx + k * 1.6, cy - k * 1.2,
                             fill="#ffffff", width=max(3, int(s * 0.03)),
                             capstyle="round", joinstyle="round")


class StatusCard(ttk.Frame):
    """Карточка роли: круг, заголовок, пояснение и главная кнопка."""

    def __init__(self, master, theme, accent, font_title, font_btn,
                 wrap=300):
        ttk.Frame.__init__(self, master, style="Card.TFrame")
        self._theme = theme
        colors = self._state_colors(theme)
        self.orb = Orb(self, theme["card"], colors)
        self.orb.pack(pady=(26, 6))
        self.title = ttk.Label(self, text="", style="Hero.TLabel",
                               anchor="center", justify="center",
                               wraplength=wrap)
        self.title.pack(padx=20)
        self.sub = ttk.Label(self, text="", style="Muted.TLabel",
                             anchor="center", justify="center",
                             wraplength=wrap)
        self.sub.pack(padx=20, pady=(6, 18))
        self.button = PillButton(self, text="", fill=accent, fg="#ffffff",
                                 bg=theme["card"], font=font_btn)
        self.button.pack(pady=(0, 28))
        self._shown = None

    @staticmethod
    def _state_colors(t):
        return {"idle": t["idle"], "wait": t["wait"], "ok": t["ok"]}

    def show(self, state, title, sub=""):
        key = (state, title, sub)
        if key == self._shown:
            return
        self._shown = key
        self.orb.set_state(state)
        self.title.configure(text=title)
        self.sub.configure(text=sub)

    def restyle(self, theme, accent):
        self._theme = theme
        self.orb.restyle(theme["card"], self._state_colors(theme))
        self.button.restyle(accent, "#ffffff", theme["card"])
