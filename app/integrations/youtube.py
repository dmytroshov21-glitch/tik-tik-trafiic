"""YouTube Data API v3 — повністю робоча інтеграція (OAuth + завантаження відео).

Потрібно один раз налаштувати (безкоштовно):
  1. https://console.cloud.google.com → новий проєкт.
  2. APIs & Services → Enable APIs → «YouTube Data API v3» → Enable.
  3. OAuth consent screen → External → додай себе в Test users.
  4. Credentials → Create → OAuth client ID → Web application.
     Authorized redirect URI = <публічний_базовий_URL>/oauth/youtube/callback
  5. Встав Client ID + Client secret у Налаштування застосунку.

Далі на сторінці акаунта тиснеш «Під'єднати YouTube» → згода Google → токен
зберігається, і постинг працює через API (ліміт ~6 завантажень/день на тест-проєкт,
знімається після верифікації застосунку).

Реалізовано лише на stdlib (urllib) — без зовнішніх залежностей.
"""
import json
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

SCOPE = "https://www.googleapis.com/auth/youtube.upload"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=multipart&part=snippet,status")


def configured(cfg):
    return bool(cfg.get("youtube_client_id") and cfg.get("youtube_client_secret"))


def auth_url(cfg, redirect_uri, state):
    q = urllib.parse.urlencode({
        "client_id": cfg.get("youtube_client_id", ""),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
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
        "code": code,
        "client_id": cfg.get("youtube_client_id", ""),
        "client_secret": cfg.get("youtube_client_secret", ""),
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    })


def refresh(cfg, refresh_token):
    return _post_form(TOKEN_URL, {
        "client_id": cfg.get("youtube_client_id", ""),
        "client_secret": cfg.get("youtube_client_secret", ""),
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })


def upload_video(access_token, file_path, title, description="", tags=None, privacy="public"):
    """Завантажити відео через multipart-upload. Повертає {id, url, raw}."""
    if not os.path.exists(file_path):
        raise FileNotFoundError(file_path)
    meta = {
        "snippet": {
            "title": (title or "Video")[:95],
            "description": description or "",
            "tags": [t.lstrip("#") for t in (tags or []) if t][:15],
        },
        "status": {
            "privacyStatus": privacy if privacy in ("public", "unlisted", "private") else "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    ctype = mimetypes.guess_type(file_path)[0] or "video/mp4"
    with open(file_path, "rb") as f:
        video_bytes = f.read()

    boundary = "arbbnd" + uuid.uuid4().hex
    nl = b"\r\n"
    head = (
        b"--" + boundary.encode() + nl
        + b"Content-Type: application/json; charset=UTF-8" + nl + nl
        + json.dumps(meta, ensure_ascii=False).encode() + nl
        + b"--" + boundary.encode() + nl
        + ("Content-Type: " + ctype).encode() + nl + nl
    )
    tail = nl + b"--" + boundary.encode() + b"--" + nl
    body = head + video_bytes + tail

    req = urllib.request.Request(UPLOAD_URL, data=body, headers={
        "Authorization": "Bearer " + access_token,
        "Content-Type": "multipart/related; boundary=" + boundary,
        "Content-Length": str(len(body)),
    })
    with urllib.request.urlopen(req, timeout=600) as r:
        res = json.loads(r.read().decode())
    vid = res.get("id")
    return {"id": vid, "url": f"https://youtu.be/{vid}" if vid else None, "raw": res}
