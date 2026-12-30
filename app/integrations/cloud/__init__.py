"""Хмарні телефони — універсальний шар конекторів (Етап 3).

Ідея «без переробок»: програма вже керує пристроями через мережевий ADB
(`app/device.py` → `adb connect host:port`). Будь-який хмарний сервіс, що дає
ADB-ендпоінт, чіпляється сюди через єдиний інтерфейс `CloudProvider`
(див. `base.py`). Завдяки цьому вендора можна міняти без змін у ядрі.

Провайдери:
  - "netadb"  — універсальний: будь-який сервіс/redroid, що дає host:port
                (нічого не викликає по API, лише `adb connect`);
  - "geelark" — антидетект хмарні телефони (реальний Open API).

Кожен адаптер отримує `cfg` — словник налаштувань користувача
(per-user ключі з таблиці user_settings), і нічого не ламає, якщо не
налаштований: повертає порожньо/None, а UI показує статус.
"""
from . import netadb, geelark

# name -> екземпляр провайдера
_REGISTRY = {
    netadb.PROVIDER.name: netadb.PROVIDER,
    geelark.PROVIDER.name: geelark.PROVIDER,
}

# Для UI: порядок і людські назви у випадайках.
CLOUD_PROVIDER_CHOICES = [
    (netadb.PROVIDER.name, netadb.PROVIDER.label),
    (geelark.PROVIDER.name, geelark.PROVIDER.label),
]


def provider(name):
    """Повертає екземпляр провайдера за ім'ям або None."""
    return _REGISTRY.get((name or "").strip().lower())


def all_providers():
    return list(_REGISTRY.values())
