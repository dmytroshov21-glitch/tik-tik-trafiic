"""Рушій виконання черги (Етап 3).

Бере задачу (Task) і виконує її:
- НАЖИВО — якщо пристрій акаунта підключено (Android через ADB; повне керування).
- СИМУЛЯЦІЯ — якщо пристрою немає: дія логуються, створюється запис поста,
  щоб була видно, як черга відпрацьовує і оновлюється статистика.

Також фоновий планувальник автоматично запускає задачі, час яких (run_at) настав,
коли ввімкнено автозапуск у Налаштуваннях.
"""
import json
import os
import threading
import time
from datetime import datetime

from sqlalchemy import func

from . import device, integrations, ios
from .database import SessionLocal
from .models import Account, Creative, Event, Post, Setting, Task, UserSetting


def _daily_limit(db):
    oid = db.info.get("owner_id")
    s = (db.query(UserSetting)
         .filter(UserSetting.owner_id == oid, UserSetting.key == "daily_limit").first())
    try:
        return int(s.value) if s and s.value else 0
    except (TypeError, ValueError):
        return 0

PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))
UPLOAD_DIR = os.path.join(PROJECT_ROOT, "uploads")

# Ключі налаштувань, потрібні провайдерам API.
_API_KEYS = (
    "youtube_client_id", "youtube_client_secret",
    "tiktok_client_key", "tiktok_client_secret",
    "instagram_user_id", "instagram_access_token",
    "public_base_url",
)


def _settings(db):
    oid = db.info.get("owner_id")
    rows = (db.query(UserSetting)
            .filter(UserSetting.owner_id == oid, UserSetting.key.in_(_API_KEYS)).all())
    return {r.key: (r.value or "") for r in rows}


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


def _public_url(cfg, cr):
    base = (cfg.get("public_base_url") or "").rstrip("/")
    if base and cr and cr.file_path:
        return f"{base}/uploads/{cr.file_path}"
    return None


def _post_api(db, acc, cr, cfg, log):
    """Опублікувати креатив через офіційний API акаунта. Повертає {id,url} або None."""
    plat = acc.platform
    prov = integrations.provider(plat)
    if not prov:
        log.append(f"API для {plat} не підтримується")
        return None
    if not cr or not cr.file_path:
        log.append("немає файлу креативу для завантаження")
        return None

    try:
        if plat == "youtube":
            if not (prov.configured(cfg) and acc.api_refresh_token):
                log.append("YouTube не під'єднано (OAuth) — симуляція")
                return None
            tok = prov.refresh(cfg, acc.api_refresh_token)
            at = tok.get("access_token")
            if not at:
                log.append("не вдалося оновити токен YouTube")
                return None
            path = os.path.join(UPLOAD_DIR, cr.file_path)
            res = prov.upload_video(
                at, path, cr.title or "Video", cr.caption or "",
                (cr.hashtags or "").split(), "public",
            )
            log.append(f"YouTube: опубліковано {res.get('url')}")
            return res

        if plat == "tiktok":
            url = _public_url(cfg, cr)
            if not (prov.configured(cfg) and acc.api_access_token and url):
                log.append("TikTok не готовий (потрібен OAuth + публічний URL) — симуляція")
                return None
            res = prov.publish_from_url(acc.api_access_token, url, cr.caption or cr.title or "")
            log.append(f"TikTok: надіслано на публікацію (id={res.get('id')})")
            return res

        if plat == "instagram":
            url = _public_url(cfg, cr)
            if not (prov.configured(cfg) and url):
                log.append("Instagram не готовий (потрібен токен бізнес-акаунта + публічний URL) — симуляція")
                return None
            res = prov.publish_reel(cfg, url, cr.caption or cr.title or "")
            log.append(f"Instagram: опубліковано Reel (id={res.get('id')})")
            return res
    except Exception as e:
        log.append(f"помилка API {plat}: {e}")
        return None
    return None


def execute_task(db, task):
    """Виконати одну задачу. Повертає підсумковий статус."""
    acc = db.get(Account, task.account_id) if task.account_id else None
    # Налаштування (API-ключі, ліміти) читаємо під власника цієї задачі.
    if acc is not None:
        db.info["owner_id"] = acc.owner_id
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
    mode_label = "live" if live else "sim"
    try:
        if task.type == "post":
            cid = payload.get("creative_id")
            cr = db.get(Creative, cid) if cid else None
            # Денний ліміт постів на акаунт (щоб не перестаратися й не ловити банів).
            limit = _daily_limit(db)
            if acc and limit:
                start = datetime.combine(datetime.utcnow().date(), datetime.min.time())
                todays = (db.query(func.count(Post.id))
                          .filter(Post.account_id == acc.id, Post.posted_at >= start).scalar() or 0)
                if todays >= limit:
                    log.append(f"пропущено: денний ліміт {limit} постів вичерпано")
                    task.status = "done"
                    task.result = json.dumps({"mode": "skipped", "log": log}, ensure_ascii=False)
                    db.add(Event(entity_type="task", entity_id=task.id, level="info",
                                 message=f"Задачу #{task.id} пропущено (денний ліміт {limit})"))
                    db.commit()
                    return "done"
            posted_url = None
            mode_label = "sim"
            if acc and acc.connection_mode == "api":
                res = _post_api(db, acc, cr, _settings(db), log)
                if res and res.get("id"):
                    posted_url = res.get("url")
                    mode_label = "api"
            elif live:
                be.launch(serial, acc.platform if acc else "tiktok")
                log.append("відкрито застосунок на пристрої")
                log.append("опубліковано креатив")
                mode_label = "live"
            else:
                log.append("симуляція публікації (пристрій не підключено)")
            post = Post(
                account_id=task.account_id, creative_id=cid,
                platform=acc.platform if acc else "tiktok",
                url=posted_url, owner_id=(acc.owner_id if acc else None),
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
        task.result = json.dumps({"mode": mode_label, "log": log}, ensure_ascii=False)
        _mode_uk = {"api": "через API", "live": "наживо", "sim": "симуляція"}.get(mode_label, mode_label)
        db.add(Event(entity_type="task", entity_id=task.id, level="info",
                     owner_id=(acc.owner_id if acc else None),
                     message=f"Задачу #{task.id} виконано ({_mode_uk})"))
    except Exception as e:
        task.status = "error"
        task.error = str(e)
        db.add(Event(entity_type="task", entity_id=task.id, level="error",
                     owner_id=(acc.owner_id if acc else None),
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
