# -*- coding: utf-8 -*-
"""Протокол SCET/1 (ScreenCast Ethernet Transport).

Каждое сообщение: 4-байтовый big-endian заголовок длины JSON + сам JSON.
После рукопожатия сервер шлёт кадры, клиент — ACK и управляющие сообщения.

Типы сообщений (JSON):
  hello      : рукопожатие (роль, версия, разрешение, имя хоста)
  welcome    : ответ сервера (поддерживаемые режимы)
  frame      : JPEG-кадр (base64) + seq + таймстемп
  ack        : подтверждение приёма кадра клиентом
  param      : изменение параметра на лету (fps, quality, mode)
  ping/pong  : тест подключения / измерение задержки
  bye        : корректное завершение сессии
"""

import json
import socket
import struct
import threading
import time

MAGIC = b"SCET"
VERSION = 1
HEADER_LEN_SIZE = 4
MAX_MSG_SIZE = 32 * 1024 * 1024  # 32 МБ запас на кадр 1920x1080 JPEG


class ProtocolError(Exception):
    pass


def send_msg(sock, obj):
    """Отправить JSON-сообщение атомарно (под защитой лока сокета)."""
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_MSG_SIZE:
        raise ProtocolError("message too large: %d bytes" % len(data))
    sock.sendall(struct.pack(">I", len(data)) + data)


def recv_exact(sock, n):
    """Принять ровно n байт или упасть."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(n - len(buf), 65536))
        if not chunk:
            raise ConnectionError("connection closed by peer")
        buf.extend(chunk)
    return bytes(buf)


def recv_msg(sock):
    """Принять одно JSON-сообщение."""
    (length,) = struct.unpack(">I", recv_exact(sock, HEADER_LEN_SIZE))
    if length > MAX_MSG_SIZE:
        raise ProtocolError("frame too large: %d" % length)
    return json.loads(recv_exact(sock, length).decode("utf-8"))


def make_frame_message(seq, jpeg_bytes, ts=None, monitor_w=0, monitor_h=0):
    """Собрать сообщение с кадром (JPEG передаётся base64)."""
    import base64
    return {
        "t": "frame",
        "v": VERSION,
        "seq": seq,
        "ts": ts if ts is not None else time.time(),
        "w": monitor_w,
        "h": monitor_h,
        "len": len(jpeg_bytes),
        "d": base64.b64encode(jpeg_bytes).decode("ascii"),
    }


def parse_frame_message(msg):
    """Распаковать сообщение кадра -> (seq, ts, jpeg_bytes)."""
    import base64
    if msg.get("t") != "frame":
        raise ProtocolError("not a frame message")
    return msg["seq"], msg.get("ts", 0), base64.b64decode(msg["d"])


class CountedSocket:
    """Обёртка сокета: lock для конкурентной записи + счётчики трафика."""

    def __init__(self, sock):
        self.sock = sock
        self._lock = threading.Lock()
        self.bytes_sent = 0
        self.bytes_recv = 0

    def send(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        payload = struct.pack(">I", len(data)) + data
        with self._lock:
            self.sock.sendall(payload)
            self.bytes_sent += len(payload)

    def recv(self, timeout=None):
        """Принять сообщение; timeout (сек) — для опроса управления.

        Возвращает None, если за время timeout данных нет."""
        old = self.sock.gettimeout()
        try:
            self.sock.settimeout(timeout)
            (length,) = struct.unpack(
                ">I", recv_exact(self.sock, HEADER_LEN_SIZE))
        except socket.timeout:
            self.sock.settimeout(old)
            return None
        if length > MAX_MSG_SIZE:
            raise ProtocolError("frame too large: %d" % length)
        data = recv_exact(self.sock, length)
        self.bytes_recv += HEADER_LEN_SIZE + len(data)
        self.sock.settimeout(old)
        return json.loads(data.decode("utf-8"))

    def send_bye(self):
        try:
            self.send({"t": "bye"})
        except OSError:
            pass

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
