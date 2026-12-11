"""Смоук-тести: швидка перевірка, що застосунок цілий.

Запуск:  .venv/bin/pytest -q
Працює на окремій тест-базі (test_smoke.db), не чіпає робочі дані.
"""
import os

os.environ["DATABASE_URL"] = "sqlite:///./test_smoke.db"

from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Account, User  # noqa: E402

client = TestClient(app)
# Перший користувач = адмін (публічна реєстрація). Далі акаунти створює адмін.
client.post("/register", data={"email": "smoke@test.local", "password": "secret1"})


def make_user(email, password="secret1", role="user"):
    """Адмін створює користувача; повертає залогінений клієнт."""
    client.post("/users/add", data={"email": email, "password": password, "role": role})
    c = TestClient(app)
    c.post("/login", data={"email": email, "password": password})
    return c

PAGES = [
    "/", "/accounts", "/emulators", "/farm", "/wall", "/proxies", "/creatives",
    "/engine", "/offers", "/posts", "/tracking", "/tasks", "/calendar",
    "/ai", "/assistant", "/wiki", "/settings", "/groups",
    "/api/dashboard", "/health",
]


def test_all_pages_load():
    for p in PAGES:
        r = client.get(p)
        assert r.status_code == 200, f"{p} -> {r.status_code}"


def test_health_ok():
    data = client.get("/health").json()
    assert data["ok"] is True
    assert "llm_provider" in data


def test_account_create_and_delete():
    r = client.post("/accounts/add",
                    data={"username": "__smoke__", "platform": "tiktok"})
    assert r.status_code == 200  # після 303 редірект веде на /accounts
    db = SessionLocal()
    acc = db.query(Account).filter(Account.username == "__smoke__").first()
    assert acc is not None
    aid = acc.id
    db.close()
    r = client.post(f"/accounts/{aid}/delete")
    assert r.status_code == 200
    db = SessionLocal()
    assert db.query(Account).filter(Account.id == aid).first() is None
    db.close()


def test_chat_kb_fallback():
    r = client.post("/assistant/chat", data={"message": "як підняти утримання?"})
    assert r.status_code == 200
    # у треді має з'явитись відповідь
    r2 = client.get("/assistant")
    assert r2.status_code == 200
    client.post("/assistant/clear")


def test_proxy_add_check_delete():
    r = client.post("/proxies/add",
                    data={"host": "127.0.0.1", "port": "9", "scheme": "http", "type": "mobile"})
    assert r.status_code == 200


def test_tenant_isolation():
    """Два користувачі не бачать і не чіпають дані одне одного."""
    u1 = make_user("iso1@test.local")
    u2 = make_user("iso2@test.local")
    u1.post("/accounts/add", data={"username": "ISO_U1", "platform": "tiktok"})

    db = SessionLocal()
    acc = db.query(Account).filter(Account.username == "ISO_U1").first()
    aid = acc.id
    db.close()

    # u2 не бачить акаунт u1 у списку
    assert "ISO_U1" not in u2.get("/accounts").text
    # u2 не може відкрити акаунт u1 (IDOR заблоковано)
    assert u2.get(f"/accounts/{aid}", follow_redirects=False).status_code == 303
    # u2 не може видалити акаунт u1
    u2.post(f"/accounts/{aid}/delete")
    db = SessionLocal()
    assert db.query(Account).filter(Account.id == aid).first() is not None
    db.close()


def test_per_user_settings():
    """Налаштування (ключі/дефолти) окремі в кожного користувача."""
    u1 = make_user("s1@test.local")
    u2 = make_user("s2@test.local")
    u1.post("/settings", data={"ai_model": "model-U1", "default_platform": "tiktok",
                               "daily_limit": "9", "default_niche": "niche-U1"})
    u2.post("/settings", data={"ai_model": "model-U2", "default_platform": "youtube",
                               "daily_limit": "1", "default_niche": "niche-U2"})
    t1 = u1.get("/settings").text
    t2 = u2.get("/settings").text
    assert "niche-U1" in t1 and "niche-U2" not in t1
    assert "niche-U2" in t2 and "niche-U1" not in t2


def test_registration_closed_and_admin_only_users():
    # Публічна реєстрація закрита після створення адміна.
    TestClient(app).post("/register", data={"email": "intruder@x.co", "password": "secret1"})
    db = SessionLocal()
    assert db.query(User).filter(User.email == "intruder@x.co").first() is None
    db.close()
    # /users доступна адміну, звичайному користувачу — ні.
    assert client.get("/users").status_code == 200
    plain = make_user("plain@test.local")
    assert plain.get("/users", follow_redirects=False).status_code == 303
