"""Модель даних — повна «скелетна» схема під кінцеву ферму (SPEC §5).

Усі таблиці існують уже на Етапі 0. Спершу заповнюються вручну через дашборд,
на наступних етапах — автоматично (контент-движок, оркестратор, трекінг).
Нічого не переписується — лише додається логіка поверх тієї самої схеми.
"""
from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base

# --- Довідники значень (для випадаючих списків в UI) ---
PLATFORMS = ["tiktok", "youtube", "instagram"]
ACCOUNT_STATUSES = ["new", "warming", "active", "banned", "checkpoint"]
CONNECTION_MODES = ["device", "api"]  # як акаунт «заходить»: емулятор або офіційний API
WARMUP_STAGES = ["none", "day1", "day2", "day3", "ready"]
OS_TYPES = ["android", "ios"]
EMULATOR_TYPES = ["LDPlayer", "MEmu", "redroid", "BlueStacks", "Genymotion",
                  "iPhone Simulator", "Real iPhone"]
# Звідки пристрій: локальний емулятор, своя Docker-ферма чи хмарний провайдер.
CLOUD_PROVIDERS = ["manual", "local", "redroid", "geelark", "vmos",
                   "morelogin", "redfinger", "huawei-cph"]
PROXY_TYPES = ["mobile", "residential", "datacenter"]
PROXY_HEALTH = ["ok", "slow", "dead", "unknown"]
CREATIVE_STATUSES = ["raw", "clipped", "unique", "ready", "used"]
POST_STATUSES = ["scheduled", "posted", "failed", "removed"]
OFFER_VERTICALS = ["dating", "crypto", "nutra", "gambling", "apps", "finance", "other"]


class User(Base):
    """Користувач застосунку (вхід у систему)."""
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="admin")  # admin | user
    created_at = Column(DateTime, default=datetime.utcnow)


class Group(Base):
    """Група акаунтів — щоб запускати сценарій/постинг одразу на багатьох (ферма)."""
    __tablename__ = "groups"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    name = Column(String, nullable=False)
    note = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    accounts = relationship("Account", back_populates="group")


class Machine(Base):
    __tablename__ = "machines"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    name = Column(String, nullable=False)
    host = Column(String, default="localhost")
    capacity = Column(Integer, default=10)  # скільки емуляторів тягне
    status = Column(String, default="online")
    created_at = Column(DateTime, default=datetime.utcnow)

    emulators = relationship("Emulator", back_populates="machine")


class Emulator(Base):
    __tablename__ = "emulators"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    name = Column(String, nullable=False)
    os = Column(String, default="android")  # android | ios
    type = Column(String, default="LDPlayer")
    provider = Column(String, default="manual")  # manual|local|redroid|geelark|vmos|…
    cloud_id = Column(String)  # ід телефона у хмарного провайдера (ключ синхронізації)
    machine_id = Column(Integer, ForeignKey("machines.id"))
    adb_serial = Column(String)  # Android: 127.0.0.1:5555 / ip:port · iOS: UDID
    status = Column(String, default="offline")  # online/offline/running
    running = Column(Integer, default=0)  # 0/1 як прапорець
    created_at = Column(DateTime, default=datetime.utcnow)

    machine = relationship("Machine", back_populates="emulators")
    accounts = relationship("Account", back_populates="emulator")


class Proxy(Base):
    __tablename__ = "proxies"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    type = Column(String, default="mobile")
    scheme = Column(String, default="http")  # http | https | socks5
    host = Column(String, nullable=False)
    port = Column(Integer)
    username = Column(String)   # логін проксі (опційно)
    password = Column(String)   # пароль проксі (опційно)
    geo = Column(String)
    status = Column(String, default="free")  # free/assigned/dead
    health = Column(String, default="unknown")
    latency_ms = Column(Integer)
    last_check_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)

    accounts = relationship("Account", back_populates="proxy")

    @property
    def url(self):
        auth = f"{self.username}:{self.password}@" if self.username else ""
        return f"{self.scheme or 'http'}://{auth}{self.host}:{self.port or ''}"

    @property
    def label(self):
        return f"{self.host}:{self.port or ''}"


class Fingerprint(Base):
    __tablename__ = "fingerprints"
    id = Column(Integer, primary_key=True)
    device_model = Column(String)
    android_version = Column(String)
    android_id = Column(String)
    params = Column(Text)  # json як рядок
    created_at = Column(DateTime, default=datetime.utcnow)

    accounts = relationship("Account", back_populates="fingerprint")


class Offer(Base):
    __tablename__ = "offers"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    name = Column(String, nullable=False)
    vertical = Column(String, default="other")
    tracking_link = Column(String)
    payout = Column(Float, default=0.0)
    postback_url = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

    accounts = relationship("Account", back_populates="offer")
    posts = relationship("Post", back_populates="offer")


class Account(Base):
    __tablename__ = "accounts"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    platform = Column(String, default="tiktok")
    username = Column(String, nullable=False)
    status = Column(String, default="new")
    warmup_stage = Column(String, default="none")
    niche = Column(String)
    note = Column(Text)

    # Як акаунт підключається/«заходить»: device (емулятор) або api (OAuth).
    connection_mode = Column(String, default="device")
    login_email = Column(String)        # пошта акаунта (пароль НЕ зберігаємо)
    api_access_token = Column(Text)      # OAuth access token (api-режим)
    api_refresh_token = Column(Text)     # OAuth refresh token
    api_expiry = Column(DateTime)        # коли протухає access token
    api_external_id = Column(String)     # id каналу/профілю на платформі
    api_external_name = Column(String)   # назва каналу/профілю

    emulator_id = Column(Integer, ForeignKey("emulators.id"))
    proxy_id = Column(Integer, ForeignKey("proxies.id"))
    fingerprint_id = Column(Integer, ForeignKey("fingerprints.id"))
    offer_id = Column(Integer, ForeignKey("offers.id"))
    group_id = Column(Integer, ForeignKey("groups.id"))

    created_at = Column(DateTime, default=datetime.utcnow)
    last_post_at = Column(DateTime)

    emulator = relationship("Emulator", back_populates="accounts")
    proxy = relationship("Proxy", back_populates="accounts")
    fingerprint = relationship("Fingerprint", back_populates="accounts")
    offer = relationship("Offer", back_populates="accounts")
    group = relationship("Group", back_populates="accounts")
    posts = relationship("Post", back_populates="account")


class Creative(Base):
    __tablename__ = "creatives"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    title = Column(String)
    source = Column(String)  # звідки (стрім/канал/власне)
    file_path = Column(String)
    status = Column(String, default="raw")
    niche = Column(String)
    caption = Column(Text)
    hashtags = Column(String)
    used_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    posts = relationship("Post", back_populates="creative")


class Scenario(Base):
    """Сценарій = «записана задача» для акаунта (прогрів/постинг/активність)."""
    __tablename__ = "scenarios"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    name = Column(String, nullable=False)
    type = Column(String, default="post")  # warmup/post/engage
    steps = Column(Text)  # json як рядок
    schedule = Column(String)  # напр. cron або "3/day"
    created_at = Column(DateTime, default=datetime.utcnow)


class Task(Base):
    """Конкретна задача в черзі (оживає на Етапі 3)."""
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    account_id = Column(Integer, ForeignKey("accounts.id"))
    scenario_id = Column(Integer, ForeignKey("scenarios.id"))
    type = Column(String, default="post")
    payload = Column(Text)  # json
    run_at = Column(DateTime)
    status = Column(String, default="queued")  # queued/running/done/error
    result = Column(Text)
    error = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class Post(Base):
    __tablename__ = "posts"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    account_id = Column(Integer, ForeignKey("accounts.id"))
    creative_id = Column(Integer, ForeignKey("creatives.id"))
    offer_id = Column(Integer, ForeignKey("offers.id"))
    platform = Column(String, default="tiktok")
    url = Column(String)
    status = Column(String, default="posted")
    posted_at = Column(DateTime, default=datetime.utcnow)

    # Поточний зріз метрик (для швидкого трекінгу «усіх дрібниць»)
    views = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    shares = Column(Integer, default=0)
    clicks = Column(Integer, default=0)
    leads = Column(Integer, default=0)
    revenue = Column(Float, default=0.0)
    retention = Column(Float, default=0.0)  # середнє утримання, %

    account = relationship("Account", back_populates="posts")
    creative = relationship("Creative", back_populates="posts")
    offer = relationship("Offer", back_populates="posts")


class Metric(Base):
    """Історія метрик у часі (графіки на Етапі 4)."""
    __tablename__ = "metrics"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    entity_type = Column(String)  # post/account/offer
    entity_id = Column(Integer)
    ts = Column(DateTime, default=datetime.utcnow)
    views = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    clicks = Column(Integer, default=0)
    leads = Column(Integer, default=0)
    revenue = Column(Float, default=0.0)
    retention = Column(Float, default=0.0)


class Event(Base):
    """Журнал подій: бани, помилки, дії (видно на дашборді).

    Для дій, які можна скасувати, заповнюються action + undoable, і в журналі
    зʼявляється кнопка «Відмінити».
    """
    __tablename__ = "events"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    entity_type = Column(String)
    entity_id = Column(Integer)
    level = Column(String, default="info")  # info/warning/error
    message = Column(Text)
    action = Column(String)       # account_add | upload | scenario | post_run | ...
    undoable = Column(Integer, default=0)
    undone = Column(Integer, default=0)
    ts = Column(DateTime, default=datetime.utcnow)


class Setting(Base):
    """Прості налаштування ключ-значення (API-ключ AI, типові параметри)."""
    __tablename__ = "settings"
    id = Column(Integer, primary_key=True)
    key = Column(String, unique=True, nullable=False)
    value = Column(Text)


class ChatMessage(Base):
    """Історія чату з AI-асистентом (діалог для вирішення проблем)."""
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)  # ізоляція між користувачами
    role = Column(String, default="user")  # user | assistant
    content = Column(Text)
    ts = Column(DateTime, default=datetime.utcnow)


class UserSetting(Base):
    """Налаштування КОЖНОГО користувача окремо (API-ключі, AI, дефолти)."""
    __tablename__ = "user_settings"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, index=True)
    key = Column(String, nullable=False)
    value = Column(Text)
    __table_args__ = (UniqueConstraint("owner_id", "key", name="uq_user_setting"),)


class WikiArticle(Base):
    """База знань (Wiki) — корпус для RAG: best-practices, інструкції, нотатки."""
    __tablename__ = "wiki_articles"
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    tags = Column(String)       # через кому
    content = Column(Text)      # markdown/текст
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
