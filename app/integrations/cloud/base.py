"""Базовий інтерфейс хмарного провайдера + спільні утиліти.

Кожен провайдер реалізує однаковий набір методів, щоб ядро (main.py,
device.py) працювало з будь-яким вендором однаково:

  configured(cfg) -> bool
      Чи заповнені креденшли цього провайдера (API-ключ тощо).

  list_phones(cfg) -> list[CloudPhone]
      Список хмарних телефонів у кабінеті користувача.

  start(cfg, phone_id) -> OpResult
  stop(cfg, phone_id)  -> OpResult
      Запустити / зупинити телефон.

  adb_endpoint(cfg, phone_id) -> str | None
      Увімкнути ADB (якщо треба) і повернути "host:port" для `adb connect`.
      Саме це значення кладемо в Emulator.adb_serial, після чого
      device.py чіпляється до телефона як до звичайного ADB-пристрою.

  set_proxy(cfg, phone_id, proxy) -> OpResult
      Прив'язати проксі до телефона (де провайдер це підтримує).
      `proxy` — об'єкт із полями scheme/host/port/username/password.

  screenshot(cfg, phone_id) -> bytes | None
      PNG-скрін через API провайдера (опційно; зазвичай беремо через ADB).

Жоден метод не кидає виняток назовні — помилки загортаються в OpResult
або порожній результат, щоб UI не падав.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass, field


@dataclass
class CloudPhone:
    """Один хмарний телефон у вендора (нормалізований вигляд)."""
    id: str                       # ід телефона у провайдера (ключ синхронізації)
    name: str = ""                # людська назва
    status: str = "unknown"       # running | stopped | starting | unknown
    adb_serial: str = ""          # host:port, якщо відомо
    model: str = ""               # модель пристрою
    raw: dict = field(default_factory=dict)  # сирий об'єкт від API (діагностика)


@dataclass
class OpResult:
    """Результат дії (start/stop/set_proxy/adb)."""
    ok: bool
    message: str = ""
    data: dict = field(default_factory=dict)

    @classmethod
    def fail(cls, message):
        return cls(ok=False, message=str(message))

    @classmethod
    def success(cls, message="OK", **data):
        return cls(ok=True, message=message, data=data)


class CloudProvider:
    name = "base"
    label = "Base"
    # Які ключі налаштувань потрібні (для підказки в UI/діагностики).
    setting_keys: tuple = ()

    def configured(self, cfg) -> bool:
        return False

    def list_phones(self, cfg):  # -> list[CloudPhone]
        return []

    def start(self, cfg, phone_id) -> OpResult:
        return OpResult.fail("не підтримується")

    def stop(self, cfg, phone_id) -> OpResult:
        return OpResult.fail("не підтримується")

    def adb_endpoint(self, cfg, phone_id):  # -> str | None
        return None

    def set_proxy(self, cfg, phone_id, proxy) -> OpResult:
        return OpResult.fail("не підтримується")

    def screenshot(self, cfg, phone_id):  # -> bytes | None
        return None


# ----------------------------- HTTP (stdlib) -----------------------------
# Свідомо лишаємося на urllib (як app/ai.py): нуль зовнішніх залежностей,
# однаково працює в десктоп- і серверному режимі.

class HttpError(Exception):
    def __init__(self, status, body=""):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


def http_json(url, method="POST", headers=None, payload=None, timeout=30):
    """JSON-запит. Повертає розпарсений об'єкт. Кидає HttpError/URLError.

    payload: dict -> тіло application/json. None -> без тіла.
    """
    data = None
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            raw = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise HttpError(e.code, body)
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return {"_raw": raw}
