"""Міст до реального пристрою/емулятора через ADB (Етап 2).

Знімає екран (`adb screencap`) і шле введення (`adb input`) — тап, свайп, текст,
кнопки, запуск застосунку. Працює з будь-яким adb-пристроєм: емулятор
(Android Studio AVD, Genymotion, BlueStacks, LDPlayer/MEmu через adb connect)
або реальний Android-телефон по USB з увімкненим USB-debugging.

Якщо adb не встановлено або пристрій не підключено — функції повертають
None/False (UI показує статус і інструкцію), нічого не ламається.
"""
import os
import shutil
import subprocess

# Пакети застосунків для швидкого запуску
PACKAGES = {
    "tiktok": "com.zhiliaoapp.musically",
    "tiktok_alt": "com.ss.android.ugc.trill",
    "youtube": "com.google.android.youtube",
    "instagram": "com.instagram.android",
}

# Коди кнопок
KEYCODES = {"home": 3, "back": 4, "recents": 187, "enter": 66, "power": 26}


def _find_adb():
    env = os.environ.get("ADB_PATH")
    if env and os.path.exists(env):
        return env
    found = shutil.which("adb")
    if found:
        return found
    for p in (
        os.path.expanduser("~/platform-tools/adb"),
        os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
        "/usr/local/bin/adb",
        "/opt/homebrew/bin/adb",
    ):
        if os.path.exists(p):
            return p
    return None


ADB = _find_adb()
OS = "android"
TOOL = "ADB"
supports_input = True  # Android можна повноцінно керувати


def adb_available():
    return ADB is not None


def _run(args, serial=None, timeout=12, binary=False):
    if not ADB:
        return None
    cmd = [ADB]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if r.returncode != 0:
            return None
        return r.stdout if binary else r.stdout.decode(errors="replace").strip()
    except Exception:
        return None


def list_devices():
    out = _run(["devices"], timeout=6)
    if out is None:
        return []
    devices = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    return devices


def connect(serial):
    """Для мережевих емуляторів, напр. 127.0.0.1:5555."""
    return _run(["connect", serial], timeout=10)


def disconnect(serial):
    """Розірвати мережеве ADB-зʼєднання (для хмарних/мережевих телефонів)."""
    return _run(["disconnect", serial], timeout=8)


def is_connected(serial):
    return bool(serial) and serial in list_devices()


def device_model(serial):
    return _run(["shell", "getprop", "ro.product.model"], serial=serial, timeout=6)


def screen_size(serial):
    out = _run(["shell", "wm", "size"], serial=serial, timeout=6)
    if out and "x" in out:
        try:
            part = out.split(":")[-1].strip()
            w, h = part.split("x")
            return int(w), int(h)
        except Exception:
            return None
    return None


def screencap(serial):
    """PNG-байти поточного екрана."""
    return _run(["exec-out", "screencap", "-p"], serial=serial, timeout=15, binary=True)


def tap(serial, x, y):
    return _run(["shell", "input", "tap", str(int(x)), str(int(y))], serial=serial, timeout=8)


def swipe(serial, x1, y1, x2, y2, ms=300):
    return _run(
        ["shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(ms))],
        serial=serial, timeout=8,
    )


def keyevent(serial, name):
    code = KEYCODES.get(name)
    if code is None:
        return None
    return _run(["shell", "input", "keyevent", str(code)], serial=serial, timeout=8)


def input_text(serial, text):
    safe = (text or "").replace(" ", "%s")
    return _run(["shell", "input", "text", safe], serial=serial, timeout=8)


def launch(serial, app):
    package = PACKAGES.get(app, app)
    return _run(
        ["shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"],
        serial=serial, timeout=15,
    )
