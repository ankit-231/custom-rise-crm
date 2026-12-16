"""SQLite persistence and deduplication for Rise CRM notifications."""

from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
from typing import Iterator, Optional

from models import Notification, SyncResult


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class NotificationDatabase:
    """SQLite storage for notifications, local viewed state, and sync metadata."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notifications (
                    notification_id TEXT PRIMARY KEY,
                    notification_type TEXT NOT NULL,
                    is_mention INTEGER NOT NULL DEFAULT 0,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    is_viewed INTEGER NOT NULL DEFAULT 0,
                    sender TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL DEFAULT '',
                    comment_text TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT '',
                    created_at_iso TEXT,
                    project_name TEXT,
                    task_name TEXT,
                    task_id TEXT,
                    task_url TEXT,
                    notification_url TEXT,
                    raw_text TEXT NOT NULL DEFAULT '',
                    raw_html TEXT NOT NULL DEFAULT '',
                    discovered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_notifications_mention_created
                ON notifications (is_mention, created_at_iso, discovered_at)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    last_sync_at TEXT,
                    last_success_at TEXT,
                    last_error TEXT,
                    auth_error INTEGER NOT NULL DEFAULT 0,
                    last_fetched_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO sync_state (id, auth_error, last_fetched_count) VALUES (1, 0, 0)"
            )

    def get_existing_ids(self, notification_ids: list[str]) -> set[str]:
        """Return the subset of notification_ids already stored in SQLite."""
        if not notification_ids:
            return set()
        placeholders = ",".join("?" for _ in notification_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT notification_id FROM notifications WHERE notification_id IN ({placeholders})",
                notification_ids,
            ).fetchall()
        return {row["notification_id"] for row in rows}

    def upsert_notifications(self, notifications: list[Notification]) -> tuple[int, int]:
        """Insert new notifications or update metadata on existing ones."""
        if not notifications:
            return 0, 0

        now_iso = _utc_now_iso()
        ids = [n.notification_id for n in notifications]
        existing_ids = self.get_existing_ids(ids)

        new_count = 0
        updated_count = 0
        seen_in_batch: set[str] = set()

        with self._connect() as conn:
            for n in notifications:
                if n.notification_id in seen_in_batch:
                    continue
                seen_in_batch.add(n.notification_id)

                if n.notification_id in existing_ids:
                    updated_count += 1
                    conn.execute(
                        """
                        UPDATE notifications SET
                            notification_type = ?,
                            is_mention = ?,
                            is_read = ?,
                            sender = ?,
                            content = ?,
                            comment_text = ?,
                            created_at = ?,
                            created_at_iso = COALESCE(?, created_at_iso),
                            project_name = ?,
                            task_name = ?,
                            task_id = ?,
                            task_url = ?,
                            notification_url = ?,
                            raw_text = ?,
                            raw_html = ?,
                            updated_at = ?
                        WHERE notification_id = ?
                        """,
                        (
                            n.notification_type,
                            int(n.is_mention),
                            int(n.is_read),
                            n.sender,
                            n.content,
                            n.comment_text,
                            n.created_at,
                            n.created_at_iso,
                            n.project_name,
                            n.task_name,
                            n.task_id,
                            n.task_url,
                            n.notification_url,
                            n.raw_text,
                            n.raw_html,
                            now_iso,
                            n.notification_id,
                        ),
                    )
                else:
                    new_count += 1
                    conn.execute(
                        """
                        INSERT INTO notifications (
                            notification_id, notification_type, is_mention, is_read,
                            is_viewed, sender, content, comment_text, created_at,
                            created_at_iso, project_name, task_name, task_id,
                            task_url, notification_url, raw_text, raw_html,
                            discovered_at, updated_at
                        ) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            n.notification_id,
                            n.notification_type,
                            int(n.is_mention),
                            int(n.is_read),
                            n.sender,
                            n.content,
                            n.comment_text,
                            n.created_at,
                            n.created_at_iso,
                            n.project_name,
                            n.task_name,
                            n.task_id,
                            n.task_url,
                            n.notification_url,
                            n.raw_text,
                            n.raw_html,
                            n.discovered_at or now_iso,
                            now_iso,
                        ),
                    )
        return new_count, updated_count

    def mark_viewed(self, notification_id: str, viewed: bool = True) -> bool:
        """Mark a notification as viewed or unviewed in the local application."""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE notifications SET is_viewed = ? WHERE notification_id = ?",
                (int(viewed), notification_id),
            )
        return cur.rowcount > 0

    def mark_all_viewed(self, mentions_only: bool = True) -> int:
        """Mark all notifications (or only mentions) as viewed locally."""
        with self._connect() as conn:
            if mentions_only:
                cur = conn.execute(
                    "UPDATE notifications SET is_viewed = 1 WHERE is_mention = 1 AND is_viewed = 0"
                )
            else:
                cur = conn.execute(
                    "UPDATE notifications SET is_viewed = 1 WHERE is_viewed = 0"
                )
        return cur.rowcount

    def query_notifications(
        self,
        mentions_only: bool = True,
        search: str = "",
        sender: str = "",
        project: str = "",
        date_filter: str = "",
        viewed_filter: str = "all",
    ) -> list[Notification]:
        """Query stored notifications with filtering and newest-first sorting."""
        clauses: list[str] = []
        params: list[object] = []

        if mentions_only:
            clauses.append("is_mention = 1")
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(content LIKE ? OR raw_text LIKE ? OR task_name LIKE ? OR sender LIKE ? OR project_name LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        if sender.strip():
            clauses.append("sender = ?")
            params.append(sender.strip())
        if project.strip():
            clauses.append("project_name = ?")
            params.append(project.strip())
        if date_filter.strip():
            # Match either ISO date prefix (YYYY-MM-DD) or human label (Today/Yesterday)
            df = date_filter.strip()
            clauses.append("(created_at_iso LIKE ? OR created_at LIKE ? OR discovered_at LIKE ?)")
            params.extend([f"{df}%", f"%{df}%", f"{df}%"])
        if viewed_filter == "unread":
            clauses.append("is_viewed = 0")
        elif viewed_filter == "read":
            clauses.append("is_viewed = 1")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM notifications
            {where_sql}
            ORDER BY
                CAST(notification_id AS INTEGER) DESC,
                COALESCE(created_at_iso, discovered_at) DESC,
                notification_id DESC
        """
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_notification(row) for row in rows]

    def get_filter_options(self, mentions_only: bool = True) -> dict[str, list[str]]:
        """Return sorted distinct senders and projects for UI filter dropdowns."""
        where = "WHERE is_mention = 1" if mentions_only else ""
        with self._connect() as conn:
            senders = [
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT sender FROM notifications {where} ORDER BY sender ASC"
                ).fetchall()
                if r[0]
            ]
            projects = [
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT project_name FROM notifications {where} ORDER BY project_name ASC"
                ).fetchall()
                if r[0]
            ]
        return {"senders": senders, "projects": projects}

    def get_stats(self) -> dict[str, int]:
        """Return counts of total, mention, and unviewed mention notifications."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_count,
                    COALESCE(SUM(CASE WHEN is_mention = 1 THEN 1 ELSE 0 END), 0) AS mention_count,
                    COALESCE(SUM(CASE WHEN is_mention = 1 AND is_viewed = 0 THEN 1 ELSE 0 END), 0) AS unviewed_mention_count
                FROM notifications
                """
            ).fetchone()
        return {
            "total_count": int(row["total_count"]),
            "mention_count": int(row["mention_count"]),
            "unviewed_mention_count": int(row["unviewed_mention_count"]),
        }

    def record_sync_result(self, result: SyncResult) -> None:
        """Persist the latest sync timestamp and error state."""
        synced_at = result.synced_at or _utc_now_iso()
        with self._connect() as conn:
            if result.success:
                conn.execute(
                    """
                    UPDATE sync_state SET
                        last_sync_at = ?,
                        last_success_at = ?,
                        last_error = NULL,
                        auth_error = 0,
                        last_fetched_count = ?
                    WHERE id = 1
                    """,
                    (synced_at, synced_at, result.fetched_count),
                )
            else:
                conn.execute(
                    """
                    UPDATE sync_state SET
                        last_sync_at = ?,
                        last_error = ?,
                        auth_error = ?
                    WHERE id = 1
                    """,
                    (synced_at, result.error_message, int(result.auth_error)),
                )

    def get_sync_state(self) -> dict[str, object]:
        """Return the latest persisted sync status."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
        return dict(row) if row else {}

    @staticmethod
    def _row_to_notification(row: sqlite3.Row) -> Notification:
        return Notification(
            notification_id=row["notification_id"],
            notification_type=row["notification_type"],
            is_mention=bool(row["is_mention"]),
            is_read=bool(row["is_read"]),
            is_viewed=bool(row["is_viewed"]),
            sender=row["sender"],
            content=row["content"],
            comment_text=row["comment_text"],
            created_at=row["created_at"],
            created_at_iso=row["created_at_iso"],
            project_name=row["project_name"],
            task_name=row["task_name"],
            task_id=row["task_id"],
            task_url=row["task_url"],
            notification_url=row["notification_url"],
            raw_text=row["raw_text"],
            raw_html=row["raw_html"],
            discovered_at=row["discovered_at"],
        )
