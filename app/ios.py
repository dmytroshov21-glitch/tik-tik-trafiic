"""Міст до iPhone/iPad через Apple-інструменти (Етап 2, iOS-гілка).

Показ екрана:
- iPhone Simulator  → `xcrun simctl io <udid> screenshot`
- Реальний iPhone   → libimobiledevice (`idevicescreenshot`) — якщо встановлено

Керування діями (тап/свайп) на iOS НЕ робиться простим CLI — потрібен
WebDriverAgent + Appium + Xcode. Це Етап 2b. Тому supports_input = False:
UI показує екран і статус, але кнопки керування позначає як недоступні.

Інтерфейс навмисно дзеркалить app/device.py, щоб main.py міг обирати бекенд
за ОС пристрою без змін у логіці.
"""
import os as _os
import re
import shutil
import subprocess
import tempfile

OS = "ios"
TOOL = "simctl / libimobiledevice"
supports_input = False  # повне керування iOS — Етап 2b (WebDriverAgent)


def _xcrun():
    return shutil.which("xcrun")


def _simctl_ok():
    x = _xcrun()
    if not x:
        return False
    try:
        r = subprocess.run([x, "simctl", "help"], capture_output=True, timeout=8)
        return r.returncode == 0
    except Exception:
        return False


SIMCTL = _simctl_ok()
IDEVICE = shutil.which("idevicescreenshot")
ADB = _xcrun() if SIMCTL else IDEVICE  # лише для показу шляху інструмента в статусі


def adb_available():
    """Назва для сумісності з device.py: чи є хоч якийсь iOS-інструмент."""
    return SIMCTL or bool(IDEVICE)


def _simctl(args, timeout=15):
    x = _xcrun()
    if not x:
        return None
    try:
        r = subprocess.run([x, "simctl"] + args, capture_output=True, timeout=timeout)
        if r.returncode != 0:
            return None
        return r.stdout.decode(errors="replace").strip()
    except Exception:
        return None


def list_devices():
    ids = []
    if SIMCTL:
        out = _simctl(["list", "devices", "booted"])
        if out:
            ids += re.findall(r"\(([0-9A-Fa-f-]{36})\)", out)
    if IDEVICE:
        try:
            r = subprocess.run([shutil.which("idevice_id") or "idevice_id", "-l"],
                               capture_output=True, timeout=6)
            if r.returncode == 0:
                ids += [u.strip() for u in r.stdout.decode().splitlines() if u.strip()]
        except Exception:
            pass
    return ids


def is_connected(serial):
    return bool(serial) and serial in list_devices()


def device_model(serial):
    if SIMCTL:
        out = _simctl(["list", "devices"])
        if out:
            for line in out.splitlines():
                if serial in line:
                    return line.strip().split("(")[0].strip()
    return "iPhone"


def screen_size(serial):
    return None


def screencap(serial):
    """PNG-байти екрана (симулятор через simctl, реальний через idevicescreenshot)."""
    fd, path = tempfile.mkstemp(suffix=".png")
    _os.close(fd)
    try:
        ok = False
        if SIMCTL:
            if _simctl(["io", serial, "screenshot", path], timeout=15) is not None:
                ok = True
        if not ok and IDEVICE:
            try:
                r = subprocess.run([IDEVICE, "-u", serial, path], capture_output=True, timeout=15)
                ok = r.returncode == 0
            except Exception:
                ok = False
        if ok and _os.path.exists(path) and _os.path.getsize(path) > 0:
            with open(path, "rb") as f:
                return f.read()
        return None
    finally:
        try:
            _os.remove(path)
        except Exception:
            pass


def connect(serial):
    # Симулятор піднімається через Xcode/Simulator; реальний — підключенням кабелю.
    return None


# iOS-введення поки не підтримується (потрібен WebDriverAgent) — Етап 2b
def tap(*a, **k):
    return None


def swipe(*a, **k):
    return None


def keyevent(*a, **k):
    return None


def input_text(*a, **k):
    return None


def launch(serial, app):
    bundles = {
        "tiktok": "com.zhiliaoapp.musically",
        "youtube": "com.google.ios.youtube",
        "instagram": "com.burbn.instagram",
    }
    bundle = bundles.get(app, app)
    if SIMCTL:
        return _simctl(["launch", serial, bundle], timeout=12)
    return None
