from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from release_monitor.github_client import Release


@dataclass(frozen=True)
class StoredRelease:
    """Release row persisted in SQLite."""

    release_id: int
    repo: str
    tag_name: str
    html_url: str
    published_at: str
    status: str
    delivered_at: str | None
    last_error: str | None


class ReleaseStorage:
    """SQLite-backed state store for release notifications."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS releases (
                    release_id INTEGER PRIMARY KEY,
                    repo TEXT NOT NULL,
                    tag_name TEXT NOT NULL,
                    html_url TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending', 'sent')),
                    delivered_at TEXT,
                    last_error TEXT
                )
                """
            )

    def save_pending(self, releases: list[Release]) -> int:
        """Insert newly discovered releases as `pending`, ignoring existing IDs."""
        if not releases:
            return 0

        inserted = 0
        with self._connect() as conn:
            for release in releases:
                cursor = conn.execute(
                    """
                    INSERT INTO releases (
                        release_id, repo, tag_name, html_url, published_at, status
                    )
                    VALUES (?, ?, ?, ?, ?, 'pending')
                    ON CONFLICT(release_id) DO NOTHING
                    """,
                    (
                        release.release_id,
                        release.repo,
                        release.tag_name,
                        release.html_url,
                        release.published_at,
                    ),
                )
                inserted += cursor.rowcount
        return inserted

    def get_pending(self) -> list[StoredRelease]:
        """Return all pending releases ordered chronologically."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT release_id, repo, tag_name, html_url, published_at,
                       status, delivered_at, last_error
                FROM releases
                WHERE status = 'pending'
                ORDER BY published_at ASC, release_id ASC
                """
            ).fetchall()
        return [self._row_to_model(row) for row in rows]

    def mark_sent(self, release_id: int, delivered_at: str | None = None) -> None:
        """Mark a release as delivered."""
        timestamp = delivered_at or datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE releases
                SET status = 'sent',
                    delivered_at = ?,
                    last_error = NULL
                WHERE release_id = ?
                """,
                (timestamp, release_id),
            )

    def mark_error(self, release_id: int, error: str) -> None:
        """Record delivery error while keeping the release in `pending`."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE releases
                SET last_error = ?
                WHERE release_id = ? AND status = 'pending'
                """,
                (error, release_id),
            )

    def get_release(self, release_id: int) -> StoredRelease | None:
        """Fetch a single stored release by ID."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT release_id, repo, tag_name, html_url, published_at,
                       status, delivered_at, last_error
                FROM releases
                WHERE release_id = ?
                """,
                (release_id,),
            ).fetchone()
        return self._row_to_model(row) if row is not None else None

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> StoredRelease:
        return StoredRelease(
            release_id=int(row["release_id"]),
            repo=str(row["repo"]),
            tag_name=str(row["tag_name"]),
            html_url=str(row["html_url"]),
            published_at=str(row["published_at"]),
            status=str(row["status"]),
            delivered_at=row["delivered_at"],
            last_error=row["last_error"],
        )
