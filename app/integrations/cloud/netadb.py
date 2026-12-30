"""Універсальний конектор «мережевий ADB».

Не викликає жодного API вендора — працює з будь-яким хмарним/локальним
сервісом, що дає ADB-ендпоінт `host:port` (redroid, Genymotion Cloud,
GeeLark через прямий ADB, LDPlayer/MEmu по мережі…). Тут phone_id = сам
серіал `host:port`.

  start   = `adb connect host:port`
  stop    = `adb disconnect host:port`
  adb_endpoint = сам серіал (нормалізований)

Список телефонів не повертає (немає API) — пристрої додаються вручну на
сторінці «Емулятори», а цей провайдер лише піднімає/опускає зʼєднання.
"""
from ... import device
from .base import CloudProvider, OpResult


class NetworkADBProvider(CloudProvider):
    name = "netadb"
    label = "Мережевий ADB (будь-який сервіс: redroid / Genymotion / host:port)"
    setting_keys = ()  # ключі не потрібні

    def configured(self, cfg) -> bool:
        # Доступний завжди, якщо встановлено adb.
        return device.adb_available()

    def list_phones(self, cfg):
        # Немає API-переліку — пристрої вводяться вручну.
        return []

    def _serial(self, phone_id):
        s = (phone_id or "").strip()
        return s or None

    def start(self, cfg, phone_id) -> OpResult:
        serial = self._serial(phone_id)
        if not serial:
            return OpResult.fail("порожній серіал")
        if not device.adb_available():
            return OpResult.fail("ADB не встановлено")
        if ":" in serial:
            device.connect(serial)
        ok = device.is_connected(serial)
        return OpResult(ok=ok, message="підключено" if ok else "не вдалося підключитися",
                        data={"adb_serial": serial})

    def stop(self, cfg, phone_id) -> OpResult:
        serial = self._serial(phone_id)
        if not serial:
            return OpResult.fail("порожній серіал")
        if not device.adb_available():
            return OpResult.fail("ADB не встановлено")
        if ":" in serial:
            device.disconnect(serial)
        return OpResult.success("відключено", adb_serial=serial)

    def adb_endpoint(self, cfg, phone_id):
        return self._serial(phone_id)


PROVIDER = NetworkADBProvider()
