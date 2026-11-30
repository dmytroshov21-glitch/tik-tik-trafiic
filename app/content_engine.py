"""Контент-движок (Етап 1).

- Нарізка довгого відео/стріму на короткі кліпи (ffmpeg).
- Унікалізація кліпу (ре-енкод: зум/кроп, швидкість, яскравість, зняття метаданих).
- Генерація підписів і хештегів: через AI (ключ користувача) або за шаблонами.

Нарізка/унікалізація потребують ffmpeg. Якщо його немає — функції повертають
порожній результат зі статусом, UI показує інструкцію. Підписи працюють завжди.
"""
import json
import os
import random
import shutil
import subprocess
import urllib.error
import urllib.request

_PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))


def _find_ffmpeg():
    env = os.environ.get("FFMPEG_PATH")
    if env and os.path.exists(env):
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    for p in (
        os.path.join(_PROJECT_ROOT, "bin", "ffmpeg"),
        os.path.expanduser("~/ffmpeg"),
        "/usr/local/bin/ffmpeg",
        "/opt/homebrew/bin/ffmpeg",
    ):
        if os.path.exists(p):
            return p
    return None


FFMPEG = _find_ffmpeg()
FFPROBE = shutil.which("ffprobe")


def ffmpeg_available():
    return FFMPEG is not None


# ---------------------- Нарізка ----------------------
def clip(src_path, out_dir, length=30, count=5):
    """Порізати src на сегменти по length секунд; повернути до count шляхів."""
    if not FFMPEG or not os.path.exists(src_path):
        return []
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(src_path))[0]
    pattern = os.path.join(out_dir, f"{base}_clip_%03d.mp4")
    cmd = [FFMPEG, "-y", "-i", src_path, "-c", "copy", "-map", "0",
           "-segment_time", str(int(length)), "-f", "segment",
           "-reset_timestamps", "1", pattern]
    try:
        subprocess.run(cmd, capture_output=True, timeout=180)
    except Exception:
        return []
    outs = sorted(p for p in (os.path.join(out_dir, f) for f in os.listdir(out_dir))
                  if os.path.basename(p).startswith(f"{base}_clip_"))
    return outs[:count]


# ---------------------- Унікалізація ----------------------
def uniquify(src_path, out_path):
    """Зробити унікальний варіант кліпу (легкі зміни + зняти метадані)."""
    if not FFMPEG or not os.path.exists(src_path):
        return None
    speed = random.choice([1.03, 1.05, 0.97])
    bright = random.choice([0.02, -0.02, 0.03])
    zoom = random.choice([1.02, 1.03])
    vf = f"scale=iw*{zoom}:ih*{zoom},crop=iw/{zoom}:ih/{zoom},eq=brightness={bright}"
    cmd = [FFMPEG, "-y", "-i", src_path, "-vf", vf, "-af", f"atempo={speed}",
           "-map_metadata", "-1", "-preset", "veryfast", out_path]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=180)
        if r.returncode == 0 and os.path.exists(out_path):
            return out_path
    except Exception:
        pass
    return None


# ---------------------- Підписи (шаблони) ----------------------
HOOKS = [
    "Дивись до кінця 😅", "Ти не повіриш, що сталося далі", "Це змінить твій день",
    "Збережи, поки не видалили", "Він точно не очікував цього", "POV: коли все пішло не так",
    "Спробуй не засміятися 😂", "Ось як це працює насправді", "Чому про це ніхто не говорить?",
    "Зроби це, поки працює", "Я не міг повірити своїм очам", "Дочекайся кінця...",
]
NICHE_TAGS = {
    "геймінг": ["#геймінг", "#twitch", "#нарізка", "#gaming", "#моменти"],
    "крипта": ["#крипта", "#crypto", "#інвестиції", "#заробіток", "#біткоїн"],
    "розваги": ["#розваги", "#смішне", "#меми", "#funny", "#вайб"],
}
BASE_TAGS = ["#fyp", "#рек", "#тренди", "#viral", "#україна"]


def caption_local(niche, title=""):
    hook = random.choice(HOOKS)
    tags = NICHE_TAGS.get((niche or "").lower().strip(), []) + BASE_TAGS
    random.shuffle(tags)
    return hook, " ".join(tags[:6])


# ---------------------- Підписи через AI ----------------------
def caption_ai(api_key, niche, title, platform, model):
    if not api_key:
        return None
    prompt = (f"Придумай короткий віральний підпис (1 рядок, українською, з 1 емодзі) і 6 хештегів "
              f"для короткого відео. Ніша: {niche or 'загальна'}. Назва: {title}. Платформа: {platform}. "
              f"Відповідь дай СТРОГО у форматі JSON: {{\"caption\":\"...\",\"hashtags\":\"#.. #..\"}}")
    body = {"model": model, "max_tokens": 300,
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        s = text[text.find("{"): text.rfind("}") + 1]
        obj = json.loads(s)
        return obj.get("caption"), obj.get("hashtags")
    except Exception:
        return None
