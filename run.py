# -*- coding: utf-8 -*-
"""ScreenCastETH — второй монитор по Ethernet.

Asus FX80 (сервер, захват без изменения масштаба) -> CAT5e UTP -> HP ProBook 530
(клиент, изображение подгоняется под экран HP). Windows 8.1+.

Запуск GUI (обе роли, для разработки):  python run.py
Отдельные приложения:  python run_server.py (Asus) | python run_client.py (HP)
CLI:         python run.py --server | --client IP | --test [IP]
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from screencasteth.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
