"""Автентифікація — хеш паролів (PBKDF2) і підписані сесійні cookie.

Лише стандартна бібліотека: жодних зовнішніх залежностей. Паролі зберігаються
тільки як PBKDF2-хеш (ніколи у відкритому вигляді).
"""
import base64
import hashlib
import hmac
import os

_ITERS = 200_000
COOKIE = "ao_session"


def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERS)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password, stored):
    try:
        salt_b64, dk_b64 = (stored or "").split("$", 1)
        salt = base64.b64decode(salt_b64)
        dk = base64.b64decode(dk_b64)
        test = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERS)
        return hmac.compare_digest(test, dk)
    except Exception:
        return False


def sign_session(user_id, secret):
    uid = str(user_id)
    sig = hmac.new(secret.encode(), uid.encode(), hashlib.sha256).hexdigest()
    return f"{uid}.{sig}"


def read_session(value, secret):
    try:
        uid, sig = (value or "").rsplit(".", 1)
        expected = hmac.new(secret.encode(), uid.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, sig):
            return int(uid)
    except Exception:
        pass
    return None
