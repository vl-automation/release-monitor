from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Application configuration loaded from environment variables."""

    telegram_bot_token: str
    telegram_chat_id: str
    github_repos: tuple[str, ...]
    db_path: Path
    request_timeout: float = 15.0


def load_settings(env_file: str | Path | None = None) -> Settings:
    """Load settings from `.env` and environment variables."""
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=False)
    else:
        load_dotenv(override=False)

    raw_repos = os.getenv("GITHUB_REPOS", "n8n-io/n8n")
    repos = tuple(repo.strip() for repo in raw_repos.split(",") if repo.strip())
    if not repos:
        repos = ("n8n-io/n8n",)

    db_path = Path(os.getenv("DB_PATH", "data/state.db"))
    timeout_raw = os.getenv("REQUEST_TIMEOUT", "15.0")
    try:
        request_timeout = float(timeout_raw)
    except ValueError:
        request_timeout = 15.0

    return Settings(
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        github_repos=repos,
        db_path=db_path,
        request_timeout=request_timeout,
    )
