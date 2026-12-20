# -*- coding: utf-8 -*-
"""Точка входа ScreenCastETH.

Запуск:
    python main.py                 — графический интерфейс
    python main.py --server        — сразу запустить сервер (Asus FX80)
    python main.py --client IP     — сразу подключиться как HP 530 к IP
    python main.py --test [IP]     — тест подключения без GUI
"""

import argparse
import sys


def cli_test(host, port):
    from . import nettest

    def cb(phase, ok, text):
        mark = "…" if not ok and text.endswith("...") else ("OK " if ok else "!! ")
        print("[%s] %s%s: %s" % (mark, "", phase, text))

    good = nettest.run_full_test(host, port, progress=cb)
    return 0 if good else 1


def cli_update():
    from . import updater
    try:
        info = updater.check()
        if info is None:
            print("Установлена последняя версия.")
            return 0
        print("Найдена версия %s, скачиваю..." % info.version)
        if not updater.can_self_update():
            print("Автозамена доступна только в .exe. Скачайте вручную: %s"
                  % info.page)
            return 2
        dest = updater.download_target()
        updater.download(info, dest)
        updater.apply_and_restart(dest, restart=False)
        print("Обновлено до %s." % info.version)
        return 0
    except updater.UpdateError as e:
        print("Ошибка: %s" % e)
        return 1


def headless_role(args):
    """Сервер/клиент без GUI (для проверки связки на одном ПК или в CI)."""
    import time as _t
    from . import config as cfg_mod
    cfg = cfg_mod.load()
    if args.server:
        from .server import CastServer
        srv = CastServer(cfg, log=lambda m: print(m))
        srv.start()
        print("Ctrl+C для остановки.")
        try:
            while True:
                _t.sleep(1)
                st = srv.stats
                if st.connected:
                    print("\rFPS %.1f | кадров %d | %dx%d   " % (
                        st.fps_actual, st.frames_sent,
                        st.src_size[0], st.src_size[1]), end="")
        except KeyboardInterrupt:
            srv.stop()
        return 0
    if args.client:
        from .client import CastClient
        cfg["client_host"] = args.client
        cli = CastClient(cfg, log=lambda m: print(m))
        cli.start()
        try:
            while True:
                _t.sleep(1)
                st = cli.stats
                if st.connected:
                    print("\rFPS %.1f | кадров %d | задержка %.0f мс   " % (
                        st.fps_actual, st.frames_recv, st.last_latency_ms),
                        end="")
        except KeyboardInterrupt:
            cli.stop()
        return 0
    return 1


def main(argv=None, role=None):
    """role: None — обе роли (run.py); "server"/"client" — отдельные приложения."""
    p = argparse.ArgumentParser(prog="ScreenCastETH",
                                description="Второй монитор по Ethernet "
                                            "(Asus FX80 -> HP ProBook 530)")
    p.add_argument("--server", action="store_true",
                   help="запустить сервер (основной ПК) без GUI")
    p.add_argument("--client", metavar="IP",
                   help="запустить клиент (второй ПК) без GUI")
    p.add_argument("--gui-server", action="store_true",
                   help="GUI + автозапуск роли сервера")
    p.add_argument("--gui-client", metavar="IP",
                   help="GUI + автоподключение клиента к IP")
    p.add_argument("--test", nargs="?", const="", metavar="IP",
                   help="тест подключения из консоли")
    p.add_argument("--port", type=int, default=None, help="TCP-порт")
    p.add_argument("--version", action="store_true",
                   help="показать версию и выйти")
    p.add_argument("--selfcheck", nargs="?", const="-", metavar="FILE",
                   help="проверить модули и записать результат в FILE (для CI)")
    p.add_argument("--update", action="store_true",
                   help="проверить и установить обновление из консоли")
    args = p.parse_args(argv)

    if args.version:
        from . import APP_NAME, __version__
        print("%s %s" % (APP_NAME, __version__))
        return 0

    if role:                       # отдельное приложение: только GUI своей роли
        args.server = args.client = None
        args.gui_server = args.gui_client = None

    if args.selfcheck:
        from . import __version__
        try:
            import tkinter  # noqa: F401
            from PIL import Image, ImageTk, ImageDraw  # noqa: F401
            from . import gui, updater, server, client, nettest  # noqa: F401
            text = "OK %s %s" % (role or "both", __version__)
            code = 0
        except Exception as e:     # noqa: BLE001
            text, code = "FAIL %r" % (e,), 1
        if args.selfcheck == "-":
            print(text)
        else:                      # у оконного .exe нет консоли — пишем в файл
            with open(args.selfcheck, "w", encoding="utf-8") as f:
                f.write(text)
        return code

    if args.update:
        return cli_update()

    if args.port:
        from . import config as cfg_mod
        cfg = cfg_mod.load()
        cfg["port"] = args.port
        cfg_mod.save(cfg)

    if args.test is not None and "--test" in (argv or sys.argv):
        host = args.test
        if not host:
            from . import config as cfg_mod
            c = cfg_mod.load()
            host = c.get("last_test_target") or c.get("client_host")
        from . import config as cfg_mod
        port = cfg_mod.load()["port"]
        return cli_test(host, port)

    if args.server or args.client:
        return headless_role(args)

    # обычный запуск — GUI
    from .gui import main as gui_main
    if args.gui_server or args.gui_client:
        from . import config as cfg_mod
        c = cfg_mod.load()
        if args.gui_server:
            c["start_role"] = "server"
        if args.gui_client:
            c["start_role"] = "client"
            c["client_host"] = args.gui_client
        cfg_mod.save(c)
    gui_main(role)
    return 0


if __name__ == "__main__":
    sys.exit(main())
