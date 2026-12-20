# -*- coding: utf-8 -*-
"""ScreenCastETH Server — приложение для Asus FX80 (основной ПК, источник
изображения). Запуск: python run_server.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from screencasteth.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(role="server"))
