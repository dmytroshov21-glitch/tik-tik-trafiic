"""Instagram Graph API — публікація Reels (контейнер → публікація).

Потрібно налаштувати (із застереженнями):
  1. Акаунт Instagram має бути Business/Creator і прив'язаний до Facebook-сторінки.
  2. https://developers.facebook.com → створити додаток (тип Business).
  3. Додати Instagram Graph API; отримати довгоживучий access_token і IG User ID.
  4. У Налаштування застосунку: Instagram User ID + Access token.

⚠️ Відео для Reels публікується ТІЛЬКИ за публічним URL (video_url), тож застосунок
має бути доступний ззовні (домен або cloudflared). Тут немає per-account OAuth —
використовується один довгоживучий токен бізнес-акаунта.

Реалізовано на stdlib (urllib).
"""
import json
import time
import urllib.parse
import urllib.request

GRAPH = "https://graph.facebook.com/v21.0"

# Instagram не веде per-account OAuth у цій спрощеній схемі.
HAS_OAUTH = False


def configured(cfg):
    return bool(cfg.get("instagram_user_id") and cfg.get("instagram_access_token"))


def _post(url, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def _get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode())


def publish_reel(cfg, video_url, caption=""):
    """Створити контейнер Reels і опублікувати. Повертає {id, url, raw}."""
    ig_id = cfg.get("instagram_user_id")
    token = cfg.get("instagram_access_token")
    # 1) контейнер
    cont = _post(f"{GRAPH}/{ig_id}/media", {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption or "",
        "access_token": token,
    })
    creation_id = cont.get("id")
    if not creation_id:
        return {"id": None, "url": None, "raw": cont}
    # 2) чекаємо, доки контейнер готовий
    for _ in range(20):
        st = _get(f"{GRAPH}/{creation_id}?fields=status_code&access_token="
                  + urllib.parse.quote(token))
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            return {"id": None, "url": None, "raw": st}
        time.sleep(3)
    # 3) публікація
    pub = _post(f"{GRAPH}/{ig_id}/media_publish", {
        "creation_id": creation_id,
        "access_token": token,
    })
    mid = pub.get("id")
    return {"id": mid, "url": None, "raw": pub}
