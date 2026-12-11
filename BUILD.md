# Збірка програми (десктоп-застосунок)

Застосунок може працювати двома способами:

## 1. Як програма у вікні (найпростіше)

Відкриває нативне вікно, нічого в браузері відкривати не треба. Фоновий
планувальник працює автоматично (постинг за розкладом), поки вікно відкрите.

```bash
.venv/bin/python desktop.py
```

(одноразово: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`)

## 2. Один файл «подвійний клік → запустилось» (PyInstaller)

Збирає все в один застосунок без потреби ставити Python у користувача.

```bash
.venv/bin/pip install pyinstaller
.venv/bin/pyinstaller --noconfirm --windowed --name "ArbitrageOrganika" \
  --add-data "app/templates:app/templates" \
  --add-data "app/static:app/static" \
  desktop.py
```

Результат:
- macOS: `dist/ArbitrageOrganika.app` — звичайний застосунок, подвійний клік.
- Windows (той самий підхід на Windows): `dist/ArbitrageOrganika/ArbitrageOrganika.exe`.

Примітки:
- База `arbitrage.db` і тека `uploads/` створюються поруч із застосунком при
  першому запуску; дані зберігаються між запусками.
- Для автозапуску разом із системою — додай застосунок у «Об'єкти входу»
  (macOS: System Settings → General → Login Items; Windows: папка Startup).
- ffmpeg (нарізка/унікалізація) і adb (емулятори) — зовнішні інструменти; якщо
  потрібні ці функції, вони мають бути доступні на машині (див. Налаштування).

## 3. Веб-режим (для сервера/хмари)

Якщо виносити на сервер (24/7, кілька машин) — класичний запуск:

```bash
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

На сервері варто перемкнути базу на PostgreSQL через змінну оточення
`DATABASE_URL=postgresql://user:pass@host/db` (код міняти не треба).
