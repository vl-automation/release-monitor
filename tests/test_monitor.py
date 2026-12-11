from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from release_monitor.cli import run_monitor
from release_monitor.config import Settings
from release_monitor.storage import ReleaseStorage


def _make_settings(tmp_path: Path, repos: tuple[str, ...] = ("n8n-io/n8n",)) -> Settings:
    return Settings(
        telegram_bot_token="test-bot-token",
        telegram_chat_id="123456",
        github_repos=repos,
        db_path=tmp_path / "data" / "state.db",
        request_timeout=5.0,
    )


def _release_payload(
    release_id: int,
    tag_name: str,
    published_at: str,
    *,
    draft: bool = False,
    prerelease: bool = False,
) -> dict[str, object]:
    return {
        "id": release_id,
        "tag_name": tag_name,
        "name": tag_name,
        "html_url": f"https://github.com/n8n-io/n8n/releases/tag/{tag_name}",
        "published_at": published_at,
        "draft": draft,
        "prerelease": prerelease,
    }


def test_idempotent_two_runs_send_only_once(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    github_payload = [
        _release_payload(101, "n8n@3.4.5", "2026-12-07T08:19:29Z"),
    ]
    telegram_calls: list[dict[str, object]] = []

    github_transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=github_payload)
    )

    def telegram_handler(request: httpx.Request) -> httpx.Response:
        telegram_calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    telegram_transport = httpx.MockTransport(telegram_handler)

    with (
        httpx.Client(transport=github_transport) as gh_client,
        httpx.Client(transport=telegram_transport) as tg_client,
    ):
        first = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)
        second = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)

    assert first.fetched == 1
    assert first.inserted == 1
    assert first.sent == 1
    assert first.failed == 0

    assert second.fetched == 1
    assert second.inserted == 0
    assert second.sent == 0
    assert second.failed == 0

    assert len(telegram_calls) == 1
    assert "n8n@3.4.5" in str(telegram_calls[0]["text"])


def test_two_new_releases_in_single_response_both_delivered(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    github_payload = [
        _release_payload(202, "n8n@3.4.6", "2026-12-08T10:00:00Z"),
        _release_payload(201, "n8n@3.4.5", "2026-12-07T08:19:29Z"),
        _release_payload(203, "n8n@3.4.7-rc.1", "2026-12-09T10:00:00Z", prerelease=True),
        _release_payload(204, "n8n@3.4.7-draft", "2026-12-09T11:00:00Z", draft=True),
    ]
    sent_texts: list[str] = []

    github_transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=github_payload)
    )

    def telegram_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sent_texts.append(str(body["text"]))
        return httpx.Response(200, json={"ok": True})

    telegram_transport = httpx.MockTransport(telegram_handler)

    with (
        httpx.Client(transport=github_transport) as gh_client,
        httpx.Client(transport=telegram_transport) as tg_client,
    ):
        summary = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)

    assert summary.fetched == 2
    assert summary.inserted == 2
    assert summary.sent == 2
    assert summary.failed == 0
    assert len(sent_texts) == 2
    assert "n8n@3.4.5" in sent_texts[0]
    assert "n8n@3.4.6" in sent_texts[1]


def test_retry_after_github_rate_limit_and_telegram_outage(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    github_payload = [
        _release_payload(301, "n8n@3.5.0", "2026-12-10T12:00:00Z"),
    ]

    github_step = {"mode": "429"}
    telegram_step = {"mode": "down"}

    def github_handler(request: httpx.Request) -> httpx.Response:
        if github_step["mode"] == "429":
            return httpx.Response(429, headers={"Retry-After": "60"})
        return httpx.Response(200, json=github_payload)

    def telegram_handler(request: httpx.Request) -> httpx.Response:
        if telegram_step["mode"] == "down":
            raise httpx.ConnectError("Telegram unreachable", request=request)
        return httpx.Response(200, json={"ok": True})

    with (
        httpx.Client(transport=httpx.MockTransport(github_handler)) as gh_client,
        httpx.Client(transport=httpx.MockTransport(telegram_handler)) as tg_client,
    ):
        # Run 1: GitHub returns HTTP 429 -> fetch error, nothing inserted or sent
        run1 = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)
        assert run1.fetch_errors == 1
        assert run1.inserted == 0
        assert run1.sent == 0

        # Run 2: GitHub recovers, Telegram is unreachable -> stored as pending with last_error
        github_step["mode"] = "ok"
        run2 = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)
        assert run2.fetch_errors == 0
        assert run2.inserted == 1
        assert run2.sent == 0
        assert run2.failed == 1

        storage = ReleaseStorage(settings.db_path)
        pending_row = storage.get_release(301)
        assert pending_row is not None
        assert pending_row.status == "pending"
        assert pending_row.delivered_at is None
        assert pending_row.last_error is not None
        assert "Network error" in pending_row.last_error

        # Run 3: Telegram recovers -> pending record is delivered and marked sent
        telegram_step["mode"] = "ok"
        run3 = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)
        assert run3.inserted == 0
        assert run3.sent == 1
        assert run3.failed == 0

        sent_row = storage.get_release(301)
        assert sent_row is not None
        assert sent_row.status == "sent"
        assert sent_row.delivered_at is not None
        assert sent_row.last_error is None

        storage.mark_error(301, "Late delivery error")
        assert storage.get_release(301) == sent_row


def test_empty_releases_list_does_not_fail(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    github_transport = httpx.MockTransport(lambda request: httpx.Response(200, json=[]))
    telegram_transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"ok": True})
    )

    with (
        httpx.Client(transport=github_transport) as gh_client,
        httpx.Client(transport=telegram_transport) as tg_client,
    ):
        summary = run_monitor(settings, github_client=gh_client, telegram_client=tg_client)

    assert summary.fetched == 0
    assert summary.inserted == 0
    assert summary.sent == 0
    assert summary.failed == 0
    assert summary.fetch_errors == 0


def test_sample_dry_run_prints_without_creating_configured_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _make_settings(tmp_path)
    sample_file = Path("fixtures/n8n_sample.json")

    summary = run_monitor(settings, sample=True, sample_path=sample_file, dry_run=True)
    captured = capsys.readouterr()

    assert summary.fetched == 1
    assert summary.inserted == 1
    assert summary.sent == 0
    assert summary.failed == 0
    assert "[DRY-RUN]" in captured.out
    assert "n8n@3.4.5" in captured.out

    assert not settings.db_path.exists()
