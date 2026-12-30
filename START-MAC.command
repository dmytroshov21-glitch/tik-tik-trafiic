#!/bin/bash
# ───────────────────────────────────────────────────────────
#  Арбітраж органіки — запуск на macOS (подвійний клік у Finder)
#  Перший запуск: створює середовище й ставить залежності (1–2 хв).
#  Далі: просто піднімає сервер і відкриває браузер.
# ───────────────────────────────────────────────────────────
cd "$(dirname "$0")" || exit 1

clear
echo "🚀  Арбітраж органіки — запуск..."
echo ""

# 1) Python 3
if ! command -v python3 >/dev/null 2>&1; then
  echo "❌  Немає Python 3."
  echo "    Встанови його один раз:  xcode-select --install"
  echo "    або завантаж з  https://www.python.org/downloads/"
  echo ""
  read -r -p "Натисни Enter, щоб закрити…"
  exit 1
fi

# 2) Середовище + залежності (лише перший раз)
FIRST_RUN=0
if [ ! -d .venv ]; then
  FIRST_RUN=1
  echo "📦  Перше налаштування (1–2 хв): ставлю залежності…"
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
  echo "✅  Готово."
  echo ""
fi

# 3) ffmpeg — потрібен для нарізки/унікалізації відео
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "⚠️   ffmpeg не знайдено — унікалізація відео/фото не працюватиме."
  if command -v brew >/dev/null 2>&1; then
    read -r -p "    Встановити ffmpeg зараз через Homebrew? (y/n) " ans
    [ "$ans" = "y" ] && brew install ffmpeg
  else
    echo "    Щоб увімкнути: встанови Homebrew (https://brew.sh), потім:  brew install ffmpeg"
  fi
  echo ""
fi

# 4) Демо-дані лише при першому запуску (щоб одразу було що подивитись)
if [ "$FIRST_RUN" = "1" ]; then
  .venv/bin/python -m app.seed >/dev/null 2>&1 || true
  .venv/bin/python - <<'PY' >/dev/null 2>&1 || true
from app.database import engine
for t in ["machines","emulators","proxies","offers","accounts","creatives",
          "scenarios","tasks","posts","metrics","events","groups","chat_messages"]:
    try:
        with engine.begin() as c: c.exec_driver_sql(f"UPDATE {t} SET owner_id=1")
    except Exception:
        pass
PY
fi

# 5) Відкрити браузер трохи згодом і підняти сервер
echo "✅  Відкриваю  http://127.0.0.1:8000"
echo "    (щоб зупинити — закрий це вікно або натисни Ctrl+C)"
echo ""
( sleep 2; open "http://127.0.0.1:8000" ) &
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
