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

# Локальна нейромережа через Ollama (опенсорс-моделі: llama, qwen, mistral…)
OLLAMA_BASE = "http://localhost:11434"
# Маленька модель за замовчуванням — швидко качається (~1–1.3 ГБ) і легка.
OLLAMA_DEFAULT_MODEL = "llama3.2:1b"

SYSTEM = (
    "Ти — аналітик органічного трафіку та коротких відео (TikTok/YouTube Shorts/Reels). "
    "На основі даних акаунтів і постів дай стислий практичний розбір: тренди, актуальність "
    "контенту, перегляди й утримання, що масштабувати, що зупинити, і 3 наступні дії. "
    "Відповідай українською, коротко, по пунктах."
)


def available(api_key):
    return bool(api_key)


def ollama_status(base_url=None):
    """Чи запущено локальну Ollama і які моделі доступні."""
    base = (base_url or OLLAMA_BASE).rstrip("/")
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=4) as r:
            data = json.loads(r.read().decode("utf-8"))
        models = [m.get("name") for m in data.get("models", [])]
        return {"ok": True, "models": models}
    except Exception as e:
        return {"ok": False, "error": str(e), "models": []}


def ollama_pull(base_url, model):
    """Завантажити (один раз) локальну модель через Ollama /api/pull."""
    base = (base_url or OLLAMA_BASE).rstrip("/")
    body = json.dumps({"name": model or OLLAMA_DEFAULT_MODEL, "stream": False}).encode("utf-8")
    req = urllib.request.Request(base + "/api/pull", data=body, method="POST",
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            r.read()
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def chat_ollama(base_url, model, system, user, max_tokens=1500):
    """Локальна нейромережа через Ollama (/api/chat)."""
    base = (base_url or OLLAMA_BASE).rstrip("/")
    body = {
        "model": model or OLLAMA_DEFAULT_MODEL,
        "stream": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "options": {"num_predict": max_tokens},
    }
    req = urllib.request.Request(
        base + "/api/chat",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read().decode("utf-8"))
        text = (data.get("message") or {}).get("content", "")
        return {"ok": True, "text": text.strip() or "(порожня відповідь)"}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8")[:300]
        except Exception:
            pass
        return {"ok": False, "error": f"HTTP {e.code}: {detail}"}
    except Exception as e:
        return {"ok": False, "error": f"Ollama недоступна ({e}). Запусти `ollama serve` і завантаж модель."}


def complete(provider, cred, model, system, user, max_tokens=1500):
    """Єдина точка виклику LLM: provider = 'anthropic' | 'ollama'.

    cred = API-ключ (anthropic) або base_url (ollama).
    """
    if provider == "ollama":
        return chat_ollama(cred, model, system, user, max_tokens)
    return chat(cred, system, user, model, max_tokens)


def chat(api_key, system, user, model=None, max_tokens=1500):
    """Універсальний виклик LLM: системний + користувацький промпт → текст."""
    if not api_key:
        return {"ok": False, "error": "no_key"}
    body = {
        "model": model or DEFAULT_MODEL,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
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
        with urllib.request.urlopen(req, timeout=60) as r:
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
