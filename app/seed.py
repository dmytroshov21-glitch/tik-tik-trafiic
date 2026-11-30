"""Демо-дані, щоб одразу побачити живий дашборд.

Запуск:  .venv/bin/python -m app.seed
Безпечно: нічого не робить, якщо акаунти вже є.
"""
from datetime import datetime, timedelta

from .database import Base, SessionLocal, engine
from .models import (
    Account,
    Creative,
    Emulator,
    Event,
    Machine,
    Offer,
    Post,
    Proxy,
)

Base.metadata.create_all(bind=engine)


def run():
    db = SessionLocal()
    if db.query(Account).count() > 0:
        print("Дані вже є — пропускаю сідер.")
        db.close()
        return

    m1 = Machine(name="ПК-1", host="localhost", capacity=15, status="online")
    db.add(m1)
    db.flush()

    emus = [
        Emulator(name="LD-01", type="LDPlayer", machine_id=m1.id, adb_serial="127.0.0.1:5555", status="online"),
        Emulator(name="LD-02", type="LDPlayer", machine_id=m1.id, adb_serial="127.0.0.1:5557", status="running"),
        Emulator(name="LD-03", type="MEmu", machine_id=m1.id, adb_serial="127.0.0.1:5559", status="offline"),
    ]
    db.add_all(emus)

    proxies = [
        Proxy(type="mobile", host="10.0.0.11", port=8000, geo="UA", status="assigned", health="ok"),
        Proxy(type="mobile", host="10.0.0.12", port=8000, geo="US", status="assigned", health="ok"),
        Proxy(type="residential", host="10.0.0.13", port=8080, geo="PL", status="free", health="unknown"),
    ]
    db.add_all(proxies)

    offers = [
        Offer(name="Dating US", vertical="dating", payout=2.5, tracking_link="https://track.example/dating"),
        Offer(name="Crypto App", vertical="crypto", payout=6.0, tracking_link="https://track.example/crypto"),
    ]
    db.add_all(offers)

    creatives = [
        Creative(title="Нарізка стріму #1", source="twitch", status="ready", niche="геймінг", caption="Дивись до кінця 😅", hashtags="#fyp #twitch"),
        Creative(title="Нарізка стріму #2", source="twitch", status="ready", niche="геймінг", caption="Він не очікував цього", hashtags="#viral #game"),
        Creative(title="AI-ролик #1", source="власне", status="used", niche="крипта", caption="Як це працює", hashtags="#crypto"),
    ]
    db.add_all(creatives)
    db.flush()

    accounts = [
        Account(platform="tiktok", username="@gamer_clips_ua", status="active", warmup_stage="ready",
                niche="геймінг", emulator_id=emus[0].id, proxy_id=proxies[0].id, offer_id=offers[0].id,
                last_post_at=datetime.utcnow() - timedelta(hours=3)),
        Account(platform="tiktok", username="@viral_moments7", status="warming", warmup_stage="day2",
                niche="геймінг", emulator_id=emus[1].id, proxy_id=proxies[1].id),
        Account(platform="youtube", username="@shorts_crypto", status="active", warmup_stage="ready",
                niche="крипта", offer_id=offers[1].id,
                last_post_at=datetime.utcnow() - timedelta(hours=8)),
        Account(platform="instagram", username="@reels_daily", status="new", warmup_stage="none", niche="розваги"),
        Account(platform="tiktok", username="@banned_test", status="banned", warmup_stage="ready", niche="крипта"),
    ]
    db.add_all(accounts)
    db.flush()

    posts = [
        Post(account_id=accounts[0].id, creative_id=creatives[0].id, offer_id=offers[0].id, platform="tiktok",
             url="https://tiktok.com/@gamer_clips_ua/video/1", status="posted",
             views=48200, likes=3100, comments=210, shares=640, clicks=320, leads=12, revenue=30.0,
             posted_at=datetime.utcnow() - timedelta(hours=3)),
        Post(account_id=accounts[0].id, creative_id=creatives[1].id, offer_id=offers[0].id, platform="tiktok",
             url="https://tiktok.com/@gamer_clips_ua/video/2", status="posted",
             views=12800, likes=740, comments=45, shares=90, clicks=74, leads=3, revenue=7.5,
             posted_at=datetime.utcnow() - timedelta(hours=20)),
        Post(account_id=accounts[2].id, creative_id=creatives[2].id, offer_id=offers[1].id, platform="youtube",
             url="https://youtube.com/shorts/abc", status="posted",
             views=9100, likes=510, comments=33, shares=60, clicks=88, leads=6, revenue=36.0,
             posted_at=datetime.utcnow() - timedelta(hours=8)),
    ]
    db.add_all(posts)

    db.add_all([
        Event(entity_type="account", entity_id=accounts[4].id, level="error", message="Акаунт @banned_test отримав бан"),
        Event(entity_type="account", entity_id=accounts[1].id, level="info", message="@viral_moments7 — день 2 прогріву"),
        Event(entity_type="post", entity_id=posts[0].id, level="info", message="Пост набрав 48k переглядів"),
    ])

    db.commit()
    db.close()
    print("Готово: демо-дані додано.")


if __name__ == "__main__":
    run()
