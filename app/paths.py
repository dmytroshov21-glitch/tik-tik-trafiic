"""Стабільні шляхи даних — працюють і при звичайному запуску, і в зібраному .app.

У режимі розробки дані лежать у корені проєкту (як раніше). У зібраному
застосунку (PyInstaller, sys.frozen) — у теці користувача, щоб зберігалися
між запусками й оновленнями, а не в тимчасовому бандлі.
"""
import os
import sys

APP_NAME = "ArbitrageOrganika"


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def data_dir():
    if is_frozen():
        if sys.platform == "darwin":
            base = os.path.expanduser(f"~/Library/Application Support/{APP_NAME}")
        elif os.name == "nt":
            base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
        else:
            base = os.path.expanduser(f"~/.local/share/{APP_NAME}")
    else:
        # Корінь проєкту (…/tik tik trafiic)
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(base, exist_ok=True)
    return base
