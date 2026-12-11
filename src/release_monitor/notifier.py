from __future__ import annotations

import httpx

from release_monitor.storage import StoredRelease

TELEGRAM_API_BASE = "https://api.telegram.org"


class NotificationError(Exception):
    """Raised when sending a release notification fails."""


def format_release_card(release: StoredRelease) -> str:
    """Format a concise release notification card."""
    published = release.published_at or "unknown"
    return (
        f"New release: {release.repo}\n"
        f"Tag: {release.tag_name}\n"
        f"Published: {published}\n"
        f"URL: {release.html_url}"
    )


def send_telegram_message(
    release: StoredRelease,
    *,
    bot_token: str,
    chat_id: str,
    timeout: float = 15.0,
    dry_run: bool = False,
    client: httpx.Client | None = None,
) -> None:
    """Send a release card to Telegram or print it in dry-run mode."""
    message = format_release_card(release)
    if dry_run:
        print(f"[DRY-RUN]\n{message}\n")
        return

    if not bot_token or not chat_id:
        raise NotificationError(
            "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required when not using --dry-run"
        )

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": False,
    }

    owns_client = client is None
    http_client = client or httpx.Client(timeout=timeout)
    try:
        response = http_client.post(url, json=payload)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "unknown")
            raise NotificationError(
                f"Telegram API rate limit exceeded (HTTP 429); Retry-After={retry_after}"
            )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not data.get("ok"):
            description = data.get("description", "unknown error") if isinstance(data, dict) else "invalid response"
            raise NotificationError(f"Telegram API rejected message: {description}")
    except NotificationError:
        raise
    except httpx.TimeoutException as exc:
        raise NotificationError(f"Timeout sending Telegram message: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        raise NotificationError(
            f"Telegram API HTTP error: {exc.response.status_code}"
        ) from exc
    except httpx.RequestError as exc:
        raise NotificationError(f"Network error sending Telegram message: {exc}") from exc
    except ValueError as exc:
        raise NotificationError(f"Invalid JSON response from Telegram API: {exc}") from exc
    finally:
        if owns_client:
            http_client.close()
