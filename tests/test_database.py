"""Tests for SQLite persistence, deduplication, and filtering."""

from database import NotificationDatabase
from models import Notification, SyncResult


def _notif(nid: str, is_mention: bool = True, sender: str = "Sneha Adhikari", project: str = "ECom") -> Notification:
    return Notification(
        notification_id=nid,
        notification_type="comment" if is_mention else "updated",
        is_mention=is_mention,
        is_read=False,
        sender=sender,
        content=f"Comment {nid} for Ankit",
        comment_text=f"Comment {nid} for Ankit" if is_mention else "",
        created_at="Today at 10:00:00 am",
        created_at_iso=f"2026-12-16T10:00:{int(nid) % 60:02d}",
        project_name=project,
        task_name="Test Task",
        task_id="100",
        task_url="https://rise.sajiloworkspace.com/index.php/tasks/view/100",
        raw_text=f"Comment {nid} for Ankit",
    )


def test_upsert_deduplicates_and_preserves_viewed_state(tmp_path):
    db = NotificationDatabase(str(tmp_path / "test.db"))
    n1 = _notif("39436", is_mention=True)
    new_cnt, upd_cnt = db.upsert_notifications([n1, n1])
    assert (new_cnt, upd_cnt) == (1, 0)

    assert db.mark_viewed("39436", viewed=True) is True

    # Re-upsert with updated Rise read status should not reset local is_viewed
    n1_updated = _notif("39436", is_mention=True)
    n1_updated.is_read = True
    new_cnt, upd_cnt = db.upsert_notifications([n1_updated])
    assert (new_cnt, upd_cnt) == (0, 1)

    rows = db.query_notifications(mentions_only=True)
    assert len(rows) == 1
    assert rows[0].is_viewed is True
    assert rows[0].is_read is True


def test_query_filters_and_stats(tmp_path):
    db = NotificationDatabase(str(tmp_path / "test.db"))
    db.upsert_notifications(
        [
            _notif("1", is_mention=True, sender="Sneha Adhikari", project="ECom"),
            _notif("2", is_mention=True, sender="Anwesha Deo", project="HR"),
            _notif("3", is_mention=False, sender="Rabindra", project="ECom"),
        ]
    )
    db.mark_viewed("1", viewed=True)

    assert len(db.query_notifications(mentions_only=True)) == 2
    assert len(db.query_notifications(mentions_only=False)) == 3
    assert len(db.query_notifications(mentions_only=True, sender="Anwesha Deo")) == 1
    assert len(db.query_notifications(mentions_only=True, project="ECom")) == 1
    assert len(db.query_notifications(mentions_only=True, viewed_filter="unread")) == 1
    assert len(db.query_notifications(mentions_only=True, search="Comment 2")) == 1

    stats = db.get_stats()
    assert stats == {"total_count": 3, "mention_count": 2, "unviewed_mention_count": 1}


def test_sync_state_preserves_notifications_on_failure(tmp_path):
    db = NotificationDatabase(str(tmp_path / "test.db"))
    db.upsert_notifications([_notif("10", is_mention=True)])
    db.record_sync_result(SyncResult(success=True, fetched_count=1, synced_at="2026-12-16T10:00:00+00:00"))
    db.record_sync_result(
        SyncResult(
            success=False,
            error_message="Session expired",
            auth_error=True,
            synced_at="2026-12-16T10:05:00+00:00",
        )
    )

    state = db.get_sync_state()
    assert state["auth_error"] == 1
    assert state["last_error"] == "Session expired"
    assert state["last_success_at"] == "2026-12-16T10:00:00+00:00"
    assert len(db.query_notifications(mentions_only=True)) == 1
