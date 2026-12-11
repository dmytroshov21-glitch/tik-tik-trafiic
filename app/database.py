"""Підключення до бази даних.

SQLite для старту (нуль налаштувань), але через SQLAlchemy —
перехід на PostgreSQL робиться зміною однієї змінної DATABASE_URL,
без переписування моделей чи коду. Це і є принцип «без переробок».
"""
import os

from fastapi import Request
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from . import paths

# Напр. для Postgres: postgresql+psycopg2://user:pass@localhost:5432/arbitrage
DATABASE_URL = os.environ.get("DATABASE_URL") or (
    "sqlite:///" + os.path.join(paths.data_dir(), "arbitrage.db"))

# Render/Heroku дають URL у форматі postgres:// — SQLAlchemy хоче postgresql+psycopg2://.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

_is_sqlite = DATABASE_URL.startswith("sqlite")
# timeout — скільки чекати на зняття блокування замість негайної помилки.
connect_args = {"check_same_thread": False, "timeout": 30} if _is_sqlite else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _rec):
        # WAL + busy_timeout — надійна одночасна робота запитів і фонового
        # планувальника без помилок «database is locked».
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def get_db(request: Request):
    """Сесія БД, прив'язана до поточного користувача (для ізоляції даних).

    owner_id береться з request.state (його ставить гейт автентифікації);
    фонові процеси створюють сесію без request → owner_id=None → працюють
    системно (без фільтра), що правильно для планувальника.
    """
    db = SessionLocal()
    try:
        db.info["owner_id"] = getattr(getattr(request, "state", None), "user_id", None)
    except Exception:
        db.info["owner_id"] = None
    try:
        yield db
    finally:
        db.close()
