from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

GITHUB_API_BASE = "https://api.github.com"


class GitHubClientError(Exception):
    """Raised when fetching releases from GitHub or a fixture fails."""


@dataclass(frozen=True)
class Release:
    """Normalized GitHub release record."""

    release_id: int
    repo: str
    tag_name: str
    name: str
    html_url: str
    published_at: str


def _parse_releases(payload: Any, repo: str) -> list[Release]:
    if isinstance(payload, dict):
        items = [payload]
    elif isinstance(payload, list):
        items = payload
    else:
        raise GitHubClientError(f"Unexpected GitHub payload type for {repo}: {type(payload).__name__}")

    releases: list[Release] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("draft") is True or item.get("prerelease") is True:
            continue

        release_id = item.get("id")
        tag_name = item.get("tag_name")
        html_url = item.get("html_url")
        published_at = item.get("published_at") or item.get("created_at") or ""

        if release_id is None or not tag_name or not html_url:
            continue

        releases.append(
            Release(
                release_id=int(release_id),
                repo=repo,
                tag_name=str(tag_name),
                name=str(item.get("name") or tag_name),
                html_url=str(html_url),
                published_at=str(published_at),
            )
        )
    return releases


def load_sample_releases(sample_path: str | Path, repo: str = "n8n-io/n8n") -> list[Release]:
    """Load releases from a local JSON fixture file."""
    path = Path(sample_path)
    try:
        raw = path.read_text(encoding="utf-8")
        payload = json.loads(raw)
    except OSError as exc:
        raise GitHubClientError(f"Failed to read sample fixture {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise GitHubClientError(f"Invalid JSON in sample fixture {path}: {exc}") from exc

    return _parse_releases(payload, repo=repo)


def fetch_releases(
    repo: str,
    *,
    per_page: int = 10,
    timeout: float = 15.0,
    client: httpx.Client | None = None,
) -> list[Release]:
    """Fetch non-draft, non-prerelease releases for a GitHub repository."""
    url = f"{GITHUB_API_BASE}/repos/{repo}/releases"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "release-monitor/0.1.0",
    }
    params = {"per_page": per_page}

    owns_client = client is None
    http_client = client or httpx.Client(timeout=timeout)
    try:
        response = http_client.get(url, params=params, headers=headers)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "unknown")
            raise GitHubClientError(
                f"GitHub API rate limit exceeded (HTTP 429) for {repo}; Retry-After={retry_after}"
            )
        response.raise_for_status()
        payload = response.json()
    except GitHubClientError:
        raise
    except httpx.TimeoutException as exc:
        raise GitHubClientError(f"Timeout fetching releases for {repo}: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        raise GitHubClientError(
            f"GitHub API error for {repo}: HTTP {exc.response.status_code}"
        ) from exc
    except httpx.RequestError as exc:
        raise GitHubClientError(f"Network error fetching releases for {repo}: {exc}") from exc
    except ValueError as exc:
        raise GitHubClientError(f"Invalid JSON response from GitHub for {repo}: {exc}") from exc
    finally:
        if owns_client:
            http_client.close()

    return _parse_releases(payload, repo=repo)
