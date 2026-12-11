"""Десктоп-режим — застосунок як ПРОГРАМА (нативне вікно), а не сайт.

Запуск:
    python desktop.py            (або  .venv/bin/python desktop.py)

Що робить:
- піднімає локальний сервер у фоновому потоці (нічого не треба відкривати в браузері);
- відкриває нативне вікно з інтерфейсом;
- вмикає автозапуск черги — фоновий планувальник сам виконує задачі за розкладом
  (постинг тощо), тобто програма працює автоматично 24/7, поки відкрита.

Для «подвійний клік → запустилось» застосунок пакується в один файл через PyInstaller
(див. BUILD.md).
"""
import socket
import threading
import time

HOST = "127.0.0.1"
PORT = 8000


def _port_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _free_port(host=HOST, preferred=PORT):
    """Повернути вільний порт: спершу preferred, інакше будь-який вільний."""
    if not _port_open(host, preferred):
        return preferred
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind((host, 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _enable_autorun():
    """Увімкнути автоматичне виконання черги (програма працює сама)."""
    try:
        from app.database import SessionLocal
        from app.models import Setting
        db = SessionLocal()
        try:
            s = db.query(Setting).filter(Setting.key == "autorun").first()
            if s:
                s.value = "1"
            else:
                db.add(Setting(key="autorun", value="1"))
            db.commit()
        finally:
            db.close()
    except Exception:
        pass


def start_server(host=HOST, port=PORT, wait=True):
    """Підняти сервер у фоновому потоці. Повертає об'єкт сервера."""
    import uvicorn
    from app.main import app

    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    if wait:
        for _ in range(100):
            if _port_open(host, port):
                break
            time.sleep(0.1)
    return server


def main():
    import sys
    _enable_autorun()
    # Серверний режим (без вікна): для веб-доступу або перевірки збірки.
    server_only = "--server" in sys.argv or os.environ.get("AO_NO_WINDOW") == "1"
    port = _free_port()
    start_server(port=port)
    url = f"http://{HOST}:{port}"
    print(f"Застосунок запущено: {url}", flush=True)
    if server_only:
        while True:
            time.sleep(3600)
    try:
        import webview
    except ImportError:
        print("Для вікна-програми встанови pywebview:  pip install pywebview")
        print(f"Поки що інтерфейс доступний за адресою {url}")
        # Тримаємо процес живим, щоб фонова автоматика працювала.
        while True:
            time.sleep(3600)
    webview.create_window("Арбітраж органіки", url, width=1280, height=860)
    webview.start()


if __name__ == "__main__":
    main()
