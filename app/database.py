"""Підключення до бази даних.

SQLite для старту (нуль налаштувань), але через SQLAlchemy —
перехід на PostgreSQL робиться зміною однієї змінної DATABASE_URL,
без переписування моделей чи коду. Це і є принцип «без переробок».
"""
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# Напр. для Postgres: postgresql+psycopg2://user:pass@localhost:5432/arbitrage
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./arbitrage.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
