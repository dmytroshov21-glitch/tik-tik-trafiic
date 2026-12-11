# Збірка програми (десктоп-застосунок)

Застосунок може працювати трьома способами.

## 1. Як програма у вікні (найпростіше)

Відкриває нативне вікно, нічого в браузері відкривати не треба. Фоновий
планувальник працює автоматично (постинг за розкладом), поки вікно відкрите.

```bash
.venv/bin/python desktop.py
```

(одноразово: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`)

Серверний режим без вікна (веб-доступ або для сервера):

```bash
.venv/bin/python desktop.py --server
```

## 2. Один файл «подвійний клік → запустилось» (PyInstaller)

Збирає все в один застосунок без потреби ставити Python у користувача.
Точна команда (саме нею зібрано й перевірено):

```bash
.venv/bin/pip install pyinstaller
```

```bash
.venv/bin/pyinstaller --noconfirm --windowed --name ArbitrageOrganika --add-data "app/templates:app/templates" --add-data "app/static:app/static" --collect-submodules uvicorn --hidden-import app.main desktop.py
```

Результат:
- macOS: `dist/ArbitrageOrganika.app` — звичайний застосунок, подвійний клік.
- Windows (та сама команда на Windows, роздільник у --add-data `;` замість `:`):
  `dist/ArbitrageOrganika/ArbitrageOrganika.exe`.

### Перший запуск на macOS (Gatekeeper)
Застосунок не підписаний нотаріально, тож перший раз:
- **правий клік по .app → Open → Open**, або
- System Settings → Privacy & Security → «Open Anyway».

### Де лежать дані
У зібраному застосунку БД, завантаження й бекапи зберігаються в
`~/Library/Application Support/ArbitrageOrganika/` (між запусками й оновленнями).
При першому запуску створюєш свого адміністратора (екран реєстрації).

### Автозапуск разом із системою
macOS: System Settings → General → Login Items → додати застосунок.
Windows: покласти ярлик у папку Startup.

## 3. Веб-режим (для сервера/хмари)

Якщо виносити на сервер (24/7, кілька машин, клієнти) — класичний запуск:

```bash
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

На сервері варто перемкнути базу на PostgreSQL через змінну оточення
`DATABASE_URL=postgresql://user:pass@host/db` (код міняти не треба).

## Тести перед релізом

```bash
.venv/bin/pytest -q
```

Зовнішні інструменти (за потреби відповідних функцій): `adb` (емулятори/хмарні
телефони), `ffmpeg` (нарізка/унікалізація), Ollama (локальний AI).
