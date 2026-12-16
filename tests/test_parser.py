"""Tests for HTML parsing, URL normalization, and timestamp handling."""

from datetime import datetime
from pathlib import Path

from parser import normalize_url, parse_notifications, parse_rise_timestamp


FIXTURES = Path(__file__).parent / "fixtures"
BASE_URL = "https://rise.sajiloworkspace.com"


def test_parse_get_notifications_json():
    raw = (FIXTURES / "get_notifications.json").read_text(encoding="utf-8")
    ref_now = datetime(2026, 12, 16, 12, 0, 0)
    items = parse_notifications(raw, base_url=BASE_URL, reference_now=ref_now)

    assert len(items) == 2

    first = items[0]
    assert first.notification_id == "39516"
    assert first.notification_type == "finished"
    assert first.is_read is False
    assert first.sender == "Rabindra Bishwakarma"
    assert first.task_id == "1307"
    assert first.task_name == "Admin Panel Publicly Accessible"
    assert first.project_name == "Sajilo Life Marketplace - (ECom)"
    assert first.task_url == "https://rise.sajiloworkspace.com/index.php/tasks/view/1307"
    assert first.created_at == "Today at 10:17:49 am"
    assert first.created_at_iso == "2026-12-16T10:17:49"

    second = items[1]
    assert second.notification_id == "39436"
    assert second.notification_type == "comment"
    assert second.is_read is True
    assert second.sender == "Sneha Adhikari"
    assert second.comment_text == "Ankit Khanal Provide the update on this task"
    assert second.task_url == "https://rise.sajiloworkspace.com/index.php/tasks/view/4830"


def test_parse_load_more_html_and_entities():
    raw = (FIXTURES / "load_more_20.html").read_text(encoding="utf-8")
    items = parse_notifications(raw, base_url=BASE_URL)

    assert len(items) == 2
    assert items[0].notification_type == "assigned"
    assert items[1].notification_type == "comment"
    assert items[1].comment_text == "Ankit & Prashant are shortlisting the candidates."


def test_empty_and_malformed_responses():
    assert parse_notifications("", base_url=BASE_URL) == []
    assert parse_notifications('{"success": true, "notification_list": ""}', base_url=BASE_URL) == []
    assert parse_notifications("<div>not a notification</div>", base_url=BASE_URL) == []
    assert parse_notifications("{broken json", base_url=BASE_URL) == []


def test_url_normalization_and_safety():
    assert normalize_url("/index.php/tasks/view/42", BASE_URL) == (
        "https://rise.sajiloworkspace.com/index.php/tasks/view/42"
    )
    assert normalize_url("https://rise.sajiloworkspace.com/index.php/tasks/view/42", BASE_URL) == (
        "https://rise.sajiloworkspace.com/index.php/tasks/view/42"
    )
    assert normalize_url("#", BASE_URL) is None
    assert normalize_url("javascript:alert(1)", BASE_URL) is None
    assert normalize_url("", BASE_URL) is None


def test_parse_rise_timestamp():
    ref = datetime(2026, 12, 16, 14, 0, 0)
    assert parse_rise_timestamp("Today at 09:04:58 am", ref) == "2026-12-16T09:04:58"
    assert parse_rise_timestamp("Yesterday at 05:51:37 pm", ref) == "2026-12-15T17:51:37"
    assert parse_rise_timestamp("2026-12-10 09:24:13 am", ref) == "2026-12-10T09:24:13"
    assert parse_rise_timestamp("unparseable", ref) is None
