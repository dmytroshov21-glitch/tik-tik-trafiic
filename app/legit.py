"""Legit-оцінка акаунта — чесний чек-лист готовності/якості налаштування.

Це НЕ імітація «живості» для обходу анти-бот систем, а менеджмент якості:
показує, наскільки акаунт реально готовий до роботи й що треба доналаштувати.
"""

MIN_POSTS = 3


def score(acc, posts_count=0):
    items = []

    def add(ok, label, weight, hint=""):
        items.append({"ok": bool(ok), "label": label, "weight": weight, "hint": hint})

    not_banned = acc.status not in ("banned", "checkpoint")
    add(not_banned, "Не забанено / без чекпойнта", 20,
        "Статус акаунта — активний, не banned/checkpoint.")

    add(bool(acc.proxy_id), "Призначено проксі", 15,
        "Признач проксі на вкладці «Підключення»/«Інфо».")

    if acc.connection_mode == "api":
        connected = bool(acc.api_refresh_token or acc.api_access_token)
        add(connected, "API під'єднано (OAuth)", 15,
            "Під'єднай акаунт через OAuth на вкладці «Підключення».")
    else:
        add(bool(acc.emulator_id), "Призначено пристрій/емулятор", 15,
            "Признач емулятор або підніми Docker-ферму.")

    add(acc.warmup_stage == "ready" or acc.status == "active", "Прогрів завершено", 15,
        "Доведи акаунт до стадії прогріву «ready» або статусу «active».")

    add(bool(acc.niche), "Задано нішу", 10,
        "Вкажи нішу — це потрібно для контенту й AI-підписів.")

    add(posts_count >= MIN_POSTS, f"Є контент (≥{MIN_POSTS} пости)", 15,
        f"Опублікуй щонайменше {MIN_POSTS} пости, щоб профіль не був порожнім.")

    add(bool(acc.offer_id), "Прив'язано офер", 10,
        "Прив'яжи офер для монетизації трафіку (опційно).")

    total_w = sum(i["weight"] for i in items)
    got = sum(i["weight"] for i in items if i["ok"])
    pct = round(100 * got / total_w) if total_w else 0
    grade = "legit" if pct >= 85 else ("almost" if pct >= 60 else "weak")
    missing = [i for i in items if not i["ok"]]
    return {"score": pct, "grade": grade, "items": items, "missing": missing}
