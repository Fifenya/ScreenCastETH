# -*- coding: utf-8 -*-
"""Сервер (основной ПК — Asus FX80).

Ждёт подключения HP 530 на TCP-порт, захватывает выбранный монитор в его
нативном разрешении (без изменения масштаба экрана Asus) и транслирует JPEG-кадры.

Кадры генерируются в отдельном потоке; сеть не блокирует GUI.
"""

import socket
import threading
import time

from . import capture as cap
from .protocol import CountedSocket, make_frame_message


class ServerStats(object):
    def __init__(self):
        self.connected = False
        self.client_name = ""
        self.client_addr = ""
        self.frames_sent = 0
        self.bytes_sent = 0
        self.fps_actual = 0.0
        self.src_size = (0, 0)
        self.out_size = (0, 0)
        self.last_error = ""
        self.started_at = 0.0


class CastServer(object):
    """Одно активное клиентское подключение (HP 530 как второй монитор)."""

    def __init__(self, cfg, log=None):
        self.cfg = dict(cfg)
        self.log = log or (lambda m: None)
        self.stats = ServerStats()
        self._stop = threading.Event()
        self._thread = None
        self._sock = None
        self._client = None
        self._lock = threading.Lock()
        self.capturer = None

    # ---------- управление ----------
    def start(self):
        if self.is_running():
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="SCET-Server",
                                        daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        with self._lock:
            if self._client is not None:
                self._client.close()
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=3)
        self._thread = None
        self.stats.connected = False

    def is_running(self):
        return self._thread is not None and not self._stop.is_set()

    def update_params(self, cfg):
        """Горячее обновление fps/quality/scale/monitor без переподключения."""
        self.cfg.update(cfg)
        if self.capturer is not None:
            self.capturer.quality = int(self.cfg.get("quality", 70))
            self.capturer.scale = float(self.cfg.get("scale", 1.0))
            self.capturer.monitor_index = int(self.cfg.get("monitor_index", 1))
            self.capturer.mode = ("all" if self.cfg.get("capture_all")
                                  else "monitor")

    # ---------- рабочий цикл ----------
    def _run(self):
        port = int(self.cfg.get("port", 51234))
        host = self.cfg.get("host", "0.0.0.0")
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((host, port))
            srv.listen(1)
            srv.settimeout(1.0)
            self._sock = srv
            self.stats.started_at = time.time()
            self.log(u"Трансляция началась, ждём второй ноутбук (%s:%d)" % (host, port))
        except OSError as e:
            self.stats.last_error = str(e)
            self.log(u"Не получилось начать трансляцию: %s" % e)
            return

        try:
            while not self._stop.is_set():
                try:
                    conn, addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                self._serve_client(conn, addr)
        finally:
            try:
                srv.close()
            except OSError:
                pass
            self._sock = None
            self.stats.connected = False
            self.log(u"Трансляция остановлена.")

    def _serve_client(self, conn, addr):
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        conn.settimeout(None)
        cs = CountedSocket(conn)
        with self._lock:
            self._client = cs
        self.stats.connected = True
        self.stats.client_addr = "%s:%d" % addr
        self.log(u"Второй ноутбук подключился: %s:%d" % addr)

        capturer = cap.ScreenCapturer(
            monitor_index=self.cfg.get("monitor_index", 1),
            quality=self.cfg.get("quality", 70),
            scale=self.cfg.get("scale", 1.0),
            mode="all" if self.cfg.get("capture_all") else "monitor")
        self.capturer = capturer

        try:
            hello = cs.recv()
            if hello.get("t") != "hello":
                raise ConnectionError("expected hello")
            self.stats.client_name = hello.get("hostname", "")
            role = hello.get("role", "client")
            cs.send({
                "t": "welcome",
                "server": socket.gethostname(),
                "monitor": capturer.monitor_index,
                "fps": int(self.cfg.get("fps", 15)),
                "quality": int(self.cfg.get("quality", 70)),
            })
            if role == "probe":
                self._serve_probe(cs)
            else:
                self._stream_loop(cs, capturer)
        except (ConnectionError, OSError, ValueError) as e:
            self.stats.last_error = str(e)
            self.log(u"Связь прервалась: %s" % e)
        finally:
            self.capturer = None
            cs.send_bye()
            cs.close()
            with self._lock:
                self._client = None
            self.stats.connected = False
            self.log(u"Второй ноутбук отключился.")

    def _stream_loop(self, cs, capturer):
        seq = 0
        frame_times = []
        last_ctrl_poll = time.time()

        while not self._stop.is_set():
            fps = max(1, int(self.cfg.get("fps", 15)))
            interval = 1.0 / fps
            t0 = time.time()

            # неблокично проверить управляющие сообщения клиента
            if t0 - last_ctrl_poll > 0.25:
                last_ctrl_poll = t0
                try:
                    msg = cs.recv(timeout=0.01)
                except (ConnectionError, OSError):
                    return
                if msg and msg.get("t") == "param":
                    for k in ("fps", "quality", "scale"):
                        if k in msg:
                            self.cfg[k] = msg[k]
                    self.update_params({})

            try:
                jpeg, sw, sh, ow, oh = capturer.capture_jpeg()
            except Exception as e:
                self.log(u"Не удалось снять экран: %s" % e)
                time.sleep(0.2)
                continue

            if self.cfg.get("send_cursor"):
                pos = cap.get_cursor_pos()
                if pos is not None:
                    # координаты курсора -> в систему захваченного монитора
                    pass  # упрощённая версия: курсор виден на скриншоте GDI

            seq += 1
            cs.send(make_frame_message(seq, jpeg, monitor_w=sw, monitor_h=sh))
            self.stats.frames_sent += 1
            self.stats.bytes_sent = cs.bytes_sent
            self.stats.src_size = (sw, sh)
            self.stats.out_size = (ow, oh)

            now = time.time()
            frame_times.append(now)
            while frame_times and now - frame_times[0] > 1.0:
                frame_times.pop(0)
            self.stats.fps_actual = len(frame_times)

            elapsed = time.time() - t0
            sleep = interval - elapsed
            if sleep > 0:
                self._stop.wait(sleep)

    def _serve_probe(self, cs):
        """Режим теста подключения: отвечаем pong на ping, без видеопотока."""
        while not self._stop.is_set():
            try:
                msg = cs.recv(timeout=15.0)
            except (ConnectionError, OSError):
                return
            if msg is None:
                continue
            t = msg.get("t")
            if t == "ping":
                cs.send({"t": "pong", "seq": msg.get("seq", 0)})
            elif t in ("bye", "hello"):
                return
