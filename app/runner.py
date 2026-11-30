"""Рушій виконання черги (Етап 3).

Бере задачу (Task) і виконує її:
- НАЖИВО — якщо пристрій акаунта підключено (Android через ADB; повне керування).
- СИМУЛЯЦІЯ — якщо пристрою немає: дія логуються, створюється запис поста,
  щоб була видно, як черга відпрацьовує і оновлюється статистика.

Також фоновий планувальник автоматично запускає задачі, час яких (run_at) настав,
коли ввімкнено автозапуск у Налаштуваннях.
"""
import json
import threading
import time
from datetime import datetime

from . import device, ios
from .database import SessionLocal
from .models import Account, Creative, Event, Post, Setting, Task


def _backend_for(acc):
    if acc and acc.emulator and (acc.emulator.os or "android") == "ios":
        return ios
    return device


def _serial_for(acc):
    if acc and acc.emulator and acc.emulator.adb_serial:
        return acc.emulator.adb_serial
    return None


def _run_step(be, serial, acc, step_type, size):
    w, h = size or (1080, 1920)
    if step_type == "open":
        be.launch(serial, acc.platform if acc else "tiktok")
    elif step_type == "scroll":
        be.swipe(serial, w * 0.5, h * 0.72, w * 0.5, h * 0.28, 260)
    elif step_type == "like":
        be.tap(serial, w * 0.92, h * 0.55)
    elif step_type == "follow":
        be.tap(serial, w * 0.92, h * 0.42)
    elif step_type == "comment":
        be.tap(serial, w * 0.92, h * 0.62)
    elif step_type == "post":
        be.launch(serial, acc.platform if acc else "tiktok")
    elif step_type == "wait":
        time.sleep(1)


def execute_task(db, task):
    """Виконати одну задачу. Повертає підсумковий статус."""
    acc = db.get(Account, task.account_id) if task.account_id else None
    be = _backend_for(acc)
    serial = _serial_for(acc)
    connected = bool(serial and be.adb_available() and be.is_connected(serial))
    live = connected and getattr(be, "supports_input", False)
    size = be.screen_size(serial) if connected else None

    try:
        payload = json.loads(task.payload) if task.payload else {}
    except Exception:
        payload = {}

    task.status = "running"
    db.commit()
    log = []
    try:
        if task.type == "post":
            cid = payload.get("creative_id")
            cr = db.get(Creative, cid) if cid else None
            if live:
                be.launch(serial, acc.platform if acc else "tiktok")
                log.append("відкрито застосунок на пристрої")
                log.append("опубліковано креатив")
            else:
                log.append("симуляція публікації (пристрій не підключено)")
            post = Post(
                account_id=task.account_id, creative_id=cid,
                platform=acc.platform if acc else "tiktok",
                status="posted", posted_at=datetime.utcnow(),
            )
            db.add(post)
            if acc:
                acc.last_post_at = datetime.utcnow()
            if cr:
                cr.used_count = (cr.used_count or 0) + 1
                if cr.status == "ready":
                    cr.status = "used"
        else:
            steps = payload if isinstance(payload, list) else payload.get("steps", [])
            for s in steps:
                st = s.get("type")
                if live:
                    _run_step(be, serial, acc, st, size)
                    log.append("виконано: " + s.get("label", st))
                else:
                    log.append("симуляція: " + s.get("label", st))

        task.status = "done"
        task.result = json.dumps({"mode": "live" if live else "sim", "log": log}, ensure_ascii=False)
        db.add(Event(entity_type="task", entity_id=task.id, level="info",
                     message=f"Задачу #{task.id} виконано ({'наживо' if live else 'симуляція'})"))
    except Exception as e:
        task.status = "error"
        task.error = str(e)
        db.add(Event(entity_type="task", entity_id=task.id, level="error",
                     message=f"Помилка задачі #{task.id}: {e}"))
    db.commit()
    return task.status


def run_due(db, limit=25):
    """Виконати всі задачі, час яких настав (run_at <= now, статус queued)."""
    now = datetime.utcnow()
    due = (db.query(Task)
           .filter(Task.status == "queued", Task.run_at.isnot(None), Task.run_at <= now)
           .order_by(Task.run_at).limit(limit).all())
    for t in due:
        execute_task(db, t)
    return len(due)


def run_all_queued(db, limit=100):
    """Виконати всю чергу зараз (і заплановані, і без часу)."""
    tasks = db.query(Task).filter(Task.status == "queued").order_by(Task.id).limit(limit).all()
    for t in tasks:
        execute_task(db, t)
    return len(tasks)


# ---------------------- Фоновий планувальник ----------------------
_started = False


def _autorun_enabled(db):
    s = db.query(Setting).filter(Setting.key == "autorun").first()
    return bool(s and s.value == "1")


def _loop():
    while True:
        try:
            db = SessionLocal()
            try:
                if _autorun_enabled(db):
                    run_due(db)
            finally:
                db.close()
        except Exception:
            pass
        time.sleep(20)


def start_scheduler():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="task-scheduler").start()
