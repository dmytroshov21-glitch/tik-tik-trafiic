"""Перевірка підключення проксі — TCP-конект із заміром затримки.

Без зовнішніх залежностей. За бажання можна додати перевірку наскрізного HTTP,
але TCP-конект дає швидкий і надійний сигнал живості проксі.
"""
import socket
import time


def check(host, port, timeout=6.0):
    """Повертає {ok, latency_ms, health, error}."""
    if not host or not port:
        return {"ok": False, "latency_ms": None, "health": "unknown", "error": "немає host/port"}
    start = time.time()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            pass
        ms = int((time.time() - start) * 1000)
        health = "ok" if ms < 800 else ("slow" if ms < 2500 else "slow")
        return {"ok": True, "latency_ms": ms, "health": health, "error": None}
    except Exception as e:
        return {"ok": False, "latency_ms": None, "health": "dead", "error": str(e)}
