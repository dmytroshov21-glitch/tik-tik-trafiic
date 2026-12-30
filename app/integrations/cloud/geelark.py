"""GeeLark — антидетект хмарні телефони (реальний Open API).

Документація: GeeLark Open API. Автентифікація — підпис запиту:
на КОЖЕН запит у заголовках ідуть appId, traceId, ts, nonce і sign, де
    sign = SHA256( appId + traceId + ts + nonce + apiKey )  (hex, UPPERCASE)
Тіло — JSON. Відповідь — конверт {"code":0,"msg":"...","data":{...}},
code == 0 означає успіх.

Креденшли (per-user, таблиця user_settings):
    geelark_app_id    — App ID з кабінету GeeLark (Open API)
    geelark_api_key   — API Key (секрет)
    geelark_base_url  — (опційно) перевизначити базовий URL

УВАГА щодо стабільності API: шляхи ендпоінтів і назви полів винесені в
константи/розбираються захищено (кілька можливих імен полів), щоб за зміни
в API правити точково тут, не чіпаючи ядро. Якщо GeeLark оновить схему —
достатньо підкоригувати константи `EP_*` і розбір у `_phone_from()`.
"""
from __future__ import annotations

import hashlib
import time
import uuid

from .base import CloudPhone, CloudProvider, HttpError, OpResult, http_json

DEFAULT_BASE = "https://openapi.geelark.com"

# Ендпоінти (POST). Правити тут, якщо провайдер змінить схему.
EP_LIST = "/open/v1/phone/list"
EP_START = "/open/v1/phone/start"
EP_STOP = "/open/v1/phone/stop"
EP_STATUS = "/open/v1/phone/status"
EP_ADB_SET = "/open/v1/adb/setStatus"
EP_ADB_DATA = "/open/v1/adb/getData"
EP_PROXY_SET = "/open/v1/proxy/update"

# Коди статусу телефона GeeLark (int) -> наш рядок. Розбираємо захищено.
_STATUS_MAP = {0: "running", 1: "starting", 2: "stopped", 3: "stopped"}


def _first(d, *keys, default=None):
    """Перше непорожнє значення серед можливих імен поля."""
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return default


class GeeLarkProvider(CloudProvider):
    name = "geelark"
    label = "GeeLark (антидетект хмарні телефони)"
    setting_keys = ("geelark_app_id", "geelark_api_key")

    # ------------------------- службове -------------------------
    def _creds(self, cfg):
        app_id = (cfg.get("geelark_app_id") or "").strip()
        api_key = (cfg.get("geelark_api_key") or "").strip()
        base = (cfg.get("geelark_base_url") or "").strip() or DEFAULT_BASE
        return app_id, api_key, base.rstrip("/")

    def configured(self, cfg) -> bool:
        app_id, api_key, _ = self._creds(cfg)
        return bool(app_id and api_key)

    def _headers(self, app_id, api_key):
        trace_id = uuid.uuid4().hex
        ts = str(int(time.time() * 1000))
        nonce = uuid.uuid4().hex[:6]
        sign = hashlib.sha256(
            (app_id + trace_id + ts + nonce + api_key).encode("utf-8")
        ).hexdigest().upper()
        return {
            "appId": app_id,
            "traceId": trace_id,
            "ts": ts,
            "nonce": nonce,
            "sign": sign,
            "Content-Type": "application/json",
        }

    def _call(self, cfg, endpoint, body):
        """POST до API. Повертає (data, error_message)."""
        app_id, api_key, base = self._creds(cfg)
        if not (app_id and api_key):
            return None, "GeeLark не налаштовано (немає App ID / API Key)"
        try:
            resp = http_json(base + endpoint, method="POST",
                             headers=self._headers(app_id, api_key),
                             payload=body or {}, timeout=30)
        except HttpError as e:
            return None, f"HTTP {e.status}"
        except Exception as e:  # мережа/таймаут/TLS
            return None, f"мережева помилка: {e}"
        if not isinstance(resp, dict):
            return None, "неочікувана відповідь"
        code = resp.get("code")
        if code not in (0, None):
            return None, resp.get("msg") or f"код {code}"
        return resp.get("data", resp), None

    # ------------------------- розбір телефона -------------------------
    def _phone_from(self, item):
        pid = _first(item, "id", "envId", "phoneId", "profileId", default="")
        name = _first(item, "serialName", "name", "remark", "profileName", default="")
        model = ""
        eq = item.get("equipmentInfo") if isinstance(item, dict) else None
        if isinstance(eq, dict):
            model = _first(eq, "deviceModel", "model", default="") or ""
        status_raw = _first(item, "status", "phoneStatus")
        status = _STATUS_MAP.get(status_raw, "unknown") if isinstance(status_raw, int) else "unknown"
        return CloudPhone(id=str(pid), name=str(name or pid), status=status,
                          model=str(model), raw=item if isinstance(item, dict) else {})

    # ------------------------- API методів інтерфейсу -------------------------
    def list_phones(self, cfg):
        phones, page, page_size = [], 1, 100
        for _ in range(50):  # запобіжник від нескінченного циклу
            data, err = self._call(cfg, EP_LIST, {"page": page, "pageSize": page_size})
            if err or not isinstance(data, dict):
                break
            items = data.get("items") or data.get("list") or data.get("records") or []
            for it in items:
                phones.append(self._phone_from(it))
            total = data.get("total") or 0
            if len(items) < page_size or len(phones) >= total:
                break
            page += 1
        return phones

    def start(self, cfg, phone_id) -> OpResult:
        data, err = self._call(cfg, EP_START, {"ids": [str(phone_id)]})
        if err:
            return OpResult.fail(err)
        return OpResult.success("запуск надіслано", data=data)

    def stop(self, cfg, phone_id) -> OpResult:
        data, err = self._call(cfg, EP_STOP, {"ids": [str(phone_id)]})
        if err:
            return OpResult.fail(err)
        return OpResult.success("зупинку надіслано", data=data)

    def status(self, cfg, phone_id):
        """Повертає рядок статусу одного телефона (або 'unknown')."""
        data, err = self._call(cfg, EP_STATUS, {"ids": [str(phone_id)]})
        if err or not isinstance(data, dict):
            return "unknown"
        items = data.get("items") or data.get("list") or []
        if not items:
            return "unknown"
        return self._phone_from(items[0]).status

    def adb_endpoint(self, cfg, phone_id):
        """Увімкнути ADB і повернути 'host:port'. Пароль (якщо є) — у логах."""
        # 1) увімкнути ADB на телефоні
        self._call(cfg, EP_ADB_SET, {"ids": [str(phone_id)], "open": True})
        # 2) взяти дані підключення
        data, err = self._call(cfg, EP_ADB_DATA, {"ids": [str(phone_id)]})
        if err or not isinstance(data, dict):
            return None
        items = data.get("items") or data.get("list") or []
        rec = items[0] if items else data
        ip = _first(rec, "ip", "host")
        port = _first(rec, "port")
        if not (ip and port):
            return None
        return f"{ip}:{port}"

    def adb_info(self, cfg, phone_id):
        """Повні дані ADB: {host, port, pwd} (pwd потрібен декотрим телефонам)."""
        self._call(cfg, EP_ADB_SET, {"ids": [str(phone_id)], "open": True})
        data, err = self._call(cfg, EP_ADB_DATA, {"ids": [str(phone_id)]})
        if err or not isinstance(data, dict):
            return None
        items = data.get("items") or data.get("list") or []
        rec = items[0] if items else data
        ip = _first(rec, "ip", "host")
        port = _first(rec, "port")
        pwd = _first(rec, "pwd", "password", default="")
        if not (ip and port):
            return None
        return {"host": ip, "port": port, "pwd": pwd, "serial": f"{ip}:{port}"}

    def set_proxy(self, cfg, phone_id, proxy) -> OpResult:
        if not proxy:
            return OpResult.fail("не передано проксі")
        body = {
            "ids": [str(phone_id)],
            "proxy": {
                "scheme": (getattr(proxy, "scheme", None) or "http"),
                "host": getattr(proxy, "host", None),
                "port": getattr(proxy, "port", None),
                "username": getattr(proxy, "username", None) or "",
                "password": getattr(proxy, "password", None) or "",
            },
        }
        data, err = self._call(cfg, EP_PROXY_SET, body)
        if err:
            return OpResult.fail(err)
        return OpResult.success("проксі застосовано", data=data)


PROVIDER = GeeLarkProvider()
