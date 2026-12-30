"""Ядро-дашборд (Етап 0).

FastAPI + серверний рендер (Jinja2). Запуск:
    .venv/bin/uvicorn app.main:app --reload
Відкрити: http://127.0.0.1:8000
"""
import calendar as calmod
import json
import os
import shutil
import threading
from datetime import date, datetime
from typing import List

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import event as sa_event
from sqlalchemy import func
from sqlalchemy.orm import Session, with_loader_criteria
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (
    ai,
    auth,
    content_engine,
    device,
    integrations,
    ios,
    legit,
    models,
    paths,
    proxy_check,
    rag,
    runner,
    scenario_templates,
    skills,
)
from .integrations import cloud
from .database import Base, SessionLocal, engine, get_db
from .models import (
    ACCOUNT_STATUSES,
    CLOUD_PROVIDERS,
    CONNECTION_MODES,
    CREATIVE_STATUSES,
    EMULATOR_TYPES,
    OFFER_VERTICALS,
    OS_TYPES,
    PLATFORMS,
    POST_STATUSES,
    PROXY_TYPES,
    WARMUP_STAGES,
    Account,
    ChatMessage,
    Creative,
    Emulator,
    Event,
    Group,
    Machine,
    Metric,
    Offer,
    Post,
    Proxy,
    Scenario,
    Setting,
    Task,
    User,
    UserSetting,
    WikiArticle,
)

Base.metadata.create_all(bind=engine)

# ---------------------- ІЗОЛЯЦІЯ ДАНИХ (автоматична, на рівні БД) ----------------------
# Усі ці сутності належать конкретному користувачу. Фільтр і проставляння власника
# відбуваються автоматично для КОЖНОГО запиту — неможливо «забути» маршрут.
_OWNED_MODELS = (Machine, Emulator, Proxy, Offer, Account, Creative,
                 Scenario, Task, Post, Metric, Event, Group, ChatMessage)


@sa_event.listens_for(Session, "do_orm_execute")
def _tenant_select(state):
    if not state.is_select:
        return
    oid = state.session.info.get("owner_id")
    if oid is None:
        return
    for _M in _OWNED_MODELS:
        state.statement = state.statement.options(
            with_loader_criteria(_M, _M.owner_id == oid, include_aliases=True))


@sa_event.listens_for(Session, "before_flush")
def _tenant_insert(session, _ctx, _instances):
    oid = session.info.get("owner_id")
    if oid is None:
        return
    for obj in session.new:
        if isinstance(obj, _OWNED_MODELS) and getattr(obj, "owner_id", None) is None:
            obj.owner_id = oid


def _ensure_schema():
    """Легка авто-міграція для нових колонок (SQLite dev)."""
    if engine.url.get_backend_name() != "sqlite":
        return
    with engine.begin() as conn:
        ecols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(emulators)").fetchall()]
        if "os" not in ecols:
            conn.exec_driver_sql("ALTER TABLE emulators ADD COLUMN os VARCHAR DEFAULT 'android'")
        if "provider" not in ecols:
            conn.exec_driver_sql("ALTER TABLE emulators ADD COLUMN provider VARCHAR DEFAULT 'manual'")
        if "cloud_id" not in ecols:
            conn.exec_driver_sql("ALTER TABLE emulators ADD COLUMN cloud_id VARCHAR")
        vcols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(events)").fetchall()]
        for col, ddl in (("action", "VARCHAR"), ("undoable", "INTEGER DEFAULT 0"), ("undone", "INTEGER DEFAULT 0")):
            if col not in vcols:
                conn.exec_driver_sql(f"ALTER TABLE events ADD COLUMN {col} {ddl}")
        pcols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(posts)").fetchall()]
        if "retention" not in pcols:
            conn.exec_driver_sql("ALTER TABLE posts ADD COLUMN retention FLOAT DEFAULT 0")
        mcols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(metrics)").fetchall()]
        if "retention" not in mcols:
            conn.exec_driver_sql("ALTER TABLE metrics ADD COLUMN retention FLOAT DEFAULT 0")
        acols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(accounts)").fetchall()]
        for col, ddl in (
            ("connection_mode", "VARCHAR DEFAULT 'device'"),
            ("login_email", "VARCHAR"),
            ("api_access_token", "TEXT"),
            ("api_refresh_token", "TEXT"),
            ("api_expiry", "DATETIME"),
            ("api_external_id", "VARCHAR"),
            ("api_external_name", "VARCHAR"),
            ("group_id", "INTEGER"),
        ):
            if col not in acols:
                conn.exec_driver_sql(f"ALTER TABLE accounts ADD COLUMN {col} {ddl}")
        pxcols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(proxies)").fetchall()]
        for col, ddl in (
            ("scheme", "VARCHAR DEFAULT 'http'"),
            ("username", "VARCHAR"),
            ("password", "VARCHAR"),
            ("latency_ms", "INTEGER"),
            ("last_check_at", "DATETIME"),
        ):
            if col not in pxcols:
                conn.exec_driver_sql(f"ALTER TABLE proxies ADD COLUMN {col} {ddl}")
        # Ізоляція між користувачами: owner_id на всіх сутностях.
        for tbl in ("machines", "emulators", "proxies", "offers", "accounts",
                    "creatives", "scenarios", "tasks", "posts", "metrics",
                    "events", "groups", "chat_messages"):
            try:
                cols = [r[1] for r in conn.exec_driver_sql(f"PRAGMA table_info({tbl})").fetchall()]
                if cols and "owner_id" not in cols:
                    conn.exec_driver_sql(f"ALTER TABLE {tbl} ADD COLUMN owner_id INTEGER")
            except Exception:
                pass


try:
    _ensure_schema()
except Exception:
    pass


_SEED_WIKI = [
    ("Legit-готовність акаунта", "акаунт,налаштування,legit,проксі,прогрів",
     "Якісний акаунт готовий до роботи, коли: призначено проксі; налаштовано підключення "
     "(пристрій або API-OAuth); заповнено профіль; є ніша; опубліковано кілька реальних постів; "
     "статус активний (не banned/checkpoint). Legit-оцінка в застосунку показує, чого бракує. "
     "Це про реальну якість налаштування, а не про обман платформи."),
    ("Хуки перших 3 секунд", "контент,хуки,утримання,shorts",
     "Перші 3 секунди вирішують утримання. Робочі хуки: обіцянка результату, інтрига/питання, "
     "рух у кадрі, субтитри з першого кадру. Уникай повільного вступу й лого на старті."),
    ("Частота й розклад постингу", "постинг,розклад,частота,планувальник",
     "Для росту органіки важлива стабільність: 1–3 якісні пости на день на акаунт, у стабільні "
     "години. Краще менше, але регулярно й з різним контентом, ніж багато однакового за раз. "
     "Використовуй Планувальник і Групи для розкладу власного контенту."),
    ("Проксі та підключення", "проксі,підключення,пристрій,api",
     "Кожному акаунту — свій стабільний проксі (мобільний/резидентський). Два режими входу: "
     "через офіційний API (OAuth, найстабільніше) або через пристрій/емулятор (вхід вручну один раз). "
     "Паролі в застосунку не зберігаються."),
    ("Монетизація органіки", "монетизація,cpa,офери,pay-per-clip",
     "Органічний трафік монетизують трьома шляхами: монетизація платформи (перегляди/фонд), "
     "оплата за кліпи (pay-per-clip) і CPA-офери (трафік на офер через трекінг-лінк + постбек). "
     "Комбінуй: контент під нішу → перегляди → клік на офер → лід/дохід у трекінгу."),
]


def _seed_wiki():
    try:
        from .database import SessionLocal as _S
        db = _S()
        try:
            if (db.query(func.count(WikiArticle.id)).scalar() or 0) == 0:
                for title, tags, content in _SEED_WIKI:
                    db.add(WikiArticle(title=title, tags=tags, content=content))
                db.commit()
        finally:
            db.close()
    except Exception:
        pass

BASE_DIR = os.path.dirname(__file__)              # код (шаблони/статика) — у бандлі
PROJECT_ROOT = os.path.dirname(BASE_DIR)
DATA_DIR = paths.data_dir()                       # дані (БД/завантаження/бекапи) — стабільно
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="Платформа арбітражу органіки — ядро")
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

# Фоновий планувальник (виконує задачі за розкладом, коли ввімкнено автозапуск).
# AO_SCHEDULER=0 вимикає його в цьому процесі — щоб при кількох веб-воркерах
# планувальник працював лише в одному (без дублювання задач).
if os.environ.get("AO_SCHEDULER", "1") != "0":
    runner.start_scheduler()
_seed_wiki()


def _wants_html(request):
    return "text/html" in (request.headers.get("accept") or "")


@app.exception_handler(StarletteHTTPException)
async def _http_exc(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and _wants_html(request):
        return templates.TemplateResponse(
            "error.html", {"request": request, "code": 404,
                           "message": "Сторінку не знайдено"}, status_code=404)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def _unhandled_exc(request: Request, exc: Exception):
    try:
        db = SessionLocal()
        db.add(Event(entity_type="system", level="error",
                     message=f"Помилка: {type(exc).__name__}: {str(exc)[:200]}"))
        db.commit()
        db.close()
    except Exception:
        pass
    if _wants_html(request):
        return templates.TemplateResponse(
            "error.html", {"request": request, "code": 500,
                           "message": "Сталася помилка — її записано в журнал подій. Спробуй ще раз."},
            status_code=500)
    return JSONResponse({"detail": "internal error"}, status_code=500)


def _session_secret(db):
    s = db.query(Setting).filter(Setting.key == "session_secret").first()
    if s and s.value:
        return s.value
    import secrets as _secrets
    val = _secrets.token_hex(32)
    db.add(Setting(key="session_secret", value=val))
    db.commit()
    return val


# Публічні маршрути: вхід + зовнішні трекери (CPA-постбек і редірект кліків).
_PUBLIC_PATHS = {"/login", "/register", "/logout", "/health", "/favicon.ico", "/postback"}


@app.middleware("http")
async def _auth_gate(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static") or path.startswith("/r/") or path in _PUBLIC_PATHS:
        return await call_next(request)
    db = SessionLocal()
    try:
        has_users = (db.query(func.count(User.id)).scalar() or 0) > 0
        if not has_users:
            return RedirectResponse("/register", status_code=303)
        secret = _session_secret(db)
        uid = auth.read_session(request.cookies.get(auth.COOKIE), secret)
        user = db.get(User, uid) if uid else None
        if not user:
            return RedirectResponse("/login", status_code=303)
        request.state.user_id = user.id
        request.state.user_email = user.email
        request.state.user_role = user.role
    finally:
        db.close()
    return await call_next(request)


@app.get("/register")
def register_page(request: Request, db: Session = Depends(get_db)):
    # Публічна реєстрація — лише для першого (адміністратора). Далі закрита.
    if (db.query(func.count(User.id)).scalar() or 0) > 0:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "login.html",
                                      {"mode": "register", "first": True, "error": None})


@app.post("/register")
def register_do(request: Request, db: Session = Depends(get_db),
                email: str = Form(...), password: str = Form(...)):
    # Після створення адміна публічна реєстрація закрита — акаунти створює адмін.
    if (db.query(func.count(User.id)).scalar() or 0) > 0:
        return templates.TemplateResponse(request, "login.html",
                                          {"mode": "login", "first": False,
                                           "error": "Реєстрація закрита. Акаунт створює адміністратор."})
    email = email.strip().lower()
    if not email or len(password) < 6:
        return templates.TemplateResponse(request, "login.html",
                                          {"mode": "register", "first": True,
                                           "error": "Email і пароль від 6 символів."})
    role = "admin"
    u = User(email=email, password_hash=auth.hash_password(password), role=role)
    db.add(u)
    db.commit()
    if role == "admin":
        # Перший адмін успадковує наявні (ще нічиї) дані, щоб нічого не зникло.
        from sqlalchemy import text as _text
        for _t in ("machines", "emulators", "proxies", "offers", "accounts",
                   "creatives", "scenarios", "tasks", "posts", "metrics",
                   "events", "groups", "chat_messages"):
            try:
                db.execute(_text(f"UPDATE {_t} SET owner_id=:o WHERE owner_id IS NULL"),
                           {"o": u.id})
            except Exception:
                pass
        db.commit()
    secret = _session_secret(db)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(auth.COOKIE, auth.sign_session(u.id, secret),
                    httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return resp


@app.get("/login")
def login_page(request: Request, db: Session = Depends(get_db)):
    if (db.query(func.count(User.id)).scalar() or 0) == 0:
        return RedirectResponse("/register", status_code=303)
    return templates.TemplateResponse(request, "login.html",
                                      {"mode": "login", "first": False, "error": None})


@app.post("/login")
def login_do(request: Request, db: Session = Depends(get_db),
             email: str = Form(...), password: str = Form(...)):
    u = db.query(User).filter(User.email == email.strip().lower()).first()
    if not u or not auth.verify_password(password, u.password_hash):
        return templates.TemplateResponse(request, "login.html",
                                          {"mode": "login", "first": False,
                                           "error": "Невірний email або пароль."})
    secret = _session_secret(db)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(auth.COOKIE, auth.sign_session(u.id, secret),
                    httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return resp


@app.get("/logout")
def logout(db: Session = Depends(get_db)):
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE)
    return resp


def _is_admin(request):
    return getattr(request.state, "user_role", None) == "admin"


@app.get("/users")
def users_page(request: Request, db: Session = Depends(get_db)):
    if not _is_admin(request):
        return RedirectResponse("/", status_code=303)
    users = db.query(User).order_by(User.id).all()
    return render(request, "users.html", db, active="users", users=users,
                  me=getattr(request.state, "user_email", None))


@app.post("/users/add")
def users_add(request: Request, db: Session = Depends(get_db),
              email: str = Form(...), password: str = Form(...), role: str = Form("user")):
    if not _is_admin(request):
        return RedirectResponse("/", status_code=303)
    email = email.strip().lower()
    if email and len(password) >= 6 and not db.query(User).filter(User.email == email).first():
        db.add(User(email=email, password_hash=auth.hash_password(password),
                    role=("admin" if role == "admin" else "user")))
        db.add(Event(entity_type="system", level="info", message=f"Створено користувача {email}"))
        db.commit()
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{uid}/delete")
def users_delete(uid: int, request: Request, db: Session = Depends(get_db)):
    if not _is_admin(request):
        return RedirectResponse("/", status_code=303)
    u = db.get(User, uid)
    if u and u.email != getattr(request.state, "user_email", None):
        admins = db.query(func.count(User.id)).filter(User.role == "admin").scalar() or 0
        if not (u.role == "admin" and admins <= 1):  # не видаляти останнього адміна
            db.delete(u)
            db.commit()
    return RedirectResponse("/users", status_code=303)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    """Самоперевірка для тестів: що працює, що налаштовано."""
    try:
        db.query(func.count(Account.id)).scalar()
        db_ok = True
    except Exception:
        db_ok = False
    # Публічний ендпойнт — лише системний стан, без даних користувачів.
    return {
        "ok": db_ok,
        "db": str(engine.url).split("://")[0],
        "adb": device.adb_available(),
        "ios": ios.adb_available(),
        "ffmpeg": content_engine.ffmpeg_available(),
        "llm_provider": _llm(db)[0],
        "scheduler": getattr(runner, "_started", False),
    }


def _int(v):
    if v in (None, "", "none", "None"):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float(v):
    if v in (None, ""):
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ---------------------- ІЗОЛЯЦІЯ ДАНИХ (multi-tenant) ----------------------
def _uid(request):
    """ID поточного користувача (встановлюється гейтом автентифікації)."""
    return getattr(request.state, "user_id", None)


def owned(db, request, Model):
    """Запит до сутностей лише поточного користувача."""
    return db.query(Model).filter(Model.owner_id == _uid(request))


def get_owned(db, request, Model, oid):
    """Отримати об'єкт за id ЛИШЕ якщо він належить поточному користувачу (інакше None)."""
    obj = db.get(Model, oid) if oid is not None else None
    if obj is None or getattr(obj, "owner_id", None) != _uid(request):
        return None
    return obj


def render(request, name, db, **ctx):
    base = {
        "request": request,
        "platforms": PLATFORMS,
        "connection_modes": CONNECTION_MODES,
        "cloud_providers": CLOUD_PROVIDERS,
        "account_statuses": ACCOUNT_STATUSES,
        "warmup_stages": WARMUP_STAGES,
        "emulator_types": EMULATOR_TYPES,
        "os_types": OS_TYPES,
        "proxy_types": PROXY_TYPES,
        "creative_statuses": CREATIVE_STATUSES,
        "post_statuses": POST_STATUSES,
        "offer_verticals": OFFER_VERTICALS,
        "user_email": getattr(request.state, "user_email", None),
        "user_role": getattr(request.state, "user_role", None),
    }
    base.update(ctx)
    return templates.TemplateResponse(request, name, base)


# ---------------------- ДАШБОРД ----------------------
@app.get("/")
def dashboard(request: Request, db: Session = Depends(get_db)):
    def count(model):
        return db.query(func.count(model.id)).scalar() or 0

    by_status = dict(
        db.query(Account.status, func.count(Account.id)).group_by(Account.status).all()
    )
    by_platform = dict(
        db.query(Account.platform, func.count(Account.id)).group_by(Account.platform).all()
    )

    totals = db.query(
        func.coalesce(func.sum(Post.views), 0),
        func.coalesce(func.sum(Post.clicks), 0),
        func.coalesce(func.sum(Post.leads), 0),
        func.coalesce(func.sum(Post.revenue), 0.0),
    ).one()

    stats = {
        "accounts": count(Account),
        "emulators": count(Emulator),
        "machines": count(Machine),
        "proxies": count(Proxy),
        "creatives_ready": db.query(func.count(Creative.id)).filter(Creative.status == "ready").scalar() or 0,
        "creatives": count(Creative),
        "offers": count(Offer),
        "posts": count(Post),
        "views": int(totals[0]),
        "clicks": int(totals[1]),
        "leads": int(totals[2]),
        "revenue": round(float(totals[3]), 2),
    }
    recent_posts = db.query(Post).order_by(Post.posted_at.desc()).limit(8).all()
    events = db.query(Event).order_by(Event.ts.desc()).limit(8).all()
    return render(
        request, "dashboard.html", db,
        active="dashboard", stats=stats, by_status=by_status,
        by_platform=by_platform, recent_posts=recent_posts, events=events,
    )


# ---------------------- АКАУНТИ ----------------------
@app.get("/accounts")
def accounts_list(request: Request, db: Session = Depends(get_db),
                  status: str = "", platform: str = ""):
    q = db.query(Account)
    if status:
        q = q.filter(Account.status == status)
    if platform:
        q = q.filter(Account.platform == platform)
    accounts = q.order_by(Account.id.desc()).all()
    pc = dict(db.query(Post.account_id, func.count(Post.id)).group_by(Post.account_id).all())
    legit_map = {a.id: legit.score(a, pc.get(a.id, 0)) for a in accounts}
    return render(
        request, "accounts.html", db, active="accounts", accounts=accounts,
        emulators=db.query(Emulator).all(), proxies=db.query(Proxy).all(),
        offers=db.query(Offer).all(), legit_map=legit_map,
        f_status=status, f_platform=platform,
    )


@app.post("/accounts/add")
def accounts_add(
    db: Session = Depends(get_db),
    platform: str = Form("tiktok"),
    username: str = Form(...),
    status: str = Form("new"),
    warmup_stage: str = Form("none"),
    niche: str = Form(""),
    connection_mode: str = Form("device"),
    login_email: str = Form(""),
    emulator_id: str = Form(None),
    proxy_id: str = Form(None),
    offer_id: str = Form(None),
    note: str = Form(""),
):
    acc = Account(
        platform=platform, username=username, status=status,
        warmup_stage=warmup_stage, niche=niche or None, note=note or None,
        connection_mode=connection_mode if connection_mode in CONNECTION_MODES else "device",
        login_email=login_email or None,
        emulator_id=_int(emulator_id), proxy_id=_int(proxy_id), offer_id=_int(offer_id),
    )
    db.add(acc)
    db.flush()
    # Якщо проксі обрано — позначаємо як зайняте
    pid = _int(proxy_id)
    if pid:
        px = db.get(Proxy, pid)
        if px:
            px.status = "assigned"
    db.add(Event(entity_type="account", entity_id=acc.id, level="info",
                 action="account_add", undoable=1,
                 message=f"Додано акаунт {username} ({platform})"))
    db.commit()
    return RedirectResponse("/accounts", status_code=303)


@app.post("/accounts/{acc_id}/delete")
def accounts_delete(acc_id: int, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    if acc:
        db.delete(acc)
        db.commit()
    return RedirectResponse("/accounts", status_code=303)


@app.post("/accounts/{acc_id}/edit")
def accounts_edit(
    acc_id: int, db: Session = Depends(get_db),
    platform: str = Form("tiktok"),
    username: str = Form(...),
    status: str = Form("new"),
    warmup_stage: str = Form("none"),
    niche: str = Form(""),
    emulator_id: str = Form(None),
    proxy_id: str = Form(None),
    offer_id: str = Form(None),
    group_id: str = Form(None),
    note: str = Form(""),
):
    acc = db.get(Account, acc_id)
    if not acc:
        return RedirectResponse("/accounts", status_code=303)
    acc.platform = platform
    acc.username = username
    acc.status = status
    acc.warmup_stage = warmup_stage
    acc.niche = niche or None
    acc.note = note or None
    acc.emulator_id = _int(emulator_id)
    acc.proxy_id = _int(proxy_id)
    acc.offer_id = _int(offer_id)
    acc.group_id = _int(group_id)
    db.add(Event(entity_type="account", entity_id=acc_id, level="info",
                 message=f"Оновлено акаунт {username}"))
    db.commit()
    return RedirectResponse(f"/accounts/{acc_id}#info", status_code=303)


@app.post("/accounts/{acc_id}/post_now")
def account_post_now(acc_id: int, request: Request, db: Session = Depends(get_db),
                     creative_id: str = Form(...)):
    acc = db.get(Account, acc_id)
    cid = _int(creative_id)
    if acc and cid:
        t = Task(account_id=acc_id, type="post",
                 payload=json.dumps({"creative_id": cid}), status="queued")
        db.add(t)
        db.flush()
        runner.execute_task(db, t)
    return RedirectResponse(f"/accounts/{acc_id}#content", status_code=303)


# ---------------------- КАРТКА ПРИСТРОЮ (один акаунт = міні-телефон) ----------------------
@app.get("/accounts/{acc_id}")
def account_detail(acc_id: int, request: Request, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    if not acc:
        return RedirectResponse("/accounts", status_code=303)
    posts = db.query(Post).filter(Post.account_id == acc_id).order_by(Post.posted_at.desc()).all()
    tasks = db.query(Task).filter(Task.account_id == acc_id).order_by(Task.id.desc()).all()
    contents = db.query(Creative).filter(Creative.source == f"upload:acc{acc_id}").order_by(Creative.id.desc()).all()
    events = db.query(Event).filter(Event.entity_type == "account", Event.entity_id == acc_id).order_by(Event.ts.desc()).limit(10).all()
    cfg = _api_cfg(db)
    prov = integrations.provider(acc.platform)
    conn_ctx = {
        "provider_configured": bool(prov and prov.configured(cfg)),
        "oauth_platform": acc.platform in integrations.OAUTH_PLATFORMS,
        "public_base_url": cfg.get("public_base_url", ""),
        "connected": bool(acc.api_refresh_token or acc.api_access_token
                          or (acc.platform == "instagram" and prov and prov.configured(cfg))),
    }
    ready = [c for c in contents if c.status in ("ready", "unique", "clipped")]
    legit_res = legit.score(acc, len(posts))
    return render(
        request, "account_detail.html", db, active="accounts",
        acc=acc, posts=posts, tasks=tasks, contents=contents, events=events,
        conn=conn_ctx, ready_creatives=ready, legit=legit_res,
        emulators=db.query(Emulator).all(), proxies=db.query(Proxy).all(),
        offers=db.query(Offer).all(), groups=db.query(Group).all(),
        scenario_templates=scenario_templates.list_templates(),
    )


@app.post("/accounts/{acc_id}/upload")
async def account_upload(
    acc_id: int,
    db: Session = Depends(get_db),
    files: List[UploadFile] = File(...),
    schedule_post: str = Form("1"),
):
    acc = db.get(Account, acc_id)
    if not acc:
        return RedirectResponse("/accounts", status_code=303)
    acc_dir = os.path.join(UPLOAD_DIR, f"account_{acc_id}")
    os.makedirs(acc_dir, exist_ok=True)
    added = 0
    for f in files:
        if not f or not f.filename:
            continue
        dest = os.path.join(acc_dir, f.filename)
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        rel = f"account_{acc_id}/{f.filename}"
        cr = Creative(
            title=f.filename, source=f"upload:acc{acc_id}", file_path=rel,
            status="ready", niche=acc.niche, caption=None,
        )
        db.add(cr)
        db.flush()
        if schedule_post == "1":
            db.add(Task(
                account_id=acc_id, type="post",
                payload=json.dumps({"creative_id": cr.id, "file": f.filename}),
                status="queued",
            ))
        added += 1
    if added:
        db.add(Event(entity_type="account", entity_id=acc_id, level="info",
                     message=f"Завантажено {added} файл(ів) контенту" + (" → у чергу на публікацію" if schedule_post == "1" else "")))
    db.commit()
    return RedirectResponse(f"/accounts/{acc_id}#content", status_code=303)


@app.post("/accounts/{acc_id}/scenario")
def account_scenario(
    acc_id: int,
    db: Session = Depends(get_db),
    name: str = Form("Сценарій"),
    type: str = Form("post"),
    steps: str = Form("[]"),
    schedule: str = Form(""),
    run_now: str = Form("0"),
):
    acc = db.get(Account, acc_id)
    if not acc:
        return RedirectResponse("/accounts", status_code=303)
    sc = Scenario(name=name, type=type, steps=steps, schedule=schedule or None)
    db.add(sc)
    db.flush()
    t = Task(account_id=acc_id, scenario_id=sc.id, type=type, payload=steps, status="queued")
    db.add(t)
    db.add(Event(entity_type="scenario", entity_id=sc.id, level="info",
                 action="scenario", undoable=1,
                 message=f"Записано сценарій «{name}»"))
    db.flush()
    if run_now == "1":
        runner.execute_task(db, t)
    db.commit()
    return RedirectResponse(f"/accounts/{acc_id}#actions", status_code=303)


@app.post("/tasks/{task_id}/delete")
def task_delete(task_id: int, request: Request, db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    acc_id = t.account_id if t else None
    if t:
        db.delete(t)
        db.commit()
    ref = request.headers.get("referer")
    if ref:
        return RedirectResponse(ref, status_code=303)
    return RedirectResponse(f"/accounts/{acc_id}#content" if acc_id else "/accounts", status_code=303)


# ---------------------- ЖИВИЙ ЕКРАН (Етап 2: Android ADB / iOS) ----------------------
def _device_os(acc):
    if acc and acc.emulator and acc.emulator.os:
        return acc.emulator.os
    return "android"


def _backend(acc):
    """Обираємо бекенд керування за ОС пристрою."""
    return ios if _device_os(acc) == "ios" else device


def _serial_for(acc):
    """Серіал/UDID пристрою для акаунта = adb_serial його емулятора."""
    if acc and acc.emulator and acc.emulator.adb_serial:
        return acc.emulator.adb_serial
    return None


@app.get("/accounts/{acc_id}/device_status")
def device_status(acc_id: int, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    be = _backend(acc)
    serial = _serial_for(acc)
    devices = be.list_devices()
    connected = bool(serial and serial in devices)
    model = be.device_model(serial) if connected else None
    size = be.screen_size(serial) if connected else None
    return {
        "os": _device_os(acc),
        "tool": be.TOOL,
        "tool_available": be.adb_available(),
        "tool_path": be.ADB,
        "supports_input": be.supports_input,
        "serial": serial,
        "emulator": acc.emulator.name if acc and acc.emulator else None,
        "devices": devices,
        "connected": connected,
        "model": model,
        "width": size[0] if size else None,
        "height": size[1] if size else None,
    }


@app.post("/accounts/{acc_id}/connect")
def device_connect(acc_id: int, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    be = _backend(acc)
    serial = _serial_for(acc)
    if not be.adb_available():
        return {"ok": False, "error": f"{be.TOOL} недоступний"}
    if not serial:
        return {"ok": False, "error": "акаунту не призначено пристрій (серіал/UDID)"}
    if _device_os(acc) == "android" and ":" in serial:  # мережевий емулятор
        be.connect(serial)
    ok = be.is_connected(serial)
    if acc and acc.emulator:
        acc.emulator.status = "online" if ok else "offline"
        db.commit()
    return {"ok": ok, "serial": serial}


@app.get("/accounts/{acc_id}/screen.png")
def device_screen(acc_id: int, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    be = _backend(acc)
    serial = _serial_for(acc)
    if not serial or not be.adb_available():
        raise HTTPException(status_code=503, detail="no device")
    img = be.screencap(serial)
    if not img:
        raise HTTPException(status_code=503, detail="no frame")
    return Response(content=img, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/accounts/{acc_id}/control")
def device_control(
    acc_id: int,
    db: Session = Depends(get_db),
    action: str = Form(...),
    x: str = Form(None),
    y: str = Form(None),
    x2: str = Form(None),
    y2: str = Form(None),
    app: str = Form(None),
    text: str = Form(None),
):
    acc = db.get(Account, acc_id)
    be = _backend(acc)
    serial = _serial_for(acc)
    if not serial or not be.adb_available():
        return {"ok": False, "error": "пристрій не підключено"}
    if action in ("tap", "swipe", "home", "back", "recents", "text") and not be.supports_input:
        return {"ok": False, "error": "керування iOS — Етап 2b (WebDriverAgent)"}
    res = None
    if action == "tap":
        res = be.tap(serial, _int(x) or 0, _int(y) or 0)
    elif action == "swipe":
        res = be.swipe(serial, _int(x) or 0, _int(y) or 0, _int(x2) or 0, _int(y2) or 0)
    elif action in ("home", "back", "recents"):
        res = be.keyevent(serial, action)
    elif action == "launch":
        res = be.launch(serial, app or "tiktok")
    elif action == "text":
        res = be.input_text(serial, text or "")
    else:
        return {"ok": False, "error": "невідома дія"}
    return {"ok": res is not None}


# ---------------------- ЕМУЛЯТОРИ / МАШИНИ ----------------------
@app.get("/emulators")
def emulators_list(request: Request, db: Session = Depends(get_db)):
    cfg = _api_cfg(db)
    cloud_providers_ui = [
        {"name": p.name, "label": p.label, "configured": p.configured(cfg)}
        for p in cloud.all_providers()
    ]
    return render(
        request, "emulators.html", db, active="emulators",
        emulators=db.query(Emulator).order_by(Emulator.id.desc()).all(),
        machines=db.query(Machine).order_by(Machine.id.desc()).all(),
        cloud_providers_ui=cloud_providers_ui,
    )


@app.post("/machines/add")
def machines_add(
    db: Session = Depends(get_db),
    name: str = Form(...),
    host: str = Form("localhost"),
    capacity: str = Form("10"),
):
    db.add(Machine(name=name, host=host, capacity=_int(capacity) or 10))
    db.commit()
    return RedirectResponse("/emulators", status_code=303)


@app.post("/emulators/add")
def emulators_add(
    db: Session = Depends(get_db),
    name: str = Form(...),
    os: str = Form("android"),
    type: str = Form("LDPlayer"),
    provider: str = Form("manual"),
    machine_id: str = Form(None),
    adb_serial: str = Form(""),
    status: str = Form("offline"),
):
    db.add(Emulator(name=name, os=os, type=type, provider=provider or "manual",
                    machine_id=_int(machine_id),
                    adb_serial=adb_serial or None, status=status))
    db.commit()
    return RedirectResponse("/emulators", status_code=303)


@app.post("/emulators/{emu_id}/delete")
def emulators_delete(emu_id: int, db: Session = Depends(get_db)):
    emu = db.get(Emulator, emu_id)
    if emu:
        db.delete(emu)
        db.commit()
    return RedirectResponse("/emulators", status_code=303)


# ---------------------- ХМАРНІ ТЕЛЕФОНИ (конектори) ----------------------
def _cloud_provider_for(emu):
    """Який конектор використати для емулятора.

    Явний provider емулятора → той провайдер; інакше універсальний netadb
    (будь-який мережевий ADB host:port).
    """
    p = cloud.provider(getattr(emu, "provider", None)) if emu else None
    return p or cloud.provider("netadb")


def _flash_log(db, message, level="info", entity_type="emulator", entity_id=None):
    db.add(Event(entity_type=entity_type, entity_id=entity_id, level=level, message=message))


@app.post("/emulators/cloud/sync")
def emulators_cloud_sync(
    request: Request,
    db: Session = Depends(get_db),
    provider_name: str = Form("geelark"),
):
    """Підтягнути список хмарних телефонів від провайдера й завести/оновити
    їх як емулятори (ключ зіставлення — cloud_id). adb_serial заповнюється
    автоматично де провайдер його віддає."""
    prov = cloud.provider(provider_name)
    ref = request.headers.get("referer", "/emulators")
    if not prov:
        _flash_log(db, f"Невідомий хмарний провайдер: {provider_name}", "warning")
        db.commit()
        return RedirectResponse(ref, status_code=303)
    cfg = _api_cfg(db)
    if not prov.configured(cfg):
        _flash_log(db, f"{prov.label}: не налаштовано (додай ключі в Налаштуваннях)", "warning")
        db.commit()
        return RedirectResponse(ref, status_code=303)

    phones = prov.list_phones(cfg)
    if not phones:
        _flash_log(db, f"{prov.label}: синхронізація не повернула телефонів "
                       f"(перевір ключі/доступ)", "warning")
        db.commit()
        return RedirectResponse(ref, status_code=303)

    existing = {e.cloud_id: e for e in db.query(Emulator)
                .filter(Emulator.provider == provider_name,
                        Emulator.cloud_id.isnot(None)).all()}
    created = updated = 0
    for ph in phones:
        emu = existing.get(ph.id)
        if emu is None:
            emu = Emulator(name=ph.name or f"{provider_name}-{ph.id}", os="android",
                           type="redroid", provider=provider_name, cloud_id=ph.id)
            db.add(emu)
            created += 1
        else:
            updated += 1
        if ph.name:
            emu.name = ph.name
        if ph.adb_serial:
            emu.adb_serial = ph.adb_serial
        if ph.status in ("running", "stopped", "starting"):
            emu.status = "online" if ph.status == "running" else "offline"
    _flash_log(db, f"{prov.label}: синхронізовано — нових {created}, оновлено {updated}")
    db.commit()
    return RedirectResponse(ref, status_code=303)


@app.post("/emulators/{emu_id}/start")
def emulators_start(emu_id: int, request: Request, db: Session = Depends(get_db)):
    """Запустити хмарний телефон і підключити ADB (заповнити adb_serial)."""
    emu = db.get(Emulator, emu_id)
    ref = request.headers.get("referer", "/emulators")
    if not emu:
        return RedirectResponse(ref, status_code=303)
    prov = _cloud_provider_for(emu)
    cfg = _api_cfg(db)
    pid = emu.cloud_id or emu.adb_serial
    res = prov.start(cfg, pid)
    # Після старту — дізнатись/оновити ADB-ендпоінт.
    endpoint = None
    try:
        endpoint = prov.adb_endpoint(cfg, pid)
    except Exception:
        endpoint = None
    if endpoint:
        emu.adb_serial = endpoint
        if ":" in endpoint and device.adb_available():
            device.connect(endpoint)
    # Статус — через фактичне ADB-зʼєднання, якщо можемо перевірити.
    if emu.adb_serial and device.adb_available():
        emu.status = "online" if device.is_connected(emu.adb_serial) else (
            "running" if res.ok else "offline")
    else:
        emu.status = "running" if res.ok else "offline"
    _flash_log(db, f"Запуск {emu.name}: {res.message}", "info" if res.ok else "warning",
               entity_id=emu.id)
    db.commit()
    return RedirectResponse(ref, status_code=303)


@app.post("/emulators/{emu_id}/stop")
def emulators_stop(emu_id: int, request: Request, db: Session = Depends(get_db)):
    """Зупинити хмарний телефон."""
    emu = db.get(Emulator, emu_id)
    ref = request.headers.get("referer", "/emulators")
    if not emu:
        return RedirectResponse(ref, status_code=303)
    prov = _cloud_provider_for(emu)
    cfg = _api_cfg(db)
    pid = emu.cloud_id or emu.adb_serial
    res = prov.stop(cfg, pid)
    if emu.adb_serial and ":" in emu.adb_serial and device.adb_available():
        device.disconnect(emu.adb_serial)
    emu.status = "offline"
    _flash_log(db, f"Зупинка {emu.name}: {res.message}", "info" if res.ok else "warning",
               entity_id=emu.id)
    db.commit()
    return RedirectResponse(ref, status_code=303)


# ---------------------- ПРОКСІ ----------------------
@app.get("/proxies")
def proxies_list(request: Request, db: Session = Depends(get_db)):
    proxies = db.query(Proxy).order_by(Proxy.id.desc()).all()
    # мапа: проксі → акаунти, що його використовують
    assigned = {}
    for a in db.query(Account).filter(Account.proxy_id.isnot(None)).all():
        assigned.setdefault(a.proxy_id, []).append(a)
    accounts = db.query(Account).order_by(Account.id.desc()).all()
    no_proxy = [a for a in accounts if not a.proxy_id]
    free_ok = db.query(func.count(Proxy.id)).filter(
        Proxy.status == "free", Proxy.health.in_(("ok", "slow", "unknown"))).scalar() or 0
    return render(request, "proxies.html", db, active="proxies",
                  proxies=proxies, assigned=assigned, accounts=accounts,
                  no_proxy=no_proxy, free_ok=free_ok)


@app.post("/proxies/add")
def proxies_add(
    db: Session = Depends(get_db),
    type: str = Form("mobile"),
    scheme: str = Form("http"),
    host: str = Form(...),
    port: str = Form(None),
    username: str = Form(""),
    password: str = Form(""),
    geo: str = Form(""),
):
    db.add(Proxy(type=type, scheme=scheme or "http", host=host, port=_int(port),
                 username=username or None, password=password or None, geo=geo or None))
    db.commit()
    return RedirectResponse("/proxies", status_code=303)


@app.post("/proxies/{px_id}/delete")
def proxies_delete(px_id: int, db: Session = Depends(get_db)):
    px = db.get(Proxy, px_id)
    if px:
        for a in db.query(Account).filter(Account.proxy_id == px_id).all():
            a.proxy_id = None
        db.delete(px)
        db.commit()
    return RedirectResponse("/proxies", status_code=303)


@app.post("/proxies/{px_id}/check")
def proxy_check_one(px_id: int, request: Request, db: Session = Depends(get_db)):
    px = db.get(Proxy, px_id)
    if px:
        res = proxy_check.check(px.host, px.port)
        px.health = res["health"]
        px.latency_ms = res["latency_ms"]
        px.last_check_at = datetime.utcnow()
        db.add(Event(entity_type="proxy", entity_id=px.id,
                     level="info" if res["ok"] else "warning",
                     message=f"Проксі {px.label}: "
                             + (f"OK {res['latency_ms']}ms" if res["ok"] else f"недоступний ({res['error']})")))
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/proxies"), status_code=303)


@app.post("/proxies/check_all")
def proxies_check_all(request: Request, db: Session = Depends(get_db)):
    n = 0
    for px in db.query(Proxy).all():
        res = proxy_check.check(px.host, px.port)
        px.health = res["health"]
        px.latency_ms = res["latency_ms"]
        px.last_check_at = datetime.utcnow()
        n += 1
    db.add(Event(entity_type="system", level="info", message=f"Перевірено проксі: {n}"))
    db.commit()
    return RedirectResponse(request.headers.get("referer", "/proxies"), status_code=303)


@app.post("/proxies/{px_id}/assign")
def proxy_assign(px_id: int, request: Request, db: Session = Depends(get_db),
                 account_id: str = Form(...)):
    px = db.get(Proxy, px_id)
    acc = db.get(Account, _int(account_id)) if _int(account_id) else None
    if px and acc:
        acc.proxy_id = px.id
        px.status = "assigned"
        db.add(Event(entity_type="account", entity_id=acc.id, level="info",
                     message=f"Проксі {px.label} призначено акаунту {acc.username}"))
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/proxies"), status_code=303)


@app.post("/proxies/{px_id}/unassign")
def proxy_unassign(px_id: int, request: Request, db: Session = Depends(get_db)):
    px = db.get(Proxy, px_id)
    if px:
        for a in db.query(Account).filter(Account.proxy_id == px_id).all():
            a.proxy_id = None
        px.status = "free"
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/proxies"), status_code=303)


@app.post("/proxies/assign_free")
def proxies_assign_free(request: Request, db: Session = Depends(get_db)):
    """Авто-призначення: кожному акаунту без проксі — вільний робочий проксі."""
    free = db.query(Proxy).filter(Proxy.status == "free", Proxy.health != "dead").order_by(Proxy.id).all()
    no_proxy = db.query(Account).filter(Account.proxy_id.is_(None)).order_by(Account.id).all()
    n = 0
    for acc, px in zip(no_proxy, free):
        acc.proxy_id = px.id
        px.status = "assigned"
        n += 1
    db.add(Event(entity_type="system", level="info", message=f"Авто-призначено проксі: {n} акаунтів"))
    db.commit()
    return RedirectResponse(request.headers.get("referer", "/proxies"), status_code=303)


# ---------------------- КРЕАТИВИ ----------------------
@app.get("/creatives")
def creatives_list(request: Request, db: Session = Depends(get_db)):
    return render(request, "creatives.html", db, active="creatives",
                  creatives=db.query(Creative).order_by(Creative.id.desc()).all())


@app.post("/creatives/add")
def creatives_add(
    db: Session = Depends(get_db),
    title: str = Form(...),
    source: str = Form(""),
    file_path: str = Form(""),
    status: str = Form("ready"),
    niche: str = Form(""),
    caption: str = Form(""),
    hashtags: str = Form(""),
):
    db.add(Creative(title=title, source=source or None, file_path=file_path or None,
                    status=status, niche=niche or None, caption=caption or None,
                    hashtags=hashtags or None))
    db.commit()
    return RedirectResponse("/creatives", status_code=303)


@app.post("/creatives/{cr_id}/delete")
def creatives_delete(cr_id: int, db: Session = Depends(get_db)):
    cr = db.get(Creative, cr_id)
    if cr:
        db.delete(cr)
        db.commit()
    return RedirectResponse("/creatives", status_code=303)


# ---------------------- ОФЕРИ ----------------------
@app.get("/offers")
def offers_list(request: Request, db: Session = Depends(get_db)):
    return render(request, "offers.html", db, active="offers",
                  offers=db.query(Offer).order_by(Offer.id.desc()).all())


@app.post("/offers/add")
def offers_add(
    db: Session = Depends(get_db),
    name: str = Form(...),
    vertical: str = Form("other"),
    tracking_link: str = Form(""),
    payout: str = Form("0"),
    postback_url: str = Form(""),
):
    db.add(Offer(name=name, vertical=vertical, tracking_link=tracking_link or None,
                 payout=_float(payout), postback_url=postback_url or None))
    db.commit()
    return RedirectResponse("/offers", status_code=303)


@app.post("/offers/{of_id}/delete")
def offers_delete(of_id: int, db: Session = Depends(get_db)):
    of = db.get(Offer, of_id)
    if of:
        db.delete(of)
        db.commit()
    return RedirectResponse("/offers", status_code=303)


# ---------------------- ПОСТИ (ручний трекінг) ----------------------
@app.get("/posts")
def posts_list(request: Request, db: Session = Depends(get_db)):
    return render(
        request, "posts.html", db, active="posts",
        posts=db.query(Post).order_by(Post.posted_at.desc()).all(),
        accounts=db.query(Account).all(), creatives=db.query(Creative).all(),
        offers=db.query(Offer).all(),
    )


@app.post("/posts/add")
def posts_add(
    db: Session = Depends(get_db),
    account_id: str = Form(None),
    creative_id: str = Form(None),
    offer_id: str = Form(None),
    platform: str = Form("tiktok"),
    url: str = Form(""),
    status: str = Form("posted"),
    views: str = Form("0"),
    likes: str = Form("0"),
    comments: str = Form("0"),
    shares: str = Form("0"),
    clicks: str = Form("0"),
    leads: str = Form("0"),
    revenue: str = Form("0"),
):
    post = Post(
        account_id=_int(account_id), creative_id=_int(creative_id), offer_id=_int(offer_id),
        platform=platform, url=url or None, status=status,
        views=_int(views) or 0, likes=_int(likes) or 0, comments=_int(comments) or 0,
        shares=_int(shares) or 0, clicks=_int(clicks) or 0, leads=_int(leads) or 0,
        revenue=_float(revenue), posted_at=datetime.utcnow(),
    )
    db.add(post)
    aid = _int(account_id)
    if aid:
        acc = db.get(Account, aid)
        if acc:
            acc.last_post_at = datetime.utcnow()
    cid = _int(creative_id)
    if cid:
        cr = db.get(Creative, cid)
        if cr:
            cr.used_count = (cr.used_count or 0) + 1
            if cr.status == "ready":
                cr.status = "used"
    db.commit()
    return RedirectResponse("/posts", status_code=303)


@app.post("/posts/{post_id}/delete")
def posts_delete(post_id: int, db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if post:
        db.delete(post)
        db.commit()
    return RedirectResponse("/posts", status_code=303)


# ---------------------- НАЛАШТУВАННЯ ----------------------
# Ці налаштування — глобальні (на застосунок), решта — у кожного користувача своя.
_GLOBAL_SETTING_KEYS = {"session_secret", "autorun", "ai_model_pulling"}


def get_setting(db, key, default=""):
    if key in _GLOBAL_SETTING_KEYS:
        s = db.query(Setting).filter(Setting.key == key).first()
        return s.value if s and s.value is not None else default
    oid = db.info.get("owner_id")
    s = (db.query(UserSetting)
         .filter(UserSetting.owner_id == oid, UserSetting.key == key).first())
    return s.value if s and s.value is not None else default


def set_setting(db, key, value):
    if key in _GLOBAL_SETTING_KEYS:
        s = db.query(Setting).filter(Setting.key == key).first()
        if s:
            s.value = value
        else:
            db.add(Setting(key=key, value=value))
        return
    oid = db.info.get("owner_id")
    s = (db.query(UserSetting)
         .filter(UserSetting.owner_id == oid, UserSetting.key == key).first())
    if s:
        s.value = value
    else:
        db.add(UserSetting(owner_id=oid, key=key, value=value))


# Креденшли API-додатків (для провайдерів інтеграцій).
_API_SETTING_KEYS = (
    "youtube_client_id", "youtube_client_secret",
    "tiktok_client_key", "tiktok_client_secret",
    "instagram_user_id", "instagram_access_token",
    "public_base_url",
    # Хмарні телефони
    "geelark_app_id", "geelark_api_key", "geelark_base_url",
)


def _api_cfg(db):
    return {k: get_setting(db, k, "") for k in _API_SETTING_KEYS}


def _llm(db):
    """Обраний LLM-провайдер: ('anthropic'|'ollama', cred, model).

    cred = API-ключ (anthropic) або base_url (ollama).
    """
    provider = get_setting(db, "llm_provider", "ollama")
    if provider == "ollama":
        return ("ollama",
                get_setting(db, "ollama_base_url", ai.OLLAMA_BASE),
                get_setting(db, "ollama_model", ai.OLLAMA_DEFAULT_MODEL))
    return ("anthropic",
            get_setting(db, "anthropic_api_key", ""),
            get_setting(db, "ai_model", ai.DEFAULT_MODEL))


def _redirect_base(request, db):
    """Базовий URL для OAuth-callback (публічний домен або поточний адрес)."""
    return (get_setting(db, "public_base_url", "").rstrip("/")
            or str(request.base_url).rstrip("/"))


# ---------------------- ПІДКЛЮЧЕННЯ АКАУНТА (режим + OAuth) ----------------------
@app.post("/accounts/{acc_id}/connection")
def account_connection(
    acc_id: int, db: Session = Depends(get_db),
    connection_mode: str = Form("device"),
    login_email: str = Form(""),
):
    acc = db.get(Account, acc_id)
    if acc:
        acc.connection_mode = connection_mode if connection_mode in CONNECTION_MODES else "device"
        acc.login_email = login_email or None
        db.commit()
    return RedirectResponse(f"/accounts/{acc_id}#connection", status_code=303)


@app.post("/accounts/{acc_id}/disconnect")
def account_disconnect(acc_id: int, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    if acc:
        acc.api_access_token = None
        acc.api_refresh_token = None
        acc.api_expiry = None
        acc.api_external_id = None
        acc.api_external_name = None
        db.add(Event(entity_type="account", entity_id=acc_id, level="info",
                     message=f"Від'єднано API для {acc.username}"))
        db.commit()
    return RedirectResponse(f"/accounts/{acc_id}#connection", status_code=303)


@app.get("/accounts/{acc_id}/oauth/{platform}/start")
def oauth_start(acc_id: int, platform: str, request: Request, db: Session = Depends(get_db)):
    acc = db.get(Account, acc_id)
    prov = integrations.provider(platform)
    if not acc or not prov or platform not in integrations.OAUTH_PLATFORMS:
        return RedirectResponse(f"/accounts/{acc_id}#connection", status_code=303)
    cfg = _api_cfg(db)
    if not prov.configured(cfg):
        return RedirectResponse(f"/accounts/{acc_id}#connection", status_code=303)
    redirect_uri = f"{_redirect_base(request, db)}/oauth/{platform}/callback"
    url = prov.auth_url(cfg, redirect_uri, state=str(acc_id))
    return RedirectResponse(url, status_code=303)


@app.get("/oauth/{platform}/callback")
def oauth_callback(platform: str, request: Request, db: Session = Depends(get_db),
                   code: str = "", state: str = "", error: str = ""):
    acc_id = _int(state)
    acc = db.get(Account, acc_id) if acc_id else None
    prov = integrations.provider(platform)
    if acc and prov and code and not error:
        cfg = _api_cfg(db)
        redirect_uri = f"{_redirect_base(request, db)}/oauth/{platform}/callback"
        try:
            tok = prov.exchange_code(cfg, code, redirect_uri)
            if tok.get("access_token"):
                acc.api_access_token = tok.get("access_token")
            if tok.get("refresh_token"):
                acc.api_refresh_token = tok.get("refresh_token")
            acc.connection_mode = "api"
            db.add(Event(entity_type="account", entity_id=acc.id, level="info",
                         message=f"Під'єднано {platform} через OAuth для {acc.username}"))
            db.commit()
        except Exception as e:
            db.add(Event(entity_type="account", entity_id=acc.id, level="error",
                         message=f"OAuth {platform} не вдався: {e}"))
            db.commit()
    return RedirectResponse(f"/accounts/{acc_id}#connection" if acc_id else "/accounts",
                            status_code=303)


@app.get("/settings")
def settings_page(request: Request, db: Session = Depends(get_db)):
    s = {
        "anthropic_api_key": get_setting(db, "anthropic_api_key", ""),
        "ai_model": get_setting(db, "ai_model", ai.DEFAULT_MODEL),
        "default_platform": get_setting(db, "default_platform", "tiktok"),
        "default_niche": get_setting(db, "default_niche", ""),
        "daily_limit": get_setting(db, "daily_limit", "3"),
        "public_base_url": get_setting(db, "public_base_url", ""),
        "youtube_client_id": get_setting(db, "youtube_client_id", ""),
        "youtube_client_secret": get_setting(db, "youtube_client_secret", ""),
        "tiktok_client_key": get_setting(db, "tiktok_client_key", ""),
        "tiktok_client_secret": get_setting(db, "tiktok_client_secret", ""),
        "instagram_user_id": get_setting(db, "instagram_user_id", ""),
        "instagram_access_token": get_setting(db, "instagram_access_token", ""),
        "llm_provider": get_setting(db, "llm_provider", "ollama"),
        "ollama_base_url": get_setting(db, "ollama_base_url", ai.OLLAMA_BASE),
        "ollama_model": get_setting(db, "ollama_model", ai.OLLAMA_DEFAULT_MODEL),
        # Хмарні телефони (GeeLark)
        "geelark_app_id": get_setting(db, "geelark_app_id", ""),
        "geelark_api_key": get_setting(db, "geelark_api_key", ""),
        "geelark_base_url": get_setting(db, "geelark_base_url", ""),
    }
    cfg = _api_cfg(db)
    prov_status = {p: integrations.provider(p).configured(cfg) for p in PLATFORMS}
    cloud_status = {p.name: p.configured(cfg) for p in cloud.all_providers()}
    oll = ai.ollama_status(s["ollama_base_url"])
    ai_pulling = get_setting(db, "ai_model_pulling", "")
    ai_ready = oll.get("ok") and (s["ollama_model"] in oll.get("models", []))
    return render(request, "settings.html", db, active="settings", s=s,
                  adb=device.adb_available(), adb_path=device.ADB,
                  ios_ok=ios.adb_available(), upload_dir=UPLOAD_DIR,
                  db_url=str(engine.url), prov_status=prov_status,
                  cloud_status=cloud_status, ollama=oll,
                  ai_pulling=ai_pulling, ai_ready=ai_ready)


@app.post("/settings")
def settings_save(
    db: Session = Depends(get_db),
    anthropic_api_key: str = Form(""),
    ai_model: str = Form(""),
    default_platform: str = Form("tiktok"),
    default_niche: str = Form(""),
    daily_limit: str = Form("3"),
    public_base_url: str = Form(""),
    youtube_client_id: str = Form(""),
    youtube_client_secret: str = Form(""),
    tiktok_client_key: str = Form(""),
    tiktok_client_secret: str = Form(""),
    instagram_user_id: str = Form(""),
    instagram_access_token: str = Form(""),
    llm_provider: str = Form("anthropic"),
    ollama_base_url: str = Form(""),
    ollama_model: str = Form(""),
    geelark_app_id: str = Form(""),
    geelark_api_key: str = Form(""),
    geelark_base_url: str = Form(""),
):
    # Порожнє поле секрету = не змінювати (щоб не стирати збережений)
    if anthropic_api_key.strip():
        set_setting(db, "anthropic_api_key", anthropic_api_key.strip())
    set_setting(db, "llm_provider", llm_provider if llm_provider in ("anthropic", "ollama") else "anthropic")
    set_setting(db, "ollama_base_url", ollama_base_url.strip() or ai.OLLAMA_BASE)
    set_setting(db, "ollama_model", ollama_model.strip() or ai.OLLAMA_DEFAULT_MODEL)
    set_setting(db, "ai_model", ai_model or ai.DEFAULT_MODEL)
    set_setting(db, "default_platform", default_platform)
    set_setting(db, "default_niche", default_niche)
    set_setting(db, "daily_limit", daily_limit)
    set_setting(db, "public_base_url", public_base_url.strip())
    set_setting(db, "youtube_client_id", youtube_client_id.strip())
    if youtube_client_secret.strip():
        set_setting(db, "youtube_client_secret", youtube_client_secret.strip())
    set_setting(db, "tiktok_client_key", tiktok_client_key.strip())
    if tiktok_client_secret.strip():
        set_setting(db, "tiktok_client_secret", tiktok_client_secret.strip())
    set_setting(db, "instagram_user_id", instagram_user_id.strip())
    if instagram_access_token.strip():
        set_setting(db, "instagram_access_token", instagram_access_token.strip())
    # Хмарні телефони (GeeLark). API-ключ — секрет: порожнє = не стирати.
    set_setting(db, "geelark_app_id", geelark_app_id.strip())
    if geelark_api_key.strip():
        set_setting(db, "geelark_api_key", geelark_api_key.strip())
    set_setting(db, "geelark_base_url", geelark_base_url.strip())
    db.commit()
    return RedirectResponse("/settings", status_code=303)


@app.post("/settings/backup")
def settings_backup(request: Request, db: Session = Depends(get_db)):
    url = str(engine.url)
    if url.startswith("sqlite"):
        src = os.path.join(DATA_DIR, "arbitrage.db")
        bdir = os.path.join(DATA_DIR, "backups")
        os.makedirs(bdir, exist_ok=True)
        dst = os.path.join(bdir, f"arbitrage-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.db")
        if os.path.exists(src):
            shutil.copy2(src, dst)
            db.add(Event(entity_type="system", level="info",
                         message=f"Бекап БД: backups/{os.path.basename(dst)}"))
        else:
            db.add(Event(entity_type="system", level="warning", message="Бекап: файл БД не знайдено"))
    else:
        db.add(Event(entity_type="system", level="info",
                     message="Бекап: для PostgreSQL використовуй pg_dump"))
    db.commit()
    return RedirectResponse("/settings", status_code=303)


def _pull_worker(base, model):
    ai.ollama_pull(base, model)
    from .database import SessionLocal
    db = SessionLocal()
    try:
        set_setting(db, "ai_model_pulling", "")
        db.commit()
    finally:
        db.close()


@app.post("/settings/ai_setup")
def ai_setup(db: Session = Depends(get_db)):
    """Увімкнути вбудований AI: провайдер=Ollama + авто-завантаження малої моделі."""
    set_setting(db, "llm_provider", "ollama")
    base = get_setting(db, "ollama_base_url", ai.OLLAMA_BASE)
    model = get_setting(db, "ollama_model", ai.OLLAMA_DEFAULT_MODEL)
    db.commit()
    st = ai.ollama_status(base)
    if not st.get("ok"):
        db.add(Event(entity_type="system", level="warning",
                     message="AI-двигун: Ollama не запущена. Встанови з ollama.com і запусти `ollama serve`."))
        db.commit()
        return RedirectResponse("/settings", status_code=303)
    if model not in st.get("models", []):
        set_setting(db, "ai_model_pulling", model)
        db.commit()
        threading.Thread(target=_pull_worker, args=(base, model), daemon=True).start()
        db.add(Event(entity_type="system", level="info", message=f"AI-двигун: завантаження моделі {model}…"))
    else:
        db.add(Event(entity_type="system", level="info", message=f"AI-двигун готовий: {model}"))
    db.commit()
    return RedirectResponse("/settings", status_code=303)


# ---------------------- AI-АНАЛІТИКА ----------------------
def _ai_summary(db):
    by_status = dict(db.query(Account.status, func.count(Account.id)).group_by(Account.status).all())
    by_platform = dict(db.query(Account.platform, func.count(Account.id)).group_by(Account.platform).all())
    by_niche = dict(db.query(Account.niche, func.count(Account.id)).group_by(Account.niche).all())
    totals = db.query(
        func.coalesce(func.sum(Post.views), 0),
        func.coalesce(func.sum(Post.clicks), 0),
        func.coalesce(func.sum(Post.revenue), 0.0),
    ).one()
    top = [{
        "platform": p.platform,
        "account": p.account.username if p.account else None,
        "views": p.views, "clicks": p.clicks, "revenue": p.revenue,
    } for p in db.query(Post).order_by(Post.views.desc()).limit(8).all()]
    return {
        "accounts_by_status": by_status,
        "accounts_by_platform": by_platform,
        "accounts_by_niche": {k: v for k, v in by_niche.items() if k},
        "totals": {"views": int(totals[0]), "clicks": int(totals[1]), "revenue": float(totals[2])},
        "top_posts": top,
    }


@app.get("/ai")
def ai_page(request: Request, db: Session = Depends(get_db)):
    key = get_setting(db, "anthropic_api_key")
    return render(request, "ai.html", db, active="ai",
                  has_key=bool(key), model=get_setting(db, "ai_model", ai.DEFAULT_MODEL),
                  result=None, summary=_ai_summary(db))


@app.post("/ai/run")
def ai_run(request: Request, db: Session = Depends(get_db)):
    key = get_setting(db, "anthropic_api_key")
    model = get_setting(db, "ai_model", ai.DEFAULT_MODEL)
    summary = _ai_summary(db)
    result = ai.analyze(key, summary, model)
    db.add(Event(entity_type="system", level="info", message="Запущено AI-аналіз"))
    db.commit()
    return render(request, "ai.html", db, active="ai",
                  has_key=bool(key), model=model, result=result, summary=summary)


# ---------------------- ВІДМІНА ДІЙ (журнал) ----------------------
@app.post("/events/{event_id}/undo")
def event_undo(event_id: int, request: Request, db: Session = Depends(get_db)):
    ev = db.get(Event, event_id)
    if ev and ev.undoable and not ev.undone:
        if ev.action == "account_add":
            a = db.get(Account, ev.entity_id)
            if a:
                db.delete(a)
        elif ev.action == "scenario":
            for t in db.query(Task).filter(Task.scenario_id == ev.entity_id).all():
                db.delete(t)
            sc = db.get(Scenario, ev.entity_id)
            if sc:
                db.delete(sc)
        elif ev.action == "post_run":
            p = db.get(Post, ev.entity_id)
            if p:
                db.delete(p)
        ev.undone = 1
        db.add(Event(entity_type="system", level="warning", message=f"Відмінено: {ev.message}"))
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/"), status_code=303)


# ---------------------- ПЕРЕВІРКА ПІДКЛЮЧЕННЯ ----------------------
@app.post("/emulators/{emu_id}/check")
def emulator_check(emu_id: int, request: Request, db: Session = Depends(get_db)):
    e = db.get(Emulator, emu_id)
    if e:
        be = ios if e.os == "ios" else device
        ok = bool(e.adb_serial) and be.adb_available() and be.is_connected(e.adb_serial)
        e.status = "online" if ok else "offline"
        db.add(Event(entity_type="emulator", entity_id=e.id, level="info" if ok else "warning",
                     message=f"Перевірка {e.name}: {'онлайн' if ok else 'офлайн'}"))
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/emulators"), status_code=303)


@app.post("/machines/{mid}/check")
def machine_check(mid: int, request: Request, db: Session = Depends(get_db)):
    m = db.get(Machine, mid)
    if m:
        online = db.query(func.count(Emulator.id)).filter(
            Emulator.machine_id == mid, Emulator.status.in_(("online", "running"))).scalar() or 0
        m.status = "online"
        db.add(Event(entity_type="machine", entity_id=m.id, level="info",
                     message=f"Перевірка {m.name}: {online} активних емуляторів"))
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/emulators"), status_code=303)


# ---------------------- АВТООНОВЛЕННЯ ДАШБОРДУ (JSON) ----------------------
@app.get("/api/dashboard")
def api_dashboard(db: Session = Depends(get_db)):
    totals = db.query(
        func.coalesce(func.sum(Post.views), 0),
        func.coalesce(func.sum(Post.clicks), 0),
        func.coalesce(func.sum(Post.leads), 0),
        func.coalesce(func.sum(Post.revenue), 0.0),
    ).one()
    recent = [{
        "platform": p.platform,
        "account": p.account.username if p.account else "—",
        "account_id": p.account_id,
        "views": p.views, "clicks": p.clicks, "revenue": p.revenue,
        "when": p.posted_at.strftime("%d.%m %H:%M") if p.posted_at else "",
    } for p in db.query(Post).order_by(Post.posted_at.desc()).limit(8).all()]
    return {
        "views": int(totals[0]), "clicks": int(totals[1]),
        "leads": int(totals[2]), "revenue": round(float(totals[3]), 2),
        "accounts": db.query(func.count(Account.id)).scalar() or 0,
        "posts": db.query(func.count(Post.id)).scalar() or 0,
        "recent": recent,
        "ts": datetime.utcnow().strftime("%H:%M:%S"),
    }


# ---------------------- ПЛАНУВАЛЬНИК (календар на місяць) ----------------------
_MONTHS = ["", "Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень",
           "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень"]


@app.get("/calendar")
def calendar_page(request: Request, db: Session = Depends(get_db), year: int = 0, month: int = 0):
    today = date.today()
    y = year or today.year
    m = month or today.month
    acc_map = {a.id: a for a in db.query(Account).all()}
    cr_map = {c.id: c.title for c in db.query(Creative).all()}
    by_day = {}
    for t in db.query(Task).filter(Task.run_at.isnot(None)).all():
        if t.run_at and t.run_at.year == y and t.run_at.month == m:
            try:
                payload = json.loads(t.payload) if t.payload else {}
            except Exception:
                payload = {}
            acc = acc_map.get(t.account_id)
            by_day.setdefault(t.run_at.day, []).append({
                "id": t.id, "time": t.run_at.strftime("%H:%M"),
                "account": acc.username if acc else "—",
                "platform": acc.platform if acc else "",
                "creative": cr_map.get(payload.get("creative_id"), "—"),
                "status": t.status,
            })
    weeks = calmod.Calendar(firstweekday=0).monthdayscalendar(y, m)
    pm, py = (m - 1, y) if m > 1 else (12, y - 1)
    nm, ny = (m + 1, y) if m < 12 else (1, y + 1)
    return render(
        request, "calendar.html", db, active="calendar",
        year=y, month=m, month_name=_MONTHS[m], weeks=weeks, by_day=by_day,
        today_day=(today.day if (today.year == y and today.month == m) else 0),
        prev={"y": py, "m": pm}, next={"y": ny, "m": nm},
        total=sum(len(v) for v in by_day.values()),
        accounts=db.query(Account).all(),
        creatives=db.query(Creative).order_by(Creative.id.desc()).all(),
    )


@app.post("/calendar/add")
def calendar_add(
    db: Session = Depends(get_db),
    account_id: str = Form(None),
    creative_id: str = Form(None),
    day: str = Form(...),
    time: str = Form("10:00"),
):
    try:
        dt = datetime.strptime(f"{day} {time}", "%Y-%m-%d %H:%M")
    except Exception:
        dt = datetime.utcnow()
    aid = _int(account_id)
    cid = _int(creative_id)
    acc = db.get(Account, aid) if aid else None
    db.add(Task(account_id=aid, type="post", run_at=dt, status="queued",
                payload=json.dumps({"creative_id": cid})))
    db.add(Event(entity_type="account", entity_id=aid or 0, level="info",
                 message=f"Заплановано пост на {dt.strftime('%d.%m %H:%M')}"
                         + (f" · {acc.username}" if acc else "")))
    db.commit()
    return RedirectResponse(f"/calendar?year={dt.year}&month={dt.month}", status_code=303)


# ---------------------- ЗАДАЧІ / ВИКОНАННЯ ЧЕРГИ (Етап 3) ----------------------
@app.get("/tasks")
def tasks_page(request: Request, db: Session = Depends(get_db)):
    acc_map = {a.id: a for a in db.query(Account).all()}
    cr_map = {c.id: c.title for c in db.query(Creative).all()}
    rows = []
    for t in db.query(Task).order_by(Task.id.desc()).all():
        try:
            payload = json.loads(t.payload) if t.payload else {}
        except Exception:
            payload = {}
        try:
            result = json.loads(t.result) if t.result else None
        except Exception:
            result = None
        acc = acc_map.get(t.account_id)
        rows.append({
            "id": t.id, "account": acc.username if acc else "—", "type": t.type,
            "when": t.run_at.strftime("%d.%m %H:%M") if t.run_at else "—",
            "status": t.status,
            "creative": cr_map.get(payload.get("creative_id"), "") if isinstance(payload, dict) else "",
            "mode": (result or {}).get("mode") if isinstance(result, dict) else None,
            "log": (result or {}).get("log", []) if isinstance(result, dict) else [],
            "error": t.error,
        })
    counts = dict(db.query(Task.status, func.count(Task.id)).group_by(Task.status).all())
    return render(request, "tasks.html", db, active="tasks", rows=rows, counts=counts,
                  autorun=(get_setting(db, "autorun", "0") == "1"))


@app.post("/tasks/{task_id}/run")
def task_run(task_id: int, request: Request, db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if t and t.status in ("queued", "error"):
        runner.execute_task(db, t)
    return RedirectResponse(request.headers.get("referer", "/tasks"), status_code=303)


@app.post("/tasks/run_all")
def tasks_run_all(request: Request, db: Session = Depends(get_db)):
    n = runner.run_all_queued(db)
    db.add(Event(entity_type="system", level="info", message=f"Запущено чергу вручну: {n} задач"))
    db.commit()
    return RedirectResponse(request.headers.get("referer", "/tasks"), status_code=303)


@app.post("/tasks/autorun")
def tasks_autorun(request: Request, db: Session = Depends(get_db), enabled: str = Form("0")):
    set_setting(db, "autorun", "1" if enabled == "1" else "0")
    db.add(Event(entity_type="system", level="info",
                 message="Автозапуск черги " + ("увімкнено" if enabled == "1" else "вимкнено")))
    db.commit()
    return RedirectResponse(request.headers.get("referer", "/tasks"), status_code=303)


# ---------------------- КОНТЕНТ-ДВИЖОК (Етап 1) ----------------------
def _list_sources():
    out = []
    for root, _, files in os.walk(UPLOAD_DIR):
        for f in files:
            full = os.path.join(root, f)
            if os.path.relpath(root, UPLOAD_DIR).startswith("engine"):
                continue
            out.append(os.path.relpath(full, UPLOAD_DIR))
    return sorted(out)


@app.get("/engine")
def engine_page(request: Request, db: Session = Depends(get_db)):
    creatives = db.query(Creative).order_by(Creative.id.desc()).all()
    no_caption = sum(1 for c in creatives if not c.caption)
    return render(request, "engine.html", db, active="engine",
                  ffmpeg=content_engine.ffmpeg_available(),
                  has_key=bool(get_setting(db, "anthropic_api_key")),
                  creatives=creatives, no_caption_count=no_caption,
                  sources=_list_sources())


@app.post("/engine/captions")
def engine_captions(db: Session = Depends(get_db)):
    key = get_setting(db, "anthropic_api_key")
    model = get_setting(db, "ai_model", ai.DEFAULT_MODEL)
    n = 0
    for c in db.query(Creative).all():
        if c.caption:
            continue
        res = content_engine.caption_ai(key, c.niche, c.title, "tiktok", model) if key else None
        if res and res[0]:
            c.caption, c.hashtags = res[0], (res[1] or c.hashtags)
        else:
            cap, tags = content_engine.caption_local(c.niche, c.title)
            c.caption = cap
            c.hashtags = c.hashtags or tags
        n += 1
    db.add(Event(entity_type="system", level="info",
                 message=f"Згенеровано підписи: {n} креативів" + (" (AI)" if key else " (шаблони)")))
    db.commit()
    return RedirectResponse("/engine", status_code=303)


@app.post("/engine/clip")
def engine_clip(
    db: Session = Depends(get_db),
    source: str = Form(...),
    length: str = Form("30"),
    count: str = Form("5"),
    niche: str = Form(""),
):
    src = os.path.join(UPLOAD_DIR, source)
    out_dir = os.path.join(UPLOAD_DIR, "engine")
    clips = content_engine.clip(src, out_dir, _int(length) or 30, _int(count) or 5)
    made = 0
    for p in clips:
        rel = os.path.relpath(p, UPLOAD_DIR)
        cap, tags = content_engine.caption_local(niche)
        db.add(Creative(title=os.path.basename(p), source="engine:clip", file_path=rel,
                        status="ready", niche=niche or None, caption=cap, hashtags=tags))
        made += 1
    db.add(Event(entity_type="system", level="info" if made else "warning",
                 message=(f"Нарізка: створено {made} кліпів" if made
                          else "Нарізка не вдалася (немає ffmpeg або файлу)")))
    db.commit()
    return RedirectResponse("/engine", status_code=303)


def _process_creative(db, c, profile, copies):
    """Унікалізувати один креатив у `copies` варіантів. Повертає (made, applied)."""
    if not c or not c.file_path:
        return 0, []
    src = os.path.join(UPLOAD_DIR, c.file_path)
    out_dir = os.path.join(UPLOAD_DIR, "engine")
    os.makedirs(out_dir, exist_ok=True)
    kind = content_engine.media_kind(c.file_path)
    ext = ".mp4" if kind == "video" else os.path.splitext(c.file_path)[1].lower()
    tag = "HD-унік." if profile == "enhance" else "унік."
    n = max(1, min(_int(copies) or 1, 20))
    made, last_applied = 0, []
    for i in range(n):
        out = os.path.join(
            out_dir, f"uniq_{c.id}_{profile}_{int(datetime.utcnow().timestamp())}_{i}{ext}")
        res = content_engine.uniquify_media(src, out, profile=profile)
        if res.get("ok"):
            rel = os.path.relpath(res["out"], UPLOAD_DIR)
            cap, tags = content_engine.caption_local(c.niche, c.title)
            suffix = f" ({tag})" if n == 1 else f" ({tag} #{i + 1})"
            db.add(Creative(title=f"{c.title}{suffix}", source=f"engine:uniquify:{profile}",
                            file_path=rel, status="ready", niche=c.niche,
                            caption=cap, hashtags=tags))
            made += 1
            last_applied = res.get("applied", [])
    return made, last_applied


@app.post("/engine/upload")
async def engine_upload(db: Session = Depends(get_db),
                        files: List[UploadFile] = File(...), niche: str = Form("")):
    """Прямий аплоад відео/фото у бібліотеку (окрема функція: закинув → обрав → унікалізував)."""
    lib_dir = os.path.join(UPLOAD_DIR, "library")
    os.makedirs(lib_dir, exist_ok=True)
    added = 0
    for f in files:
        if not f or not f.filename:
            continue
        safe = os.path.basename(f.filename)
        dest = os.path.join(lib_dir, f"{int(datetime.utcnow().timestamp())}_{safe}")
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        rel = os.path.relpath(dest, UPLOAD_DIR)
        kind = content_engine.media_kind(safe)
        db.add(Creative(title=safe, source="library:upload", file_path=rel,
                        status="raw", niche=niche or None))
        added += 1
    db.add(Event(entity_type="system", level="info" if added else "warning",
                 message=f"У бібліотеку завантажено {added} файл(ів)"))
    db.commit()
    return RedirectResponse("/engine#library", status_code=303)


@app.post("/engine/uniquify/{creative_id}")
def engine_uniquify(creative_id: int, db: Session = Depends(get_db),
                    profile: str = Form("enhance"), copies: str = Form("1")):
    c = db.get(Creative, creative_id)
    if not c or not c.file_path:
        return RedirectResponse("/engine#library", status_code=303)
    if profile not in content_engine.PROFILES:
        profile = "enhance"
    made, applied = _process_creative(db, c, profile, copies)
    if made:
        extra = (" · " + ", ".join(applied)) if applied else ""
        db.add(Event(entity_type="system", level="info",
                     message=f"Оброблено «{c.title}» ({profile}): {made} варіант(и){extra}"))
    else:
        db.add(Event(entity_type="system", level="warning",
                     message="Обробка не вдалася (немає ffmpeg або непідтримуваний файл)"))
    db.commit()
    return RedirectResponse("/engine#library", status_code=303)


@app.post("/engine/uniquify_batch")
def engine_uniquify_batch(db: Session = Depends(get_db),
                          ids: List[str] = Form(None),
                          profile: str = Form("enhance"), copies: str = Form("1")):
    """Унікалізувати всі обрані файли одним кліком (батч)."""
    if profile not in content_engine.PROFILES:
        profile = "enhance"
    id_list = []
    for raw in (ids or []):
        for part in str(raw).split(","):
            v = _int(part)
            if v:
                id_list.append(v)
    total_made, done_files = 0, 0
    for cid in id_list:
        c = db.get(Creative, cid)
        if not c:
            continue
        made, _ = _process_creative(db, c, profile, copies)
        if made:
            done_files += 1
            total_made += made
    if total_made:
        db.add(Event(entity_type="system", level="info",
                     message=f"Батч-унікалізація ({profile}): оброблено {done_files} файл(ів) "
                             f"→ {total_made} варіант(ів)"))
    else:
        db.add(Event(entity_type="system", level="warning",
                     message="Батч-унікалізація: нічого не оброблено (обери файли; потрібен ffmpeg)"))
    db.commit()
    return RedirectResponse("/engine#library", status_code=303)


# ---------------------- ТРЕКІНГ МЕТРИК (Етап 4) ----------------------
def _offer_url(post):
    offer = post.offer or (post.account.offer if post.account else None)
    if offer and offer.tracking_link:
        link = offer.tracking_link
        sep = "&" if "?" in link else "?"
        return f"{link}{sep}sub1={post.id}&sub2={post.account_id or ''}"
    return None


@app.get("/r/{post_id}")
def click_redirect(post_id: int, db: Session = Depends(get_db)):
    """Трекер кліків: рахує клік і веде на офер."""
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="no post")
    post.clicks = (post.clicks or 0) + 1
    db.add(Metric(entity_type="post", entity_id=post.id, clicks=1))
    db.commit()
    return RedirectResponse(_offer_url(post) or "/", status_code=302)


@app.get("/postback")
def postback(db: Session = Depends(get_db), post: str = "", event: str = "lead",
            payout: str = "0", token: str = ""):
    """Вхідний CPA-постбек від мережі: зараховує лід/продаж посту."""
    tok = get_setting(db, "postback_token", "")
    if tok and token != tok:
        return {"ok": False, "error": "invalid token"}
    p = db.get(Post, _int(post)) if _int(post) else None
    if not p:
        return {"ok": False, "error": "post not found"}
    pay = _float(payout)
    if event in ("lead", "sale", "conversion", "reg", "dep"):
        p.leads = (p.leads or 0) + 1
        p.revenue = (p.revenue or 0) + pay
        db.add(Metric(entity_type="post", entity_id=p.id, leads=1, revenue=pay))
    elif event == "click":
        p.clicks = (p.clicks or 0) + 1
        db.add(Metric(entity_type="post", entity_id=p.id, clicks=1))
    db.add(Event(entity_type="post", entity_id=p.id, level="info",
                 message=f"Постбек: {event} +${pay} (пост #{p.id})"))
    db.commit()
    return {"ok": True, "post": p.id, "event": event, "payout": pay}


@app.post("/metrics/snapshot")
def metrics_snapshot(request: Request, db: Session = Depends(get_db)):
    n = 0
    for p in db.query(Post).all():
        db.add(Metric(entity_type="post", entity_id=p.id, views=p.views, likes=p.likes,
                      clicks=p.clicks, leads=p.leads, revenue=p.revenue, retention=p.retention or 0))
        n += 1
    db.add(Event(entity_type="system", level="info", message=f"Знімок метрик: {n} постів"))
    db.commit()
    return RedirectResponse(request.headers.get("referer", "/tracking"), status_code=303)


@app.post("/tracking/token")
def tracking_token(request: Request, db: Session = Depends(get_db), postback_token: str = Form("")):
    set_setting(db, "postback_token", postback_token.strip())
    db.commit()
    return RedirectResponse("/tracking", status_code=303)


@app.get("/tracking")
def tracking_page(request: Request, db: Session = Depends(get_db)):
    posts = db.query(Post).order_by(Post.posted_at.desc()).all()
    base = str(request.base_url).rstrip("/")
    rows = []
    for p in posts:
        offer = p.offer or (p.account.offer if p.account else None)
        rows.append({
            "id": p.id, "account": p.account.username if p.account else "—",
            "platform": p.platform, "views": p.views, "clicks": p.clicks,
            "leads": p.leads, "revenue": p.revenue, "retention": p.retention or 0,
            "track": f"{base}/r/{p.id}", "offer": offer.name if offer else "—",
        })
    history = db.query(Metric).order_by(Metric.ts.desc()).limit(25).all()
    tok = get_setting(db, "postback_token", "")
    postback_url = f"{base}/postback?post={{POST_ID}}&event=lead&payout={{PAYOUT}}" + (f"&token={tok}" if tok else "")
    totals = db.query(
        func.coalesce(func.sum(Post.views), 0),
        func.coalesce(func.sum(Post.clicks), 0),
        func.coalesce(func.sum(Post.leads), 0),
        func.coalesce(func.sum(Post.revenue), 0.0),
    ).one()
    return render(request, "tracking.html", db, active="tracking", rows=rows, history=history,
                  postback_url=postback_url, token=tok,
                  snapshots=db.query(func.count(Metric.id)).scalar() or 0,
                  totals={"views": int(totals[0]), "clicks": int(totals[1]),
                          "leads": int(totals[2]), "revenue": round(float(totals[3]), 2)})


# ---------------------- DOCKER-ФЕРМА (redroid) ----------------------
DOCKER_DIR = os.path.join(DATA_DIR, "docker")


def _compose_text(count, base_port=5555):
    """Згенерувати docker-compose для N Android-емуляторів (redroid)."""
    head = (
        "# Згенеровано автоматично. Запуск:  docker compose -f redroid-compose.yml up -d\n"
        "# Потрібне ядро з binder/ashmem (Linux-хост або VM). Деталі — docker/README.md\n"
        "services:\n"
    )
    svc = []
    conns = []
    for i in range(count):
        port = base_port + i
        svc.append(
            f"  redroid-{i}:\n"
            f"    image: redroid/redroid:13.0.0-latest\n"
            f"    container_name: redroid-{i}\n"
            f"    privileged: true\n"
            f"    ports:\n"
            f"      - \"{port}:5555\"\n"
            f"    volumes:\n"
            f"      - ./data/redroid-{i}:/data\n"
            f"    command:\n"
            f"      - androidboot.redroid_width=720\n"
            f"      - androidboot.redroid_height=1280\n"
            f"      - androidboot.redroid_dpi=320\n"
        )
        conns.append(f"adb connect 127.0.0.1:{port}")
    return head + "\n".join(svc), conns


@app.get("/farm")
def farm_page(request: Request, db: Session = Depends(get_db), count: int = 5):
    count = max(1, min(count, 50))
    compose, conns = _compose_text(count)
    return render(request, "farm.html", db, active="farm",
                  count=count, compose=compose, conns=conns,
                  emulators=db.query(Emulator).order_by(Emulator.id.desc()).all())


@app.post("/farm/generate")
def farm_generate(request: Request, db: Session = Depends(get_db),
                  count: str = Form("5"), create_emulators: str = Form("0")):
    n = max(1, min(_int(count) or 5, 50))
    compose, conns = _compose_text(n)
    os.makedirs(os.path.join(DOCKER_DIR, "data"), exist_ok=True)
    path = os.path.join(DOCKER_DIR, "redroid-compose.yml")
    with open(path, "w") as f:
        f.write(compose)
    made = 0
    if create_emulators == "1":
        for i in range(n):
            serial = f"127.0.0.1:{5555 + i}"
            exists = db.query(Emulator).filter(Emulator.adb_serial == serial).first()
            if not exists:
                db.add(Emulator(name=f"redroid-{i}", os="android", type="redroid",
                                adb_serial=serial, status="offline"))
                made += 1
    db.add(Event(entity_type="system", level="info",
                 message=f"Згенеровано ферму redroid на {n} пристроїв"
                         + (f", створено {made} емуляторів" if made else "")))
    db.commit()
    return RedirectResponse(f"/farm?count={n}", status_code=303)


@app.post("/emulators/scan")
def emulators_scan(request: Request, db: Session = Depends(get_db)):
    """Авто-детект підключених пристроїв (adb/iOS) і додавання нових одним кліком."""
    found = []
    for be, ostype in ((device, "android"), (ios, "ios")):
        try:
            if be.adb_available():
                for serial in be.list_devices():
                    found.append((serial, ostype, be))
        except Exception:
            pass
    added = 0
    for serial, ostype, be in found:
        if db.query(Emulator).filter(Emulator.adb_serial == serial).first():
            continue
        model = None
        try:
            model = be.device_model(serial)
        except Exception:
            pass
        db.add(Emulator(name=model or serial, os=ostype,
                        type="redroid" if ":" in serial else ("Real iPhone" if ostype == "ios" else "Android"),
                        adb_serial=serial, status="online"))
        added += 1
    db.add(Event(entity_type="system", level="info",
                 message=f"Сканування пристроїв: знайдено {len(found)}, додано {added}"))
    db.commit()
    return RedirectResponse(request.headers.get("referer", "/emulators"), status_code=303)


# ---------------------- КОНЕКТОР ПРИСТРОЇВ / СТІНА ЕКРАНІВ ----------------------
def _emu_backend(emu):
    return ios if (emu and (emu.os or "android") == "ios") else device


@app.post("/emulators/add_cloud")
def emulator_add_cloud(request: Request, db: Session = Depends(get_db),
                       name: str = Form(""), provider: str = Form("manual"),
                       endpoint: str = Form(""), os_type: str = Form("android")):
    ep = (endpoint or "").strip()
    e = Emulator(name=(name or ep or "Пристрій"), os=os_type or "android",
                 type=provider or "cloud", provider=provider or "manual",
                 adb_serial=ep or None, status="offline")
    db.add(e)
    db.flush()
    be = _emu_backend(e)
    if ep and be.adb_available() and ":" in ep:
        be.connect(ep)
        e.status = "online" if be.is_connected(ep) else "offline"
    db.add(Event(entity_type="emulator", entity_id=e.id, level="info",
                 message=f"Додано пристрій {e.name} ({provider})"))
    db.commit()
    return RedirectResponse("/wall", status_code=303)


@app.post("/emulators/{eid}/connect")
def emulator_connect(eid: int, request: Request, db: Session = Depends(get_db)):
    e = db.get(Emulator, eid)
    be = _emu_backend(e)
    if e and e.adb_serial and be.adb_available():
        if (e.os or "android") != "ios" and ":" in e.adb_serial:
            be.connect(e.adb_serial)
        e.status = "online" if be.is_connected(e.adb_serial) else "offline"
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/wall"), status_code=303)


@app.get("/emulators/{eid}/screen.png")
def emulator_screen(eid: int, db: Session = Depends(get_db)):
    e = db.get(Emulator, eid)
    if not e:
        raise HTTPException(status_code=503, detail="no device")
    be = _emu_backend(e)
    img = None
    # 1) Основний шлях — кадр через ADB (працює і для хмарних телефонів).
    if e.adb_serial and be.adb_available():
        img = be.screencap(e.adb_serial)
    # 2) Fallback — скрін через API провайдера, якщо ADB недоступний/без кадру
    #    (напр. панель крутиться на сервері без adb). Де провайдер це вміє.
    if not img and getattr(e, "cloud_id", None):
        prov = cloud.provider(e.provider)
        if prov:
            try:
                img = prov.screenshot(_api_cfg(db), e.cloud_id)
            except Exception:
                img = None
    if not img:
        raise HTTPException(status_code=503, detail="no frame")
    return Response(content=img, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/emulators/{eid}/bind")
def emulator_bind(eid: int, request: Request, db: Session = Depends(get_db),
                  account_id: str = Form(...), proxy_id: str = Form("")):
    e = db.get(Emulator, eid)
    acc = db.get(Account, _int(account_id)) if _int(account_id) else None
    if e and acc:
        acc.emulator_id = eid
        pid = _int(proxy_id)
        if pid:
            acc.proxy_id = pid
            px = db.get(Proxy, pid)
            if px:
                px.status = "assigned"
        db.add(Event(entity_type="account", entity_id=acc.id, level="info",
                     message=f"{acc.username} прив'язано до пристрою {e.name}"))
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/wall"), status_code=303)


@app.get("/wall")
def wall_page(request: Request, db: Session = Depends(get_db)):
    emus = db.query(Emulator).order_by(Emulator.id.desc()).all()
    cfg = _api_cfg(db)
    # Провайдери з API-керуванням (старт/стоп через хмару), окрім ручного/netadb.
    _api_providers = {p.name for p in cloud.all_providers()} - {"manual", "netadb"}
    rows = []
    for e in emus:
        be = _emu_backend(e)
        connected = bool(e.adb_serial and be.adb_available()
                         and e.adb_serial in be.list_devices())
        is_cloud = (e.provider in _api_providers)
        prov = cloud.provider(e.provider) if is_cloud else None
        rows.append({
            "e": e, "connected": connected,
            "is_cloud": is_cloud,
            "cloud_ready": bool(prov and prov.configured(cfg)),
            "accounts": db.query(Account).filter(Account.emulator_id == e.id).all(),
        })
    online = sum(1 for r in rows if r["connected"])
    cloud_providers_ui = [
        {"name": p.name, "label": p.label, "configured": p.configured(cfg)}
        for p in cloud.all_providers() if p.name not in ("manual",)
    ]
    return render(request, "wall.html", db, active="wall", rows=rows, online=online,
                  accounts=db.query(Account).order_by(Account.id.desc()).all(),
                  proxies=db.query(Proxy).order_by(Proxy.id.desc()).all(),
                  cloud_providers_ui=cloud_providers_ui,
                  adb_ok=device.adb_available())


# ---------------------- ГРУПИ АКАУНТІВ (пакетні дії) ----------------------
@app.get("/groups")
def groups_page(request: Request, db: Session = Depends(get_db)):
    groups = db.query(Group).order_by(Group.id.desc()).all()
    members = {}
    for g in groups:
        members[g.id] = db.query(Account).filter(Account.group_id == g.id).all()
    return render(request, "groups.html", db, active="groups",
                  groups=groups, members=members,
                  accounts=db.query(Account).order_by(Account.id.desc()).all(),
                  scenarios=db.query(Scenario).order_by(Scenario.id.desc()).all(),
                  scenario_templates=scenario_templates.list_templates(),
                  creatives=db.query(Creative).filter(Creative.status == "ready").order_by(Creative.id.desc()).all())


@app.post("/groups/{gid}/template")
def group_template(gid: int, request: Request, db: Session = Depends(get_db),
                   template_key: str = Form(...), run_now: str = Form("0")):
    """Застосувати готовий шаблон до всієї групи: створити сценарій із шаблону
    й поставити задачу кожному акаунту групи (за потреби — виконати одразу)."""
    g = db.get(Group, gid)
    tpl = scenario_templates.get(template_key)
    ref = request.headers.get("referer", "/groups")
    if not g or not tpl:
        return RedirectResponse(ref, status_code=303)
    steps_json = json.dumps(tpl["steps"], ensure_ascii=False)
    sc = Scenario(name=f'{tpl["name"]} — {g.name}', type=tpl["type"], steps=steps_json)
    db.add(sc)
    db.flush()
    accts = db.query(Account).filter(Account.group_id == gid).all()
    created = []
    for a in accts:
        t = Task(account_id=a.id, scenario_id=sc.id, type=tpl["type"],
                 payload=steps_json, status="queued")
        db.add(t)
        db.flush()
        created.append(t)
    db.add(Event(entity_type="system", level="info",
                 message=f'Шаблон «{tpl["name"]}» застосовано до групи «{g.name}»: '
                         f"{len(created)} задач"))
    if run_now == "1":
        for t in created:
            runner.execute_task(db, t)
    db.commit()
    return RedirectResponse(ref, status_code=303)


@app.post("/groups/add")
def groups_add(db: Session = Depends(get_db), name: str = Form(...), note: str = Form("")):
    db.add(Group(name=name, note=note or None))
    db.commit()
    return RedirectResponse("/groups", status_code=303)


@app.post("/groups/{gid}/delete")
def groups_delete(gid: int, db: Session = Depends(get_db)):
    g = db.get(Group, gid)
    if g:
        for a in db.query(Account).filter(Account.group_id == gid).all():
            a.group_id = None
        db.delete(g)
        db.commit()
    return RedirectResponse("/groups", status_code=303)


@app.post("/groups/{gid}/members")
def groups_members(gid: int, db: Session = Depends(get_db),
                   account_ids: List[str] = Form([])):
    g = db.get(Group, gid)
    if not g:
        return RedirectResponse("/groups", status_code=303)
    chosen = {_int(x) for x in account_ids if _int(x)}
    for a in db.query(Account).all():
        if a.id in chosen:
            a.group_id = gid
        elif a.group_id == gid:
            a.group_id = None
    db.commit()
    return RedirectResponse("/groups", status_code=303)


@app.post("/groups/{gid}/run")
def group_run(gid: int, request: Request, db: Session = Depends(get_db),
              action: str = Form("post"), scenario_id: str = Form(None),
              creative_id: str = Form(None), run_now: str = Form("0")):
    g = db.get(Group, gid)
    if not g:
        return RedirectResponse("/groups", status_code=303)
    accts = db.query(Account).filter(Account.group_id == gid).all()
    created = []
    if action == "scenario":
        sc = db.get(Scenario, _int(scenario_id)) if _int(scenario_id) else None
        if sc:
            for a in accts:
                t = Task(account_id=a.id, scenario_id=sc.id, type=sc.type or "post",
                         payload=sc.steps, status="queued")
                db.add(t)
                db.flush()
                created.append(t.id)
    else:
        cid = _int(creative_id)
        for a in accts:
            t = Task(account_id=a.id, type="post",
                     payload=json.dumps({"creative_id": cid}), status="queued")
            db.add(t)
            db.flush()
            created.append(t.id)
    db.add(Event(entity_type="system", level="info",
                 message=f"Пакетний запуск на групі «{g.name}»: {len(created)} задач"))
    db.commit()
    if run_now == "1":
        for tid in created:
            t = db.get(Task, tid)
            if t:
                runner.execute_task(db, t)
    return RedirectResponse(request.headers.get("referer", "/groups"), status_code=303)


# ---------------------- WIKI (база знань для RAG) ----------------------
@app.get("/wiki")
def wiki_page(request: Request, db: Session = Depends(get_db), q: str = ""):
    articles = db.query(WikiArticle).order_by(WikiArticle.updated_at.desc()).all()
    if q:
        hits = rag.retrieve(articles, q, k=20)
        articles = [h["article"] for h in hits]
    return render(request, "wiki.html", db, active="wiki", articles=articles, q=q,
                  total=db.query(func.count(WikiArticle.id)).scalar() or 0)


@app.post("/wiki/add")
def wiki_add(db: Session = Depends(get_db), title: str = Form(...),
             tags: str = Form(""), content: str = Form("")):
    db.add(WikiArticle(title=title, tags=tags or None, content=content or None))
    db.commit()
    return RedirectResponse("/wiki", status_code=303)


@app.post("/wiki/{aid}/edit")
def wiki_edit(aid: int, db: Session = Depends(get_db), title: str = Form(...),
              tags: str = Form(""), content: str = Form("")):
    a = db.get(WikiArticle, aid)
    if a:
        a.title, a.tags, a.content = title, tags or None, content or None
        db.commit()
    return RedirectResponse("/wiki", status_code=303)


@app.post("/wiki/{aid}/delete")
def wiki_delete(aid: int, db: Session = Depends(get_db)):
    a = db.get(WikiArticle, aid)
    if a:
        db.delete(a)
        db.commit()
    return RedirectResponse("/wiki", status_code=303)


# ---------------------- АСИСТЕНТ (LLM + RAG + Skills) ----------------------
def _app_snapshot(db):
    s = _ai_summary(db)
    t = s["totals"]
    lines = [
        f"Акаунти за статусом: {s['accounts_by_status']}",
        f"Акаунти за платформою: {s['accounts_by_platform']}",
        f"Разом: перегляди {t['views']}, кліки {t['clicks']}, дохід ${t['revenue']}",
    ]
    if s["top_posts"]:
        top = s["top_posts"][0]
        lines.append(f"Топ-пост: {top['account']} ({top['platform']}) — {top['views']} переглядів")
    return "\n".join(lines)


def _assistant_ctx(db, **extra):
    return render_assistant(db, **extra)


def _llm_live(db):
    """(Провайдер готовий відповідати наживо?, людська назва режиму)."""
    provider, cred, model = _llm(db)
    if provider == "ollama":
        st = ai.ollama_status(cred)
        return st.get("ok", False), f"Локальна Ollama · {model}" + ("" if st.get("ok") else " (не запущена)")
    return bool(cred), "Anthropic API" + ("" if cred else " (без ключа)")


def _kb_answer(question, hits):
    """Відповідь без LLM — із бази знань (працює без ключів і без Ollama)."""
    if not hits:
        return ("Поки не маю відповіді в базі знань. Додай статтю в розділі «Wiki» "
                "або увімкни нейромережу (локальна Ollama — безкоштовно) у Налаштуваннях "
                "для вільного діалогу.")
    parts = ["Ось що знайшов у базі знань:"]
    for h in hits[:2]:
        a = h["article"]
        parts.append(f"\n● {a.title}\n{(a.content or '').strip()[:600]}")
    parts.append("\n\n(Це відповідь із бази знань. Для живого діалогу увімкни локальну "
                 "Ollama у Налаштуваннях — безкоштовно, без API-ключа.)")
    return "\n".join(parts)


def render_assistant(db, request, used=None, error=None):
    live, provider_label = _llm_live(db)
    history = db.query(ChatMessage).order_by(ChatMessage.ts).all()
    return render(request, "assistant.html", db, active="assistant",
                  live=live, provider_label=provider_label, skills=skills.SKILLS,
                  history=history,
                  accounts=db.query(Account).order_by(Account.id.desc()).all(),
                  wiki_count=db.query(func.count(WikiArticle.id)).scalar() or 0,
                  used=used, error=error)


@app.get("/assistant")
def assistant_page(request: Request, db: Session = Depends(get_db)):
    return render_assistant(db, request)


@app.post("/assistant/chat")
def assistant_chat(request: Request, db: Session = Depends(get_db), message: str = Form(...)):
    msg = (message or "").strip()
    if not msg:
        return RedirectResponse("/assistant", status_code=303)
    db.add(ChatMessage(role="user", content=msg))
    db.commit()
    articles = db.query(WikiArticle).all()
    hits = rag.retrieve(articles, msg, k=4)
    live, _ = _llm_live(db)
    if live:
        provider, cred, model = _llm(db)
        ctx, _src = rag.build_context(hits, _app_snapshot(db))
        recent = db.query(ChatMessage).order_by(ChatMessage.ts.desc()).limit(8).all()[::-1]
        convo = "\n".join(f"{m.role}: {m.content}" for m in recent[:-1])
        user = f"Контекст:\n{ctx}\n\nПопередній діалог:\n{convo}\n\nПитання: {msg}"
        res = ai.complete(provider, cred, model, skills.SYSTEM_BASE, user)
        answer = res.get("text") if res.get("ok") else (
            f"[не вдалося звернутись до нейромережі: {res.get('error')}]\n\n" + _kb_answer(msg, hits))
    else:
        answer = _kb_answer(msg, hits)
    db.add(ChatMessage(role="assistant", content=answer))
    db.commit()
    return RedirectResponse("/assistant#end", status_code=303)


@app.post("/assistant/clear")
def assistant_clear(db: Session = Depends(get_db)):
    db.query(ChatMessage).delete()
    db.commit()
    return RedirectResponse("/assistant", status_code=303)


@app.post("/assistant/skill")
def assistant_skill(request: Request, db: Session = Depends(get_db),
                    skill: str = Form(...), account_id: str = Form(None),
                    niche: str = Form("")):
    sk = skills.get(skill)
    if not sk:
        return RedirectResponse("/assistant", status_code=303)
    acc = db.get(Account, _int(account_id)) if _int(account_id) else None
    posts_count = db.query(func.count(Post.id)).filter(Post.account_id == acc.id).scalar() if acc else 0
    ctx_data = {"acc": acc, "niche": niche or (acc.niche if acc else ""),
                "legit": legit.score(acc, posts_count) if acc else {}}
    system, task = sk["build"](ctx_data)
    articles = db.query(WikiArticle).all()
    hits = rag.retrieve(articles, sk["rag"] + " " + (ctx_data["niche"] or ""), k=4)
    label = f"⚙ {sk['title']}" + (f" · {acc.username}" if acc else "")
    db.add(ChatMessage(role="user", content=label))
    db.commit()
    live, _ = _llm_live(db)
    if live:
        provider, cred, model = _llm(db)
        ctx, _src = rag.build_context(hits, _app_snapshot(db))
        res = ai.complete(provider, cred, model, system, f"Контекст:\n{ctx}\n\nЗадача: {task}")
        answer = res.get("text") if res.get("ok") else (
            f"[не вдалося звернутись до нейромережі: {res.get('error')}]\n\n" + _kb_answer(task, hits))
    else:
        answer = _kb_answer(task, hits)
    db.add(ChatMessage(role="assistant", content=answer))
    db.add(Event(entity_type="system", level="info",
                 message=f"Скіл «{sk['title']}»" + (f" · {acc.username}" if acc else "")))
    db.commit()
    return RedirectResponse("/assistant#end", status_code=303)
