# -*- coding: utf-8 -*-
"""Клиент (второй ПК — HP ProBook 530).

Подключается к Asus FX80 по Ethernet, принимает кадры в отдельном потоке,
декодирует их и отдаёт в GUI, где изображение подгоняется под фактические
размеры экрана HP (fit/fill/stretch) — без изменения системного масштаба Windows.
"""

import socket
import threading
import time

from .protocol import CountedSocket, parse_frame_message


class ClientStats(object):
    def __init__(self):
        self.connected = False
        self.server_name = ""
        self.frames_recv = 0
        self.bytes_recv = 0
        self.fps_actual = 0.0
        self.frame_size = (0, 0)
        self.last_latency_ms = 0.0
        self.last_error = ""


class CastClient(object):
    """Приёмник кадров. latest_frame хранит последний декодированный JPEG (bytes);
    GUI опрашивает его через poll_frame() с номером версии."""

    def __init__(self, cfg, log=None):
        self.cfg = dict(cfg)
        self.log = log or (lambda m: None)
        self.stats = ClientStats()
        self._stop = threading.Event()
        self._thread = None
        self._cs = None
        self._lock = threading.Lock()
        self._frame = None          # jpeg bytes
        self._frame_version = 0
        self._connected_evt = threading.Event()

    # ---------- управление ----------
    def start(self):
        if self.is_running():
            return False
        self._stop.clear()
        self._connected_evt.clear()
        self._thread = threading.Thread(target=self._run, name="SCET-Client",
                                        daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        cs = self._cs
        if cs is not None:
            cs.send_bye()
            cs.close()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=3)
        self._thread = None
        self.stats.connected = False

    def is_running(self):
        return self._thread is not None and not self._stop.is_set()

    def wait_connected(self, timeout=5.0):
        return self._connected_evt.wait(timeout)

    def send_param(self, **kw):
        """Изменить параметры трансляции на сервере на лету."""
        cs = self._cs
        if cs is not None and self.stats.connected:
            msg = {"t": "param"}
            msg.update(kw)
            try:
                cs.send(msg)
            except OSError:
                pass

    def poll_frame(self, last_version):
        """Вернуть (jpeg_bytes|None, version), если кадр новее last_version."""
        with self._lock:
            if self._frame_version > last_version:
                return self._frame, self._frame_version
            return None, last_version

    # ---------- цикл приёма ----------
    def _run(self):
        host = self.cfg.get("client_host") or self.cfg.get("host", "")
        port = int(self.cfg.get("port", 51234))
        while not self._stop.is_set():
            try:
                self._session(host, port)
            except (ConnectionError, OSError, ValueError) as e:
                self.stats.last_error = str(e)
                self.stats.connected = False
                self.log(u"Связь с %s потеряна: %s" % (host, e))
            if self._stop.is_set():
                break
            if not self.cfg.get("auto_reconnect", True):
                break
            self._stop.wait(2.0)   # пауза перед переподключением

    def _session(self, host, port):
        self.log(u"Подключение к %s:%d ..." % (host, port))
        sock = socket.create_connection((host, port), timeout=5)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        cs = CountedSocket(sock)
        self._cs = cs
        try:
            cs.send({
                "t": "hello",
                "role": "client",
                "hostname": socket.gethostname(),
                "screen": _screen_size(),
            })
            welcome = cs.recv(timeout=5)
            if not welcome or welcome.get("t") != "welcome":
                raise ConnectionError("unexpected handshake reply")
            self.stats.server_name = welcome.get("server", "")
            self.stats.connected = True
            self._connected_evt.set()
            self.log(u"Соединение установлено с %s." % self.stats.server_name)
            self._recv_loop(cs)
        finally:
            cs.close()
            self._cs = None
            self.stats.connected = False

    def _recv_loop(self, cs):
        times = []
        while not self._stop.is_set():
            msg = cs.recv(timeout=2.0)
            if msg is None:
                continue  # нет данных — ждём дальше
            t = msg.get("t")
            if t == "frame":
                seq, ts, jpeg = parse_frame_message(msg)
                with self._lock:
                    self._frame = jpeg
                    self._frame_version += 1
                self.stats.frames_recv += 1
                self.stats.bytes_recv = cs.bytes_recv
                self.stats.frame_size = (msg.get("w", 0), msg.get("h", 0))
                self.stats.last_latency_ms = max(
                    0.0, (time.time() - ts) * 1000.0)
                now = time.time()
                times.append(now)
                while times and now - times[0] > 1.0:
                    times.pop(0)
                self.stats.fps_actual = len(times)
            elif t == "bye":
                raise ConnectionError("server closed session")
            elif t == "pong":
                pass  # обрабатывается модулем nettest


def _screen_size():
    """Нативный размер основного экрана клиента (для информации серверу)."""
    try:
        import sys
        if sys.platform.startswith("win"):
            import ctypes
            u = ctypes.windll.user32
            u.SetProcessDPIAware()
            return [u.GetSystemMetrics(0), u.GetSystemMetrics(1)]
    except Exception:
        pass
    return [0, 0]
