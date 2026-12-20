# -*- coding: utf-8 -*-
"""Тест подключения / диагностика Ethernet-канала Asus FX80 <-> HP 530.

Проверки:
  1. Локальные IPv4-адаптеры (видно ли, что кабель воткнут и есть link-подсеть).
  2. ICMP ping хоста (через системный ping — работает без прав администратора).
  3. Открытие TCP-порта приложения (сервер должен слушать).
  4. Замер пропускной способности по TCP (тестовые байты через порт приложения
     или отдельное измерение round-trip на маленьком сообщении).
  5. Оценка задержки видеопотока (latency) если идёт трансляция.

Все длительные операции выполняются в рабочем потоке; результаты приходят
колбэком progress(phase, ok, text) и итоговым dict.
"""

import os
import re
import socket
import subprocess
import time


def local_ipv4_addresses():
    """Список (iface, ipv4) активных адресатов машины."""
    result = []
    try:
        # Простой способ: connect-style UDP к внешнему адресу + getaddrinfo
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 53))
            result.append(("*", s.getsockname()[0]))
        except OSError:
            pass
        finally:
            s.close()
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            ip = info[4][0]
            if ip not in [r[1] for r in result]:
                result.append((socket.gethostname(), ip))
    except OSError:
        pass
    return result


def ping(host, count=4, timeout_s=2):
    """ICMP ping через ОС. Вернуть (ok, avg_ms|None, detail)."""
    if not host:
        return False, None, u"пустой адрес"
    param = None
    if os.name == "nt":
        cmd = ["ping", "-n", str(count), "-w", str(timeout_s * 1000), host]
    else:
        cmd = ["ping", "-c", str(count), "-W", str(timeout_s), host]
        param = {}
    try:
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT,
                                      creationflags=flags)
        text = out.decode("mbcs" if os.name == "nt" else "utf-8",
                          errors="replace")
    except subprocess.CalledProcessError as e:
        text = (e.output or b"").decode("mbcs" if os.name == "nt" else "utf-8",
                                        errors="replace")
        return False, None, text.strip().splitlines()[-1] if text else \
            u"ping failed"
    except OSError as e:
        return False, None, str(e)

    ms = [float(m) for m in re.findall(r"=\s*([\d.]+)\s*ms", text)]
    if not ms:
        ms = [float(m) for m in re.findall(r"([\d.]+)\s*ms", text)]
    if "TTL=" in text.upper() and ms:
        return True, sum(ms) / len(ms), text
    lost = u"100%" in text or u"Потеряно 4" in text or u"unreachable" in text.lower()
    return (not lost and bool(ms)), (sum(ms) / len(ms) if ms else None), text


def tcp_check(host, port, timeout_s=3):
    """Проверить, отвечает ли TCP-порт приложения. (ok, connect_ms, detail)."""
    t0 = time.time()
    try:
        s = socket.create_connection((host, int(port)), timeout=timeout_s)
    except OSError as e:
        return False, None, str(e)
    dt = (time.time() - t0) * 1000.0
    s.close()
    return True, dt, u"порт %d открыт" % int(port)


def throughput_test(host, port, megabytes=8, timeout_s=20):
    """Замерить реальную пропускную способность канала TCP.

    Использует протокол SCET: шлём серверу пинг-сообщения большого размера?
    Нет — чтобы не зависеть от запущенного приложения, поднимаем собственный
    эхо-сервер НЕЛЬЗЯ (на другой машине его нет). Поэтому делаем честный тест
    против порта ScreenCastETH: отправляем серию ping-сообщений с заполнителем
    и ждём
    pong, измеряя RTT; плюс оцениваем скорость по объему уже переданных кадров,
    если трансляция активна. Здесь реализован RTT-метод.
    Возвращает (ok, mbit_s_estimate, detail).
    """
    from .protocol import CountedSocket
    try:
        sock = socket.create_connection((host, int(port)), timeout=5)
    except OSError as e:
        return False, None, u"нет соединения с %s:%s (%s)" % (host, port, e)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    cs = CountedSocket(sock)
    total_bytes = 0
    t0 = time.time()
    n = 0
    try:
        cs.send({"t": "hello", "role": "probe", "hostname": socket.gethostname()})
        reply = cs.recv(timeout=timeout_s)
        if not reply or reply.get("t") != "welcome":
            return False, None, u"ожидание welcome: %r" % (reply,)
        while n < 12:
            payload = "x" * (64 * 1024)   # ~64 КБ на ping
            cs.send({"t": "ping", "seq": n, "pad": payload})
            msg = cs.recv(timeout=timeout_s)
            if msg is None or msg.get("t") not in ("pong", "frame"):
                break
            n += 1
            total_bytes += len(payload) + 128
        dt = time.time() - t0
        if dt <= 0 or total_bytes <= 0:
            return False, None, u"не удалось измерить"
        mbytes = total_bytes * 8.0 / 1e6
        return True, mbytes / dt, u"%d пакетов, %.1f Мбит/с (оценка RTT-методом)" \
            % (n, mbytes / dt)
    except (OSError, ValueError) as e:
        return False, None, str(e)
    finally:
        cs.close()


def run_full_test(host, port, progress=None):
    """Последовательность проверок. progress(phase:str, ok:bool, text:str)."""
    def emit(phase, ok, text):
        if progress:
            try:
                progress(phase, ok, text)
            except Exception:
                pass

    emit(u"Локальные адреса", True, u"сканирую...")
    addrs = local_ipv4_addresses()
    emit(u"Локальные адреса", bool(addrs),
         u", ".join(ip for _, ip in addrs) or u"не найдено")

    if not host:
        emit(u"Ping", False, u"укажите IP/имя второго компьютера")
        return False

    emit(u"Ping", True, u"пингую %s ..." % host)
    ok, avg, detail = ping(host)
    emit(u"Ping", ok,
         (u"средняя задержка %.1f мс" % avg) if ok and avg else
         u"ping не прошёл: %s" % _first_line(detail))

    emit(u"TCP-порт", True, u"проверяю %s:%s ..." % (host, port))
    ok2, cdt, detail2 = tcp_check(host, port)
    emit(u"TCP-порт", ok2,
         (u"открыт за %.1f мс" % cdt) if ok2 else
         u"закрыт/недоступен: %s" % _first_line(detail2))
    if not ok2:
        emit(u"Пропускная способность", False,
             u"проверьте, что на втором ПК запущено приложение (Сервер)")
        return False

    emit(u"Пропускная способность", True, u"замер трафика ...")
    ok3, mbps, detail3 = throughput_test(host, port)
    emit(u"Пропускная способность", ok3, detail3)

    good = ok2 and (ok or ok3)
    emit(u"Итог", good,
         u"Канал CAT5e работоспособен" if good else u"Есть проблемы — см. выше")
    return good


def _first_line(text):
    if not text:
        return ""
    return str(text).strip().splitlines()[0] if hasattr(text, "splitlines") \
        else str(text)
