"""Під'єднання нейромережі через API (аналітика трендів/утримання/актуальності).

Викликає Anthropic API ключем користувача (зберігається в Налаштуваннях).
Без ключа або без інтернету — чесно повертає помилку, UI показує інструкцію.
Жодних сторонніх залежностей — лише стандартна бібліотека.
"""
import json
import urllib.error
import urllib.request

ENDPOINT = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"

SYSTEM = (
    "Ти — аналітик органічного трафіку та коротких відео (TikTok/YouTube Shorts/Reels). "
    "На основі даних акаунтів і постів дай стислий практичний розбір: тренди, актуальність "
    "контенту, перегляди й утримання, що масштабувати, що зупинити, і 3 наступні дії. "
    "Відповідай українською, коротко, по пунктах."
)


def available(api_key):
    return bool(api_key)


def analyze(api_key, summary, model=None):
    if not api_key:
        return {"ok": False, "error": "no_key"}
    body = {
        "model": model or DEFAULT_MODEL,
        "max_tokens": 1200,
        "system": SYSTEM,
        "messages": [{
            "role": "user",
            "content": "Ось зведені дані платформи (JSON). Зроби розбір:\n"
                       + json.dumps(summary, ensure_ascii=False),
        }],
    }
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            data = json.loads(r.read().decode("utf-8"))
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return {"ok": True, "text": text.strip() or "(порожня відповідь)"}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8")[:300]
        except Exception:
            pass
        return {"ok": False, "error": f"HTTP {e.code}: {detail}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
