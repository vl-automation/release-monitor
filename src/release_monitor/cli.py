from __future__ import annotations

import argparse
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from release_monitor.config import Settings, load_settings
from release_monitor.github_client import (
    GitHubClientError,
    fetch_releases,
    load_sample_releases,
)
from release_monitor.notifier import NotificationError, send_telegram_message
from release_monitor.storage import ReleaseStorage

DEFAULT_SAMPLE_PATH = Path("fixtures/n8n_sample.json")


@dataclass(frozen=True)
class MonitorSummary:
    """Result summary for a single monitor run."""

    fetched: int
    inserted: int
    sent: int
    failed: int
    fetch_errors: int


def run_monitor(
    settings: Settings,
    *,
    sample: bool = False,
    sample_path: Path = DEFAULT_SAMPLE_PATH,
    dry_run: bool = False,
    github_client: httpx.Client | None = None,
    telegram_client: httpx.Client | None = None,
) -> MonitorSummary:
    """Execute one cycle of fetching releases and delivering pending notifications."""
    with ExitStack() as stack:
        db_path = settings.db_path
        if sample and dry_run:
            db_path = Path(stack.enter_context(TemporaryDirectory())) / "state.db"
        storage = ReleaseStorage(db_path)

        fetched_count = 0
        inserted_count = 0
        fetch_errors = 0

        if sample:
            repo = settings.github_repos[0]
            try:
                releases = load_sample_releases(sample_path, repo=repo)
                fetched_count += len(releases)
                inserted_count += storage.save_pending(releases)
            except GitHubClientError as exc:
                fetch_errors += 1
                print(f"[ERROR] {exc}", file=sys.stderr)
        else:
            for repo in settings.github_repos:
                try:
                    releases = fetch_releases(
                        repo,
                        timeout=settings.request_timeout,
                        client=github_client,
                    )
                    fetched_count += len(releases)
                    inserted_count += storage.save_pending(releases)
                except GitHubClientError as exc:
                    fetch_errors += 1
                    print(f"[ERROR] {exc}", file=sys.stderr)

        pending = storage.get_pending()
        sent_count = 0
        failed_count = 0

        for release in pending:
            try:
                send_telegram_message(
                    release,
                    bot_token=settings.telegram_bot_token,
                    chat_id=settings.telegram_chat_id,
                    timeout=settings.request_timeout,
                    dry_run=dry_run,
                    client=telegram_client,
                )
                if not dry_run:
                    storage.mark_sent(release.release_id)
                    sent_count += 1
            except NotificationError as exc:
                failed_count += 1
                storage.mark_error(release.release_id, str(exc))
                print(f"[ERROR] Failed to notify {release.repo} {release.tag_name}: {exc}", file=sys.stderr)

        return MonitorSummary(
            fetched=fetched_count,
            inserted=inserted_count,
            sent=sent_count,
            failed=failed_count,
            fetch_errors=fetch_errors,
        )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="release-monitor",
        description="Monitor GitHub repository releases and send Telegram notifications.",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Load releases from fixtures/n8n_sample.json instead of calling GitHub API.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print release cards to stdout without sending to Telegram or marking as sent.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single check-and-notify cycle and exit.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()

    summary = run_monitor(
        settings,
        sample=args.sample,
        dry_run=args.dry_run,
    )
    print(
        f"Done: fetched={summary.fetched}, new={summary.inserted}, "
        f"sent={summary.sent}, failed={summary.failed}, fetch_errors={summary.fetch_errors}"
    )
    return 1 if (summary.failed > 0 or summary.fetch_errors > 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
