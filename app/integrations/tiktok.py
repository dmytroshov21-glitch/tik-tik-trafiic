"""TikTok Content Posting API v2 — OAuth + пряма публікація (Direct Post).

Потрібно налаштувати (із застереженням — вимагає схвалення додатка):
  1. https://developers.tiktok.com → Manage apps → створити додаток.
  2. Products → Login Kit + Content Posting API.
  3. Scopes: user.info.basic, video.publish.
  4. Redirect URI = <публічний_базовий_URL>/oauth/tiktok/callback
  5. Client key + Client secret → у Налаштування застосунку.

⚠️ Поки додаток не схвалено, працює лише в sandbox з власними тест-акаунтами.
Direct Post бере відео за ПУБЛІЧНИМ URL (PULL_FROM_URL), тож застосунок має бути
доступний ззовні (домен або cloudflared), а домен — у списку verified URL додатка.

Реалізовано на stdlib (urllib).
"""
import json
import urllib.parse
import urllib.request

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
PUBLISH_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
SCOPE = "user.info.basic,video.publish"


def configured(cfg):
    return bool(cfg.get("tiktok_client_key") and cfg.get("tiktok_client_secret"))


def auth_url(cfg, redirect_uri, state):
    q = urllib.parse.urlencode({
        "client_key": cfg.get("tiktok_client_key", ""),
        "scope": SCOPE,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
    })
    return f"{AUTH_URL}?{q}"


def _post_form(url, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def exchange_code(cfg, code, redirect_uri):
    return _post_form(TOKEN_URL, {
        "client_key": cfg.get("tiktok_client_key", ""),
        "client_secret": cfg.get("tiktok_client_secret", ""),
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    })


def refresh(cfg, refresh_token):
    return _post_form(TOKEN_URL, {
        "client_key": cfg.get("tiktok_client_key", ""),
        "client_secret": cfg.get("tiktok_client_secret", ""),
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    })


def publish_from_url(access_token, video_url, title=""):
    """Direct Post через PULL_FROM_URL (відео має бути за публічним URL)."""
    payload = {
        "post_info": {
            "title": (title or "")[:150],
            "privacy_level": "SELF_ONLY",  # безпечний дефолт; зміни на PUBLIC_TO_EVERYONE
            "disable_comment": False,
        },
        "source_info": {
            "source": "PULL_FROM_URL",
            "video_url": video_url,
        },
    }
    req = urllib.request.Request(
        PUBLISH_INIT_URL, data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json; charset=UTF-8",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        res = json.loads(r.read().decode())
    pub = (res.get("data") or {}).get("publish_id")
    return {"id": pub, "url": None, "raw": res}


def upload_video(access_token, file_path, title="", description="", tags=None, privacy="SELF_ONLY"):
    # Пряме завантаження файлу (FILE_UPLOAD) — чанкове, вимагає схваленого додатка.
    # Для простоти застосовуємо PULL_FROM_URL у рушії, якщо є публічний URL.
    raise NotImplementedError(
        "TikTok: використай publish_from_url з публічним URL відео "
        "(потрібен схвалений додаток і verified домен)."
    )
