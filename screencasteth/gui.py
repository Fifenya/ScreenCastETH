# -*- coding: utf-8 -*-
"""GUI приложения ScreenCastETH (Tkinter, совместим с Windows 8.1+).

Вкладки:
  * Подключение — запуск Сервера (Asus FX80) / Клиента (HP 530), статус, лог
  * Параметры   — порт/fps/качество/монитор/масштаб трансляции
  * Дизайн      — тема, акцент, режим вписывания, фон, полноэкранный режим
  * Тест        — диагностика Ethernet-канала (ping, TCP, пропускная способность)

Отдельное окно «Экран HP» показывает видеопоток, подогнанный под размеры окна.
Интерфейс приложения масштабируется параметром ui_scale ТОЛЬКО внутри себя —
системный масштаб Windows не изменяется.
"""

import re
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

from . import config as cfg_mod
from . import icons
from . import nettest
from . import updater
from .widgets import StatusCard, mix
from . import __version__
from .client import CastClient
from .server import CastServer

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

THEMES = {
    "dark": {
        "bg": "#1d1b29", "fg": "#ebe8f6", "muted": "#9d98b8",
        "card": "#27243a", "entry_bg": "#332f48", "entry_fg": "#ebe8f6",
        "sel": "#3b3756", "log_bg": "#211f31", "log_fg": "#b4afd0",
        "ok": "#6fcfa6", "wait": "#e8b45c", "idle": "#6f6a8c",
    },
    "light": {
        "bg": "#eeebf5", "fg": "#2e2b3d", "muted": "#7d7891",
        "card": "#f9f8fc", "entry_bg": "#ece9f5", "entry_fg": "#2e2b3d",
        "sel": "#ddd8ee", "log_bg": "#f4f2fa", "log_fg": "#6b6585",
        "ok": "#4fb58f", "wait": "#e0a24a", "idle": "#b4aeca",
    },
}

ACCENTS = ["#7c6fe6", "#d9709a", "#4fb59a", "#e0a24a", "#5aa7e0", "#9a8fb8"]
FIELD_COLORS = ["#000000", "#1d1b29", "#2e2b3d", "#ffffff"]


ROLE_TITLES = {
    "server": u"ScreenCastETH Server — Asus FX80 (основной ПК)",
    "client": u"ScreenCastETH Client — HP ProBook 530 (второй монитор)",
    None: u"ScreenCastETH — второй монитор по Ethernet",
}


class App(object):
    def __init__(self, root, role=None):
        self.root = root
        self.role = role          # "server" | "client" | None (обе роли)
        cfg_mod.set_profile(role)
        self.cfg = cfg_mod.clamp_cfg(cfg_mod.load())
        self.cb_host = self.cb_chost = self.cb_monitor = None
        self.server = None
        self.client = None
        self.view_window = None
        self._frame_version = 0
        self._photo = None
        self._log_queue = []
        self._test_running = False
        self._update_info = None
        self._update_busy = False
        updater.cleanup_old()

        root.title(ROLE_TITLES[role])
        root.geometry("%dx%d" % (int(800 * self.cfg["ui_scale"]),
                                 int(640 * self.cfg["ui_scale"])))
        root.minsize(640, 500)
        icons.apply_to_tk(root)

        self._build_style()
        self._build_ui()
        self._refresh_monitors()
        self._tick()

        start = role or self.cfg.get("start_role")
        if role and self.cfg.get("start_role") != role:
            start = None          # у фиксированной роли автозапуск — по галочке
        if start == "server":
            self.after(400, self.toggle_server)
        elif start == "client":
            self.after(400, self._autostart_client)
        if self.cfg.get("auto_update") and updater.can_self_update():
            self.after(3000, lambda: self.check_update(silent=True))

        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------ base helpers --
    def after(self, ms, fn):
        return self.root.after(ms, fn)

    @property
    def is_server(self):
        return self.role in (None, "server")

    @property
    def is_client(self):
        return self.role in (None, "client")

    def T(self):
        return THEMES[self.cfg.get("theme", "dark")]

    def _build_style(self):
        t = self.T()
        acc = self.cfg["accent"]
        s = ttk.Style(self.root)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        u = self.cfg.get("ui_scale", 1.0)
        font_base = ("Segoe UI", max(9, int(10 * u)))
        font_hero = ("Segoe UI Semilight", max(13, int(18 * u)))
        font_btn = ("Segoe UI Semibold", max(10, int(11 * u)))
        self.font_base, self.font_head, self.font_btn = (
            font_base, font_hero, font_btn)

        def flat(style, bg):
            """убрать рамки и объём clam: цвет рамки = цвет фона"""
            s.configure(style, bordercolor=bg, lightcolor=bg, darkcolor=bg,
                        focuscolor=bg, relief="flat", borderwidth=0)

        s.configure(".", background=t["bg"], foreground=t["fg"],
                    font=font_base)
        # вкладки: просто подписи, выбранная — цветом акцента
        s.configure("TNotebook", background=t["bg"], borderwidth=0,
                    bordercolor=t["bg"], lightcolor=t["bg"],
                    darkcolor=t["bg"], tabmargins=[0, 0, 0, 6])
        s.layout("TNotebook.Tab", [("Notebook.padding", {"side": "top",
                 "children": [("Notebook.label", {"side": "top"})]})])
        s.configure("TNotebook.Tab", padding=[int(16 * u), int(9 * u)],
                    background=t["bg"], foreground=t["muted"], borderwidth=0)
        tab_pad = [int(16 * u), int(9 * u)]
        s.map("TNotebook.Tab", expand=[("selected", [0, 0, 0, 0])],
              padding=[("selected", tab_pad), ("active", tab_pad)],
              background=[("selected", t["bg"]), ("active", t["bg"])],
              foreground=[("selected", acc), ("active", t["fg"])])
        s.configure("TFrame", background=t["bg"])
        s.configure("Card.TFrame", background=t["card"])
        s.configure("TLabel", background=t["bg"], foreground=t["fg"])
        s.configure("Card.TLabel", background=t["card"], foreground=t["fg"])
        s.configure("Hero.TLabel", background=t["card"], foreground=t["fg"],
                    font=font_hero)
        s.configure("Head.TLabel", background=t["card"], foreground=t["fg"],
                    font=font_hero)
        s.configure("Muted.TLabel", background=t["card"],
                    foreground=t["muted"])
        s.configure("Link.TLabel", background=t["bg"], foreground=t["muted"])
        s.configure("Section.TLabel", background=t["card"],
                    foreground=acc, font=("Segoe UI Semibold",
                                          max(9, int(10 * u))))
        # кнопки: плоские, тонированные; главная — цветом акцента
        s.configure("TButton", background=t["sel"], foreground=t["fg"],
                    padding=[int(16 * u), int(8 * u)])
        flat("TButton", t["sel"])
        s.map("TButton", background=[("active", mix(t["sel"], acc, 0.18))])
        s.configure("Accent.TButton", background=acc, foreground="#ffffff",
                    padding=[int(18 * u), int(8 * u)])
        flat("Accent.TButton", acc)
        s.map("Accent.TButton",
              background=[("active", mix(acc, "#ffffff", 0.14)),
                          ("disabled", mix(acc, t["bg"], 0.6))],
              foreground=[("disabled", "#ffffff")])
        for st, bg in (("TCheckbutton", t["bg"]),
                       ("Card.TCheckbutton", t["card"]),
                       ("TRadiobutton", t["card"])):
            s.configure(st, background=bg, foreground=t["fg"],
                        indicatorbackground=t["entry_bg"],
                        indicatorforeground=acc, focuscolor=bg)
            s.map(st, background=[("active", bg)],
                  indicatorbackground=[("selected", acc)])
        # поля ввода: «лунки» без обводки
        for st in ("TEntry", "TSpinbox", "TCombobox"):
            s.configure(st, fieldbackground=t["entry_bg"],
                        foreground=t["entry_fg"], insertcolor=t["fg"],
                        background=t["entry_bg"], arrowcolor=t["muted"],
                        selectbackground=t["sel"],
                        selectforeground=t["fg"], padding=[8, 6])
            flat(st, t["entry_bg"])
        s.map("TCombobox",
              fieldbackground=[("readonly", t["entry_bg"])],
              foreground=[("readonly", t["entry_fg"])],
              selectbackground=[("readonly", t["entry_bg"])],
              selectforeground=[("readonly", t["entry_fg"])])
        s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        s.configure("Treeview", background=t["card"],
                    fieldbackground=t["card"], foreground=t["fg"],
                    rowheight=max(26, int(30 * u)), borderwidth=0)
        s.configure("Treeview.Heading", background=t["card"],
                    foreground=t["muted"], relief="flat", borderwidth=0,
                    padding=[6, 6])
        s.map("Treeview", background=[("selected", t["sel"])],
              foreground=[("selected", t["fg"])])
        s.configure("Horizontal.TProgressbar", background=acc,
                    troughcolor=t["entry_bg"], borderwidth=0,
                    lightcolor=acc, darkcolor=acc, bordercolor=t["entry_bg"])

        self.root.configure(background=t["bg"])
        self.opts = {
            # ttk-виджеты не принимают bg/fg — цвета заданы стилями выше
            "entry": {"font": font_base},
            "log": {"bg": t["log_bg"], "fg": t["log_fg"], "relief": "flat",
                    "highlightthickness": 0, "padx": 12, "pady": 10,
                    "insertbackground": t["fg"],
                    "font": ("Consolas", max(8, int(9 * u)))},
        }

    def _build_ui(self):
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.nb = nb
        self.tab_conn = ttk.Frame(nb)
        self.tab_params = ttk.Frame(nb)
        self.tab_design = ttk.Frame(nb)
        self.tab_test = ttk.Frame(nb)
        nb.add(self.tab_conn, text="  Главная  ")
        nb.add(self.tab_params, text="  Настройки  ")
        nb.add(self.tab_design, text="  Внешний вид  ")
        if self.is_client:     # тест канала запускают с HP (клиента)
            nb.add(self.tab_test, text="  Проверка связи  ")
        self.tab_update = ttk.Frame(nb)
        nb.add(self.tab_update, text="  Обновление  ")
        self._build_tab_conn()
        self._build_tab_params()
        self._build_tab_design()
        if self.is_client:
            self._build_tab_test()
        self._build_tab_update()

    # ------------------------------------------------ tab: connection --
    def _build_tab_conn(self):
        f = self.tab_conn
        self._cards = []
        self.card_server = self.card_client = None

        # нижняя полоса: автозапуск
        bf = ttk.Frame(f)
        bf.pack(side="bottom", fill="x", padx=18, pady=(0, 12))
        if self.role:
            self.v_autostart = tk.BooleanVar(
                value=self.cfg.get("start_role") == self.role)
            ttk.Checkbutton(
                bf, text=u"Начинать сразу при запуске программы",
                variable=self.v_autostart,
                command=self._set_start_role).pack(side="left")
        else:
            ttk.Label(bf, text="Запускать сразу:").pack(side="left")
            self.cb_autostart = ttk.Combobox(
                bf, width=10, state="readonly",
                values=["нет", "сервер", "клиент"], **self.opts["entry"])
            cur = {"server": "сервер", "client": "клиент"}.get(
                self.cfg.get("start_role", ""), "нет")
            self.cb_autostart.set(cur)
            self.cb_autostart.bind("<<ComboboxSelected>>",
                                   lambda e: self._set_start_role())
            self.cb_autostart.pack(side="left", padx=8)

        # журнал спрятан: он нужен, только если что-то пошло не так
        self.log_frame = ttk.Frame(f, style="Card.TFrame")
        self.log = tk.Text(self.log_frame, height=8, state="disabled",
                           wrap="word", **self.opts["log"])
        self.log.pack(fill="both", expand=True)
        self.lbl_more = ttk.Label(f, text=u"Показать подробности",
                                  style="Link.TLabel", cursor="hand2")
        self.lbl_more.pack(side="bottom", pady=(2, 8))
        self.lbl_more.bind("<Button-1>", lambda e: self._toggle_log())
        self._log_shown = False

        top = ttk.Frame(f)
        top.pack(fill="x", expand=True, padx=18, pady=(8, 6))
        wrap = int((300 if self.role is None else 380) * self.cfg["ui_scale"])
        if self.is_server:
            c = StatusCard(top, self.T(), self.cfg["accent"], self.font_head,
                           self.font_btn, wrap=wrap)
            c.pack(side="left", fill="both", expand=True,
                   padx=(0, 8) if self.is_client else 0)
            c.button.configure(command=self.toggle_server)
            self.card_server = c
            self.btn_server = c.button
            self._cards.append(c)
            self._server_idle()
        if self.is_client:
            c = StatusCard(top, self.T(), self.cfg["accent"], self.font_head,
                           self.font_btn, wrap=wrap)
            c.pack(side="left", fill="both", expand=True,
                   padx=(8, 0) if self.is_server else 0)
            c.button.configure(command=self.toggle_client)
            self.card_client = c
            self.btn_client = c.button
            self._cards.append(c)
            self._client_idle()

    def _toggle_log(self):
        self._log_shown = not self._log_shown
        if self._log_shown:
            self.log_frame.pack(side="bottom", fill="x", padx=18, pady=(0, 6),
                                before=self.lbl_more)
            self.lbl_more.configure(text=u"Скрыть подробности")
        else:
            self.log_frame.pack_forget()
            self.lbl_more.configure(text=u"Показать подробности")

    # --- состояния карточек
    def _server_idle(self):
        self.card_server.button.configure(text=u"Начать трансляцию")
        self.card_server.show(
            "idle", u"Трансляция выключена",
            u"Нажмите кнопку, и экран этого компьютера появится на втором "
            u"ноутбуке")

    def _client_idle(self):
        self.card_client.button.configure(text=u"Подключиться")
        self.card_client.show(
            "idle", u"Пока не подключено",
            u"Укажите адрес компьютера Asus в настройках и нажмите "
            u"«Подключиться»")

    def _set_start_role(self):
        if self.role:
            self.cfg["start_role"] = self.role if self.v_autostart.get() else ""
        else:
            rev = {"сервер": "server", "клиент": "client"}
            self.cfg["start_role"] = rev.get(self.cb_autostart.get(), "")
        cfg_mod.save(self.cfg)
        self.log_line(u"Роль автозапуска: %s" %
                      (self.cfg["start_role"] or u"выключена"))

    def _autostart_client(self):
        if self.cfg.get("client_host"):
            self.toggle_client()

    def log_line(self, msg):
        self._log_queue.append(str(msg))

    def _flush_log(self):
        if not self._log_queue:
            return
        self.log.configure(state="normal")
        stamp = time.strftime("%H:%M:%S ")
        for m in self._log_queue[-50:]:
            self.log.insert("end", stamp + m + "\n")
        self._log_queue = []
        # обрезать старые строки
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > 600:
            self.log.delete("1.0", "%d.0" % (lines - 500))
        self.log.see("end")
        self.log.configure(state="disabled")

    # ------------------------------------------------ tab: params --
    def _spin(self, parent, label, var, from_, to, step=1, fmt=None):
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", padx=18, pady=5)
        ttk.Label(row, text=label, style="Card.TLabel", width=26)\
            .pack(side="left")
        sp = ttk.Spinbox(row, from_=from_, to=to, increment=step,
                         textvariable=var, width=8, **self.opts["entry"])
        sp.pack(side="left")
        if fmt:
            ttk.Label(row, text=fmt, style="Card.TLabel").pack(side="left",
                                                               padx=6)
        return sp

    def _build_tab_params(self):
        f = ttk.Frame(self.tab_params)
        f.pack(fill="both", expand=True)
        card = ttk.Frame(f, style="Card.TFrame")
        card.pack(fill="x", padx=18, pady=(8, 12))

        self.v_port = tk.IntVar(value=self.cfg["port"])
        self.v_host = tk.StringVar(value=self.cfg["host"])
        self.v_chost = tk.StringVar(value=self.cfg["client_host"])
        self.v_fps = tk.IntVar(value=self.cfg["fps"])
        self.v_quality = tk.IntVar(value=self.cfg["quality"])
        self.v_scale = tk.DoubleVar(value=self.cfg["scale"])
        self.v_monitor = tk.StringVar(value=str(self.cfg["monitor_index"]))
        self.v_capture_all = tk.BooleanVar(value=self.cfg["capture_all"])
        self.v_cursor = tk.BooleanVar(value=self.cfg["send_cursor"])
        self.v_autocon = tk.BooleanVar(value=self.cfg["auto_connect"])

        row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=(14, 4))
        ttk.Label(row, text="Порт связи (одинаковый на обоих)",
                  style="Card.TLabel", width=32).pack(side="left")
        ttk.Entry(row, textvariable=self.v_port, width=10,
                  **self.opts["entry"]).pack(side="left")

        if self.is_server:
            row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=4)
            ttk.Label(row, text="Адрес этого компьютера", style="Card.TLabel",
                      width=32).pack(side="left")
            self.cb_host = ttk.Combobox(row, textvariable=self.v_host,
                                        width=24, values=["0.0.0.0"],
                                        **self.opts["entry"])
            self.cb_host.pack(side="left")
            ttk.Button(row, text="Узнать мой адрес", command=self.show_my_ips)\
                .pack(side="left", padx=6)

        if self.is_client:
            row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=4)
            ttk.Label(row, text="Адрес компьютера Asus",
                      style="Card.TLabel", width=32).pack(side="left")
            self.cb_chost = ttk.Combobox(row, textvariable=self.v_chost,
                                         width=24, values=[],
                                         **self.opts["entry"])
            self.cb_chost.pack(side="left")
            if not self.is_server:
                ttk.Button(row, text="Узнать мой адрес", command=self.show_my_ips)\
                    .pack(side="left", padx=6)

        if self.is_server:
            self._spin(card, "Плавность, кадров в секунду", self.v_fps, 1, 60)
            self._spin(card, "Качество картинки", self.v_quality, 10, 95,
                       fmt="чем выше, тем чётче и тяжелее")
            self._spin(card, "Размер картинки", self.v_scale, 0.25, 1.0, 0.05,
                       fmt="1.0 — как на экране Asus")

            row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=4)
            ttk.Label(row, text="Какой экран показывать", style="Card.TLabel",
                      width=32).pack(side="left")
            self.cb_monitor = ttk.Combobox(row, textvariable=self.v_monitor,
                                           width=30, state="readonly",
                                           values=[], **self.opts["entry"])
            self.cb_monitor.pack(side="left")
            ttk.Button(row, text="Обновить",
                       command=self._refresh_monitors).pack(side="left",
                                                            padx=6)

            ttk.Checkbutton(card, text="Показывать все экраны вместе",
                            variable=self.v_capture_all,
                            style="Card.TCheckbutton").pack(anchor="w",
                                                            padx=18, pady=3)
            ttk.Checkbutton(card, text="Показывать курсор",
                            variable=self.v_cursor,
                            style="Card.TCheckbutton").pack(anchor="w",
                                                            padx=18, pady=3)
        if self.is_client:
            ttk.Checkbutton(card, text="Подключаться сам при запуске",
                            variable=self.v_autocon,
                            style="Card.TCheckbutton").pack(anchor="w",
                                                            padx=18, pady=3)
        ttk.Frame(card, style="Card.TFrame", height=8).pack()

        btns = ttk.Frame(f); btns.pack(fill="x", padx=18)
        ttk.Button(btns, text="Сохранить",
                   style="Accent.TButton",
                   command=self.apply_params).pack(side="left")
        ttk.Label(btns, style="Link.TLabel",
                  text="Изменения вступают в силу сразу.")\
            .pack(side="left", padx=10)

    def show_my_ips(self):
        ips = ", ".join(ip for _, ip in nettest.local_ipv4_addresses()) \
            or "не удалось определить"
        messagebox.showinfo("Адрес этого компьютера",
                            "Этот адрес нужно вписать на втором компьютере:\n\n%s" % ips)

    def apply_params(self):
        self.cfg.update({
            "port": int(self.v_port.get()),
            "host": self.v_host.get().strip() or "0.0.0.0",
            "client_host": self.v_chost.get().strip(),
            "fps": int(self.v_fps.get()),
            "quality": int(self.v_quality.get()),
            "scale": float(self.v_scale.get()),
            "monitor_index": self._monitor_from_combo(),
            "capture_all": bool(self.v_capture_all.get()),
            "send_cursor": bool(self.v_cursor.get()),
            "auto_connect": bool(self.v_autocon.get()),
        })
        cfg_mod.clamp_cfg(self.cfg)
        cfg_mod.save(self.cfg)
        if self.server is not None:
            self.server.update_params(self.cfg)
        self.log_line(u"Настройки сохранены.")

    # ------------------------------------------------ tab: design --
    def _build_tab_design(self):
        f = ttk.Frame(self.tab_design)
        f.pack(fill="both", expand=True)
        card = ttk.Frame(f, style="Card.TFrame")
        card.pack(fill="x", padx=18, pady=(8, 12))

        self.v_theme = tk.StringVar(value=self.cfg["theme"])
        self.v_fit = tk.StringVar(value=self.cfg["fit_mode"])
        self.v_bg = tk.StringVar(value=self.cfg["background"])
        self.v_accent = tk.StringVar(value=self.cfg["accent"])
        self.v_full = tk.BooleanVar(value=self.cfg["fullscreen"])
        self.v_hidemouse = tk.BooleanVar(value=self.cfg["hide_mouse"])
        self.v_overlay = tk.BooleanVar(value=self.cfg["show_fps_overlay"])
        self.v_uiscale = tk.DoubleVar(value=self.cfg["ui_scale"])

        row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=(14, 4))
        ttk.Label(row, text="Оформление", style="Card.TLabel",
                  width=26).pack(side="left")
        for txt, val in (("Тёмное", "dark"), ("Светлое", "light")):
            ttk.Radiobutton(row, text=txt, value=val, variable=self.v_theme,
                            command=self.rebuild_theme).pack(side="left",
                                                             padx=4)

        if self.is_client:
            row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=4)
            ttk.Label(row, text="Как поместить картинку", style="Card.TLabel",
                      width=26).pack(side="left")
            for txt, val in (("Целиком, с полями", "fit"),
                             ("На весь экран, края обрезать", "fill"),
                             ("Растянуть", "stretch")):
                ttk.Radiobutton(row, text=txt, value=val, variable=self.v_fit,
                                command=self.apply_design).pack(side="left",
                                                                padx=4)

            row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=4)
            ttk.Label(row, text="Цвет полей по краям", style="Card.TLabel",
                      width=26).pack(side="left")
            self._color_dots(row, self.v_bg, FIELD_COLORS, self.apply_design,
                             self.pick_bg)

        row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=4)
        ttk.Label(row, text="Цвет акцента", style="Card.TLabel",
                  width=26).pack(side="left")
        self._color_dots(row, self.v_accent, ACCENTS,
                         lambda: self.apply_design(rebuild=True),
                         self.pick_accent)

        self._spin(card, "Размер окна и текста", self.v_uiscale, 0.75, 2.0, 0.05,
                   fmt="только это окно, система не меняется")

        if self.is_client:
            ttk.Checkbutton(card, text="На весь экран при подключении",
                            variable=self.v_full,
                            style="Card.TCheckbutton").pack(anchor="w",
                                                            padx=18, pady=3)
            ttk.Checkbutton(card, text="Прятать курсор мыши",
                            variable=self.v_hidemouse,
                            style="Card.TCheckbutton").pack(anchor="w",
                                                            padx=18, pady=3)
            ttk.Checkbutton(card, text="Показывать скорость в углу",
                            variable=self.v_overlay,
                            style="Card.TCheckbutton").pack(anchor="w",
                                                            padx=18,
                                                            pady=(3, 14))
        else:
            ttk.Frame(card, style="Card.TFrame", height=8).pack()

        btns = ttk.Frame(f); btns.pack(fill="x", padx=18)
        ttk.Button(btns, text="Применить", style="Accent.TButton",
                   command=self.apply_design).pack(side="left")

    def _color_dots(self, row, var, colors, on_change, custom):
        """Ряд цветных кружков вместо ввода hex-кода."""
        dots = []

        def paint():
            t = self.T()
            for cv, c in dots:
                cv.configure(bg=t["card"])
                cv.delete("all")
                if var.get().lower() == c.lower():
                    cv.create_oval(1, 1, 27, 27, outline=t["fg"], width=2)
                cv.create_oval(5, 5, 23, 23, fill=c,
                               outline=mix(c, t["card"], 0.5))

        def pick(c):
            var.set(c)
            paint()
            on_change()

        for c in colors:
            cv = tk.Canvas(row, width=28, height=28, highlightthickness=0,
                           bd=0, cursor="hand2")
            cv.pack(side="left", padx=2)
            cv.bind("<Button-1>", lambda e, c=c: pick(c))
            dots.append((cv, c))
        link = ttk.Label(row, text=u"другой…", style="Muted.TLabel",
                         cursor="hand2")
        link.pack(side="left", padx=8)
        link.bind("<Button-1>", lambda e: (custom(), paint()))
        paint()
        self._dot_painters = getattr(self, "_dot_painters", []) + [paint]

    def pick_bg(self):
        from tkinter import colorchooser
        c = colorchooser.askcolor(self.v_bg.get(), title="Цвет фона полей")
        if c and c[1]:
            self.v_bg.set(c[1])
            self.apply_design()

    def pick_accent(self):
        from tkinter import colorchooser
        c = colorchooser.askcolor(self.v_accent.get(),
                                  title="Акцентный цвет")
        if c and c[1]:
            self.v_accent.set(c[1])
            self.apply_design(rebuild=True)

    def apply_design(self, rebuild=False):
        self.cfg.update({
            "theme": self.v_theme.get(),
            "fit_mode": self.v_fit.get(),
            "background": self.v_bg.get(),
            "accent": self.v_accent.get(),
            "fullscreen": bool(self.v_full.get()),
            "hide_mouse": bool(self.v_hidemouse.get()),
            "show_fps_overlay": bool(self.v_overlay.get()),
            "ui_scale": float(self.v_uiscale.get()),
        })
        cfg_mod.save(self.cfg)
        if rebuild:
            self.rebuild_theme()
        if self.view_window is not None:
            self.view_window.apply_settings(self.cfg)

    def rebuild_theme(self):
        self._build_style()
        for c in self._cards:
            c.restyle(self.T(), self.cfg["accent"])
        for paint in getattr(self, "_dot_painters", []):
            paint()
        self.log.configure(**self.opts["log"])

    # ------------------------------------------------ tab: test --
    def _build_tab_test(self):
        f = ttk.Frame(self.tab_test)
        f.pack(fill="both", expand=True)
        card = ttk.Frame(f, style="Card.TFrame")
        card.pack(fill="x", padx=18, pady=(8, 12))

        row = ttk.Frame(card, style="Card.TFrame"); row.pack(fill="x", padx=18, pady=(14, 6))
        ttk.Label(row, text="Компьютер Asus", style="Card.TLabel",
                  width=16).pack(side="left")
        self.v_target = tk.StringVar(value=self.cfg.get("last_test_target")
                                     or self.cfg.get("client_host", ""))
        ttk.Entry(row, textvariable=self.v_target, width=22,
                  **self.opts["entry"]).pack(side="left")
        ttk.Label(row, text=":", style="Card.TLabel").pack(side="left",
                                                           padx=2)
        self.v_tport = tk.IntVar(value=self.cfg["port"])
        ttk.Entry(row, textvariable=self.v_tport, width=8,
                  **self.opts["entry"]).pack(side="left")
        self.btn_test = ttk.Button(row, text="Проверить связь",
                                   style="Accent.TButton",
                                   command=self.run_test)
        self.btn_test.pack(side="left", padx=10)

        cols = ("stage", "res", "detail")
        self.tree = ttk.Treeview(card, columns=cols, show="headings",
                                 height=9)
        self.tree.heading("stage", text="Что проверяем")
        self.tree.heading("res", text="Итог")
        self.tree.heading("detail", text="Подробности")
        self.tree.column("stage", width=170, anchor="w")
        self.tree.column("res", width=100, anchor="center")
        self.tree.column("detail", width=400, anchor="w")
        t = self.T()
        self.tree.tag_configure("ok", foreground=t["ok"])
        self.tree.tag_configure("bad", foreground="#d9708a")
        self.tree.tag_configure("run", foreground=t["wait"])
        self.tree.pack(fill="both", expand=True, padx=18, pady=(4, 14))

        hint = (u"Соедините ноутбуки кабелем и задайте им адреса из одной сети, "
                u"например 192.168.77.1 и 192.168.77.2. Запустите Server на "
                u"Asus, впишите его адрес здесь и нажмите «Проверить связь».")
        ttk.Label(f, text=hint, style="Link.TLabel",
                  wraplength=int(740 * self.cfg["ui_scale"]),
                  justify="left").pack(anchor="w", padx=20, pady=(0, 10))

    # ------------------------------------------------ tab: update --
    def _build_tab_update(self):
        f = ttk.Frame(self.tab_update)
        f.pack(fill="both", expand=True)
        card = ttk.Frame(f, style="Card.TFrame")
        card.pack(fill="x", padx=18, pady=(8, 12))

        ttk.Label(card, text="Версия на этом компьютере: %s" % __version__,
                  style="Card.TLabel").pack(anchor="w", padx=18, pady=(14, 4))
        self.lbl_update = ttk.Label(card, text="Загляните сюда, чтобы узнать, вышла ли новая версия.",
                                    style="Card.TLabel", wraplength=int(
                                        700 * self.cfg["ui_scale"]),
                                    justify="left")
        self.lbl_update.pack(anchor="w", padx=18, pady=2)
        self.pb_update = ttk.Progressbar(card, mode="determinate",
                                         maximum=100)
        self.pb_update.pack(fill="x", padx=18, pady=8)

        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x", padx=18, pady=(4, 12))
        self.btn_check = ttk.Button(row, text="Проверить обновления",
                                    command=lambda: self.check_update(False))
        self.btn_check.pack(side="left")
        self.btn_install = ttk.Button(row, text="Установить и перезапустить",
                                      style="Accent.TButton",
                                      command=self.install_update,
                                      state="disabled")
        self.btn_install.pack(side="left", padx=10)

        self.v_auto_update = tk.BooleanVar(value=self.cfg.get("auto_update",
                                                              True))
        ttk.Checkbutton(f, text="Проверять обновления при запуске",
                        variable=self.v_auto_update,
                        command=self._toggle_auto_update).pack(
            anchor="w", padx=14, pady=4)
        if not updater.can_self_update():
            ttk.Label(f, style="Link.TLabel", text="Программа запущена из исходников, поэтому можно только проверить "
                      "версию. Автоматическая замена работает в собранном .exe.",
                      wraplength=int(760 * self.cfg["ui_scale"]),
                      justify="left").pack(anchor="w", padx=14, pady=4)

    def _toggle_auto_update(self):
        self.cfg["auto_update"] = bool(self.v_auto_update.get())
        cfg_mod.save(self.cfg)

    def _set_update_text(self, text):
        self.lbl_update.configure(text=text)

    def check_update(self, silent=False):
        if self._update_busy:
            return
        self._update_busy = True
        self.btn_check.configure(state="disabled")
        if not silent:
            self._set_update_text("Смотрим, что нового…")

        def worker():
            info, err = None, None
            try:
                info = updater.check()
            except updater.UpdateError as e:
                err = str(e)

            def done():
                self._update_busy = False
                self.btn_check.configure(state="normal")
                self._update_info = info
                if err:
                    if not silent:
                        self._set_update_text(err)
                elif info is None:
                    if not silent:
                        self._set_update_text("У вас самая новая версия.")
                else:
                    self._set_update_text(
                        "Вышла версия %s.\n%s" % (
                            info.version, (info.notes or "").strip()[:500]))
                    self.btn_install.configure(state="normal")
                    if silent:
                        self.log_line(u"Вышла версия %s" % info.version)
                        self.nb.tab(self.tab_update,
                                    text=u"  Вышла новая версия  ")
            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def install_update(self):
        info = self._update_info
        if info is None or self._update_busy:
            return
        if not updater.can_self_update():
            messagebox.showinfo("Обновление", "Автозамена доступна только в "
                                ".exe.\nСкачайте вручную: %s" % info.page)
            return
        if (self.server or self.client) and not messagebox.askyesno(
                "Обновление", "Трансляция остановится на время обновления. Продолжить?"):
            return
        self._update_busy = True
        self.btn_install.configure(state="disabled")
        self.btn_check.configure(state="disabled")

        def progress(done, total):
            pct = (done * 100.0 / total) if total else 0
            self.after(0, lambda: (
                self.pb_update.configure(value=pct),
                self._set_update_text("Скачиваем версию %s: %d%%" % (info.version,
                                                              pct))))

        def worker():
            err = None
            dest = updater.download_target()
            try:
                updater.download(info, dest, progress=progress)
            except updater.UpdateError as e:
                err = str(e)

            def done():
                if err:
                    self._update_busy = False
                    self.btn_check.configure(state="normal")
                    self.btn_install.configure(state="normal")
                    self._set_update_text(err)
                    return
                self._finish_update(dest)
            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_update(self, dest):
        try:
            if self.server:
                self.server.stop()
            if self.client:
                self.client.stop()
            self.server = self.client = None
            updater.apply_and_restart(dest)
        except updater.UpdateError as e:
            self._update_busy = False
            self.btn_check.configure(state="normal")
            self.btn_install.configure(state="normal")
            self._set_update_text(str(e))
            return
        self.on_close()

    def run_test(self):
        if self._test_running:
            return
        host = self.v_target.get().strip()
        port = int(self.v_tport.get())
        self.cfg["last_test_target"] = host
        cfg_mod.save(self.cfg)
        self.tree.delete(*self.tree.get_children())
        self._test_running = True
        self.btn_test.configure(text="Проверяем…")

        def cb(stage, ok, detail):
            tag = "run" if detail.endswith("...") else ("ok" if ok else "bad")
            icon = u"…" if tag == "run" else (u"готово" if tag == "ok"
                                              else u"не вышло")
            self.after(0, lambda: self._test_row(stage, icon, detail, tag))

        def worker():
            good = nettest.run_full_test(host, port, progress=cb)
            def done():
                self._test_running = False
                self.btn_test.configure(text="Проверить связь")
                self.log_line(u"Проверка связи: %s" %
                              (u"всё в порядке" if good else
                               u"есть проблемы"))
            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _test_row(self, stage, icon, detail, tag):
        items = self.tree.get_children()
        for iid in items:
            if self.tree.item(iid, "values")[0] == stage:
                self.tree.delete(iid)
                break
        self.tree.insert("", "end", values=(stage, icon, detail), tags=(tag,))

    # ------------------------------------------------ monitors --
    def _refresh_monitors(self):
        try:
            from . import capture as cap
            mons = cap.list_monitors()
        except Exception:
            mons = []
        vals = ["№%d  %dx%d  (%s)" % (m.index, m.width, m.height, m.name)
                for m in mons] or ["№1 (не удалось определить)"]
        idx = min(max(1, self._monitor_from_combo()), len(vals))
        if self.cb_monitor is not None:
            self.cb_monitor["values"] = vals
            self.cb_monitor.current(idx - 1)
        # дополнить комбобоксы адресами
        ips = [ip for _, ip in nettest.local_ipv4_addresses()]
        if self.cb_host is not None:
            self.cb_host["values"] = ["0.0.0.0"] + ips
        if self.cb_chost is not None:
            self.cb_chost["values"] = ips

    def _monitor_from_combo(self):
        # в комбобоксе текст вида "№2  1920x1080  (имя)" или просто "2"
        m = re.search(r"\d+", str(self.v_monitor.get()))
        return int(m.group()) if m else 1

    # ------------------------------------------------ start/stop --
    def toggle_server(self):
        if self.server is not None:
            self.server.stop()
            self.server = None
            self._server_idle()
            return
        self.apply_params_quiet()
        self.cfg["monitor_index"] = self._monitor_from_combo()
        self.server = CastServer(self.cfg, log=self.log_line)
        self.server.start()
        self.btn_server.configure(text=u"Остановить")
        self.card_server.show(
            "wait", u"Ждём второй ноутбук",
            u"Откройте на нём Client и подключитесь к этому компьютеру "
            u"(порт %d)" % self.cfg["port"])

    def toggle_client(self):
        if self.client is not None:
            self.client.stop()
            self.client = None
            self._client_idle()
            if self.view_window is not None:
                self.view_window.close_win()
                self.view_window = None
            return
        self.apply_params_quiet()
        if not self.cfg.get("client_host"):
            messagebox.showwarning(
                "Нет адреса",
                "Впишите адрес компьютера Asus на вкладке «Настройки».")
            return
        self.client = CastClient(self.cfg, log=self.log_line)
        self.client.start()
        self.btn_client.configure(text=u"Отключиться")
        self.card_client.show("wait", u"Подключаемся…",
                              u"к компьютеру %s" % self.cfg["client_host"])
        self.open_view()

    def apply_params_quiet(self):
        try:
            self.apply_params()
        except Exception:
            pass

    # ------------------------------------------------ video window --
    def open_view(self):
        if self.view_window is None:
            self.view_window = ViewWindow(self.root, self.cfg, self.client,
                                          self)
        self.view_window.deiconify()

    # ------------------------------------------------ periodic tick --
    def _tick(self):
        self._flush_log()
        c = self.card_server
        if c is not None and self.server is not None:
            st = self.server.stats
            if st.connected:
                c.show("ok", u"Экран идёт на второй ноутбук",
                       u"%.0f кадров в секунду  •  %d×%d  •  %s" % (
                           st.fps_actual, st.src_size[0], st.src_size[1],
                           st.client_name or u"второй ноутбук"))
            else:
                c.show("wait", u"Ждём второй ноутбук",
                       u"Откройте на нём Client и подключитесь к этому "
                       u"компьютеру (порт %d)" % self.cfg["port"])
        cc = self.card_client
        cl = self.client
        if cc is not None and cl is not None:
            cs = cl.stats
            if cs.connected:
                cc.show("ok", u"Получаем экран",
                        u"%.0f кадров в секунду  •  задержка %.0f мс" % (
                            cs.fps_actual, cs.last_latency_ms))
            else:
                cc.show("wait", u"Подключаемся…",
                        u"к компьютеру %s" % self.cfg.get("client_host", ""))
        self.after(500, self._tick)

    def on_close(self):
        try:
            if self.server:
                self.server.stop()
            if self.client:
                self.client.stop()
            if self.view_window:
                self.view_window.destroy_now()
        finally:
            cfg_mod.save(self.cfg)
            self.root.destroy()


def _shift(hex_color, delta):
    try:
        h = hex_color.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        f = lambda v: max(0, min(255, v + delta))
        return "#%02x%02x%02x" % (f(r), f(g), f(b))
    except Exception:
        return hex_color


class ViewWindow(object):
    """Окно «второго монитора» на HP 530: кадры подгоняются под размеры окна."""

    FIT_MODES = ("fit", "fill", "stretch")

    def __init__(self, master, cfg, client, app):
        self.cfg = dict(cfg)
        self.client = client
        self.app = app
        self.version = 0
        self.photo = None
        self.img_size = (0, 0)

        win = tk.Toplevel(master)
        self.win = win
        win.title("ScreenCastETH — экран HP 530")
        win.configure(bg=self.cfg.get("background", "#000000"))
        icons.apply_to_tk(win)
        w = int(self.cfg.get("ui_scale", 1.0) * 960)
        h = int(w * 9 / 16)
        win.geometry("%dx%d+40+40" % (w, h))

        self.canvas = tk.Canvas(win, bg=self.cfg.get("background", "#000000"),
                                highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.overlay = tk.Label(win, text="", bg="#000000", fg="#d8d2ff",
                                font=("Consolas", 9))
        self.overlay.place(relx=1.0, rely=1.0, anchor="se", x=-6, y=-4)

        win.bind("<Configure>", lambda e: self._redraw())
        win.bind("<Escape>", lambda e: self.exit_fullscreen())
        win.bind("<Double-Button-1>", lambda e: self.toggle_fullscreen())
        win.protocol("WM_DELETE_WINDOW", self.close_win)

        if self.cfg.get("fullscreen"):
            self.enter_fullscreen()
        self._poll()

    # ---------- fullscreen ----------
    def enter_fullscreen(self):
        try:
            self.win.attributes("-fullscreen", True)
        except tk.TclError:
            pass
        if self.cfg.get("hide_mouse"):
            try:
                self.win.config(cursor="none")
            except tk.TclError:
                pass

    def exit_fullscreen(self):
        try:
            self.win.attributes("-fullscreen", False)
            self.win.config(cursor="")
        except tk.TclError:
            pass

    def toggle_fullscreen(self):
        try:
            fs = not bool(self.win.attributes("-fullscreen"))
        except tk.TclError:
            fs = False
        if fs:
            self.enter_fullscreen()
        else:
            self.exit_fullscreen()

    # ---------- rendering ----------
    def _poll(self):
        if self.client is not None:
            jpeg, ver = self.client.poll_frame(self.version)
            if jpeg is not None:
                self.version = ver
                self._jpeg = jpeg
                self._need_update = True
        if getattr(self, "_need_update", False):
            self._need_update = False
            self._redraw()
        if self.cfg.get("show_fps_overlay") and self.client is not None:
            st = self.client.stats
            self.overlay.configure(text=(
                "FPS %.1f | %dx%d | %dмс" %
                (st.fps_actual, st.frame_size[0], st.frame_size[1],
                 int(st.last_latency_ms))))
        self.win.after(33, self._poll)

    def _redraw(self):
        if not HAS_PIL or not getattr(self, "_jpeg", None):
            return
        cw = max(16, self.canvas.winfo_width())
        ch = max(16, self.canvas.winfo_height())
        try:
            import io
            src = Image.open(io.BytesIO(self._jpeg))
        except Exception:
            return
        sw, sh = src.size
        mode = self.cfg.get("fit_mode", "fit")
        if mode == "stretch":
            tw, th = cw, ch
            box = (0, 0)
        elif mode == "fill":
            k = max(cw / float(sw), ch / float(sh))
            tw, th = int(sw * k + 0.5), int(sh * k + 0.5)
            box = ((cw - tw) // 2, (ch - th) // 2)
        else:  # fit
            k = min(cw / float(sw), ch / float(sh))
            tw, th = max(1, int(sw * k)), max(1, int(sh * k))
            box = ((cw - tw) // 2, (ch - th) // 2)
        try:
            resample = getattr(Image, "Resampling", Image).LANCZOS
            img = src.convert("RGB").resize((tw, th), resample)
        except Exception:
            return
        self.photo = ImageTk.PhotoImage(img, master=self.canvas)
        self.canvas.delete("all")
        self.canvas.create_image(box[0], box[1], anchor="nw", image=self.photo)

    def apply_settings(self, cfg):
        self.cfg = dict(cfg)
        self.canvas.configure(bg=cfg.get("background", "#000000"))
        self.win.configure(bg=cfg.get("background", "#000000"))
        if cfg.get("fullscreen"):
            self.enter_fullscreen()
        else:
            self.exit_fullscreen()
        self._redraw()

    def deiconify(self):
        try:
            self.win.deiconify()
        except tk.TclError:
            pass

    def close_win(self):
        try:
            self.win.attributes("-fullscreen", False)
        except Exception:
            pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.app.view_window = None

    def destroy_now(self):
        try:
            self.win.destroy()
        except Exception:
            pass


def main(role=None):
    root = tk.Tk()
    App(root, role=role)
    root.mainloop()


if __name__ == "__main__":
    main()
