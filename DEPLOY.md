# Деплой на сервер (для клієнтів)

Застосунок готовий до продакшну: PostgreSQL, Docker, мультитенант (вхід + ізоляція
даних + per-user ключі). Нижче — найпростіший шлях на звичайному VPS.

## Що потрібно від тебе
- **VPS** (напр. Hetzner, DigitalOcean, Contabo) з Ubuntu — це оренда (оплата твоя).
- **Домен** (опційно, але бажано) для HTTPS.

## Крок 1 — поставити Docker на сервер
```bash
curl -fsSL https://get.docker.com | sh
```

## Крок 2 — залити код і підняти застосунок + базу
```bash
git clone https://github.com/dmytroshov21-glitch/tik-tik-trafiic.git
cd tik-tik-trafiic
DB_PASSWORD='ВстановиСильнийПароль' docker compose up -d --build
```
Застосунок підніметься на порту **8000**, з PostgreSQL у контейнері (дані — у Docker-томах,
зберігаються між перезапусками). Перевірка: `curl http://СЕРВЕР:8000/health`.

Перший, хто відкриє сайт, створює **головного адміністратора** (екран реєстрації).
Далі додаєш клієнтів — кожен бачить лише свої дані й ключі.

## Крок 3 — домен + HTTPS (рекомендовано)
Найпростіше — Caddy (сам отримує сертифікат Let's Encrypt). На сервері:
```bash
# /etc/caddy/Caddyfile
your-domain.com {
    reverse_proxy localhost:8000
}
```
```bash
sudo apt install -y caddy && sudo systemctl restart caddy
```
Після цього сайт доступний за `https://your-domain.com` з валідним сертифікатом.
Цей же домен став у Налаштуваннях як «Публічний базовий URL» (для OAuth і постбеків).

## Масштабування
- Трафік росте — підніми кілька веб-воркерів: `uvicorn ... --workers N`, але
  планувальник лиши **в одному** (інші — зі змінною `AO_SCHEDULER=0`), щоб задачі
  не дублювались. У compose за замовчуванням один процес — цього вистачає надовго.
- База вже PostgreSQL — витримує багатьох користувачів і одночасні записи.

## Оновлення версії
```bash
git pull && DB_PASSWORD='...' docker compose up -d --build
```
Схема БД оновлюється сама (нові колонки/таблиці) — дані не втрачаються.

## Бекапи
- БД: `docker compose exec db pg_dump -U arbitrage arbitrage > backup.sql`
- Або кнопка «Бекап БД» у Налаштуваннях (для SQLite-режиму).

## Локальний запуск проти Postgres (перевірити перед деплоєм)
```bash
docker compose up -d db
DATABASE_URL='postgresql+psycopg2://arbitrage:change_me@localhost:5432/arbitrage' .venv/bin/uvicorn app.main:app
```
