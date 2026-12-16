"""Tests for mention detection in Rise CRM notifications."""

from models import Notification
from mention_detector import MentionDetector


def _make_notif(notification_type: str, comment_text: str = "", raw_text: str = "") -> Notification:
    return Notification(
        notification_id="1",
        notification_type=notification_type,
        is_mention=False,
        is_read=False,
        sender="Sneha Adhikari",
        content=comment_text or raw_text,
        comment_text=comment_text,
        created_at="Today at 10:00:00 am",
        raw_text=raw_text or comment_text,
    )


def test_matches_full_name_with_extra_whitespace_and_case():
    detector = MentionDetector(["Ankit Khanal", "Ankit"])
    notif = _make_notif("comment", comment_text="ankit   khanal Provide the update")
    assert detector.is_comment_mention(notif) is True


def test_matches_first_name_and_at_mention():
    detector = MentionDetector(["Ankit Khanal", "Ankit"])
    assert detector.is_comment_mention(_make_notif("comment", "Ankit and Prashant are shortlisting.")) is True
    assert detector.is_comment_mention(_make_notif("comment", "Hey @Ankit, please check this.")) is True


def test_ignores_non_comment_notifications_containing_name():
    detector = MentionDetector(["Ankit Khanal", "Ankit"])
    assigned = _make_notif(
        "assigned",
        comment_text="",
        raw_text="Assigned a task to Ankit Khanal Task: #5177 - Ankit: Implement API",
    )
    updated = _make_notif(
        "updated",
        comment_text="",
        raw_text="Updated a task. Task: #5172 Collaborators: Ankit Khanal, Ashma Shrestha",
    )
    assert detector.is_comment_mention(assigned) is False
    assert detector.is_comment_mention(updated) is False


def test_avoids_partial_word_matches():
    detector = MentionDetector(["Ankit Khanal", "Ankit"])
    notif = _make_notif("comment", comment_text="Ankita and Sankit reviewed the PR.")
    assert detector.is_comment_mention(notif) is False
