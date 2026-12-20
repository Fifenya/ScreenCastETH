# -*- coding: utf-8 -*-
"""ScreenCastETH Client — приложение для HP ProBook 530 (второй монитор,
принимает и показывает изображение). Запуск: python run_client.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from screencasteth.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(role="client"))
