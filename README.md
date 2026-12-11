# release-monitor

A lightweight Python CLI tool that monitors GitHub repositories for new releases, tracks delivery in SQLite, and sends notifications to Telegram.

## Features

- Fetches recent releases from the GitHub REST API (`/repos/{owner}/{repo}/releases?per_page=10`) via `httpx`
- Ignores `draft` and `prerelease` releases
- Tracks pending and sent releases across runs
- Supports `--sample` (local fixture) and `--dry-run` (console output without Telegram tokens or marking releases as `sent`)

## Installation

Requirements: uv and Python 3.13 or later. Run the commands below from the repository root.

```bash
uv sync
```

## Demo (no tokens required)

Run against the bundled `fixtures/n8n_sample.json` fixture in dry-run mode:

```bash
uv run python -m release_monitor.cli --sample --dry-run --once
```

Each demo run uses a fresh temporary database and deletes it on exit. The configured delivery queue stays untouched.

For a live preview, run `uv run python -m release_monitor.cli --dry-run --once`. This saves newly discovered releases to the configured database and prints all pending cards. They remain queued for the next run with Telegram enabled. The summary's `new` count is the number of rows inserted during this run.

## Configuration

Copy `.env.example` to `.env` and fill in your Telegram credentials:

```bash
cp .env.example .env
```

- `TELEGRAM_BOT_TOKEN`: Telegram bot token from `@BotFather`
- `TELEGRAM_CHAT_ID`: Target chat or channel ID
- `GITHUB_REPOS`: Comma-separated `owner/repo` list (default: `n8n-io/n8n`)
- `DB_PATH`: SQLite database path (default: `data/state.db`)

Run a live check:

```bash
uv run python -m release_monitor.cli --once
```

## Delivery semantics

Queued releases use at-least-once delivery. Each live run retries pending notifications until Telegram accepts them and SQLite records them as sent. Delivery requires continued runs and eventual recovery from errors. If Telegram accepts a message but its response is lost or the database update fails, the next run can send a duplicate. Run one monitor at a time per database to avoid overlapping sends.

## Development

```bash
uv run pytest
uv run ruff check .
```
