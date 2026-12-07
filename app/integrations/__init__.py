"""Інтеграції з платформами через ОФІЦІЙНІ API (варіант «вхід через API»).

«Вхід» тут = OAuth: користувач один раз тисне «Authorize» у вікні платформи,
а ми зберігаємо токен акаунта. Далі застосунок сам публікує відео через офіційні
endpoints. Паролі не вводяться й не зберігаються.

Кожен провайдер має однаковий інтерфейс:
  configured(settings) -> bool            # чи заповнені креденшли додатка
  auth_url(cfg, redirect_uri, state)->str # куди вести на згоду (де є OAuth)
  exchange_code(cfg, code, redirect_uri)  # код → токени
  refresh(cfg, refresh_token)             # оновити access_token
  upload_video(token, file_path, title, description, tags, privacy) -> dict
"""
from . import instagram, tiktok, youtube

PROVIDERS = {
    "youtube": youtube,
    "tiktok": tiktok,
    "instagram": instagram,
}

# Де «вхід» — це OAuth-редірект (кнопка «Під'єднати» → вікно платформи).
OAUTH_PLATFORMS = ("youtube", "tiktok")


def provider(platform):
    return PROVIDERS.get(platform)
