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
# Мета: зробити кожну копію технічно несхожою на оригінал (інший хеш, метадані,
# пікселі, звук), лишаючи її «дивибельною». Це знижує шанс, що платформа
# позначить відео/фото як дублікат і приглушить у рекомендаціях.
#
# ВАЖЛИВО: унікалізація НЕ гарантує потрапляння в рекомендації — туди пускає
# передусім утримання/залученість. Вона лише прибирає технічний стоп-фактор
# (дубль) і дає кожному акаунту трохи різний файл.

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


def media_kind(path):
    ext = os.path.splitext(path or "")[1].lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    return "unknown"


def _rand_title():
    words = ["clip", "video", "moment", "post", "reels", "short", "vibe", "fun", "live"]
    return f"{random.choice(words)}_{random.randint(1000, 9999)}"


def _run(cmd, timeout=240):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode == 0
    except Exception:
        return False


# Профілі обробки:
#   "enhance" (за замовчуванням) — ПОКРАЩИТИ якість (апскейл lanczos, прибрати
#       шум, підняти різкість і колір) + зробити унікальним (нові пікселі/роздільна,
#       кроп, метадані). Саме це любить TikTok: чіткий HD, не дубль.
#   "stealth" — акцент на технічній несхожості (більше геометрії + слабкий шум),
#       якість майже не чіпаємо. Для випадків агресивного дедупу платформою.
PROFILES = ("enhance", "stealth")


def uniquify_video(src_path, out_path, profile="enhance", mirror=None):
    """Покращити + унікалізувати відео. Повертає {ok, out, applied:[...]}."""
    if not FFMPEG or not os.path.exists(src_path):
        return {"ok": False, "applied": []}
    applied = []
    bright = round(random.uniform(-0.03, 0.03), 3)
    contrast = round(random.uniform(1.02, 1.08), 3)   # легкий «поп»
    sat = round(random.uniform(1.03, 1.12), 3)        # соковитіший колір
    hue = round(random.uniform(-3, 3), 1)
    vf = []

    if profile == "enhance":
        # Апскейл до ~1.5× (кап 2160) чітким lanczos — головний приріст якості.
        vf.append("scale='min(iw*1.5,2160)':-2:flags=lanczos")
        vf.append("hqdn3d=1.5:1.5:6:6")                # прибрати цифровий шум
        vf.append("unsharp=5:5:0.8:5:5:0.0")           # підняти різкість
        vf.append(f"eq=brightness={bright}:contrast={contrast}:saturation={sat}")
        vf.append(f"hue=h={hue}")
        vf.append("crop=iw*0.98:ih*0.98")              # мікрокроп (геометрія/унік.)
        vf.append("format=yuv420p")
        crf, preset, abr = random.randint(17, 20), "medium", random.choice([160, 192])
        applied += ["апскейл ×1.5 (lanczos)", "шумозаглушення", "різкість",
                    "кольорокорекція", "мікрокроп", f"HD-енкод crf{crf}"]
    else:  # stealth
        zoom = round(random.uniform(1.02, 1.05), 3)
        noise = random.randint(4, 10)
        vf += [f"scale=iw*{zoom}:ih*{zoom}", f"crop=iw/{zoom}:ih/{zoom}",
               f"eq=brightness={bright}:contrast={contrast}:saturation={sat}",
               f"hue=h={hue}", f"noise=alls={noise}:allf=t"]
        crf, preset, abr = random.randint(21, 24), "veryfast", random.choice([128, 144])
        applied += ["зум/кроп", "колір", "відтінок", "шум", f"енкод crf{crf}"]

    if mirror is None:
        mirror = random.random() < 0.2
    if mirror:
        vf.append("hflip")
        applied.append("дзеркало")

    speed = round(random.choice([0.98, 1.0, 1.02, 1.03]), 3)
    ss = round(random.uniform(0.0, 0.3), 2)
    applied += [f"темп {speed}x", "нові метадані"]
    if ss > 0:
        applied.append(f"обрізка -{ss}с")

    base = [FFMPEG, "-y"]
    if ss > 0:
        base += ["-ss", str(ss)]
    base += ["-i", src_path, "-vf", ",".join(vf),
             "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
             "-map_metadata", "-1", "-metadata", f"title={_rand_title()}",
             "-movflags", "+faststart"]
    af = [] if speed == 1.0 else ["-af", f"atempo={speed}"]
    with_audio = base + af + ["-c:a", "aac", "-b:a", f"{abr}k", out_path]
    if _run(with_audio):
        return {"ok": True, "out": out_path, "applied": applied}
    no_audio = base + ["-an", out_path]
    if _run(no_audio):
        return {"ok": True, "out": out_path, "applied": applied + ["без аудіо"]}
    return {"ok": False, "applied": []}


def uniquify_image(src_path, out_path, profile="enhance"):
    """Покращити + унікалізувати фото. Повертає {ok, out, applied:[...]}."""
    if not FFMPEG or not os.path.exists(src_path):
        return {"ok": False, "applied": []}
    applied = []
    bright = round(random.uniform(-0.03, 0.03), 3)
    contrast = round(random.uniform(1.02, 1.08), 3)
    sat = round(random.uniform(1.03, 1.12), 3)
    hue = round(random.uniform(-4, 4), 1)
    vf = []
    if profile == "enhance":
        vf.append("scale='min(iw*1.5,2160)':-2:flags=lanczos")
        vf.append("unsharp=5:5:1.0:5:5:0.0")
        vf.append(f"eq=brightness={bright}:contrast={contrast}:saturation={sat}")
        vf.append(f"hue=h={hue}")
        vf.append("crop=iw*0.98:ih*0.98")
        applied += ["апскейл ×1.5 (lanczos)", "різкість", "кольорокорекція",
                    "мікрокроп", "без метаданих"]
        q = random.randint(2, 4)  # висока якість
    else:
        crop = round(random.uniform(0.94, 0.98), 3)
        noise = random.randint(3, 8)
        vf += [f"crop=iw*{crop}:ih*{crop}",
               f"eq=brightness={bright}:contrast={contrast}:saturation={sat}",
               f"hue=h={hue}", f"noise=alls={noise}:allf=t"]
        applied += ["кроп", "колір", "відтінок", "шум", "без метаданих"]
        q = random.randint(3, 6)
    if random.random() < 0.2:
        vf.append("hflip")
        applied.append("дзеркало")
    out_ext = os.path.splitext(out_path)[1].lower()
    cmd = [FFMPEG, "-y", "-i", src_path, "-vf", ",".join(vf), "-map_metadata", "-1"]
    if out_ext in (".jpg", ".jpeg", ".webp"):
        cmd += ["-q:v", str(q)]
    cmd += [out_path]
    if _run(cmd, timeout=120):
        return {"ok": True, "out": out_path, "applied": applied}
    return {"ok": False, "applied": []}


def uniquify_media(src_path, out_path, profile="enhance"):
    """Диспетчер: фото/відео-обробка за типом файлу."""
    if media_kind(src_path) == "image":
        return uniquify_image(src_path, out_path, profile=profile)
    return uniquify_video(src_path, out_path, profile=profile)


def uniquify(src_path, out_path, profile="enhance"):
    """Сумісність зі старим кодом: повертає шлях або None."""
    res = uniquify_media(src_path, out_path, profile=profile)
    return res.get("out") if res.get("ok") else None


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
