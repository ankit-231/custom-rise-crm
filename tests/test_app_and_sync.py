"""Tests for scraper authentication, login flow, sync pagination, and Flask UI."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from app import create_app
from config import Config
from database import NotificationDatabase
from mention_detector import MentionDetector
from parser import parse_notifications
from scraper import AuthenticationError, RiseNotificationScraper, login_with_credentials
from sync_service import SyncService


FIXTURES = Path(__file__).parent / "fixtures"


def _config(
    tmp_path,
    auth_mode="cookie",
    username="",
    password="",
    session_cookie="dummy-session",
    max_pages=3,
) -> Config:
    return Config(
        base_url="https://rise.sajiloworkspace.com",
        auth_mode=auth_mode,
        username=username,
        password=password,
        session_cookie=session_cookie,
        csrf_cookie="dummy-csrf",
        mention_names=("Ankit Khanal", "Ankit"),
        poll_interval_seconds=300,
        max_pages=max_pages,
        request_timeout=5,
        db_path=str(tmp_path / "test.db"),
        flask_host="127.0.0.1",
        flask_port=5000,
        env_file=str(tmp_path / ".env"),
    )


def test_config_validation_enforces_modes(tmp_path):
    unconfigured = _config(tmp_path, auth_mode="", session_cookie="")
    assert not unconfigured.is_configured()
    assert any("authentication mode" in e.lower() for e in unconfigured.validate())

    bad_login = _config(tmp_path, auth_mode="login", username="", password="", session_cookie="")
    errs = bad_login.validate()
    assert any("username" in e.lower() for e in errs)
    assert any("password" in e.lower() for e in errs)

    bad_cookie = _config(tmp_path, auth_mode="cookie", session_cookie="")
    assert any("ci_session" in e.lower() for e in bad_cookie.validate())

    good_login = _config(tmp_path, auth_mode="login", username="a@b.com", password="pw", session_cookie="")
    assert good_login.is_configured()

    env_path = tmp_path / ".env"
    good_login.save_to_env(str(env_path))
    reloaded = Config.from_env(str(env_path))
    assert reloaded.auth_mode == "login"
    assert reloaded.username == "a@b.com"
    assert reloaded.password == "pw"


def test_login_with_credentials_success_and_failure():
    signin_html = (FIXTURES / "login_page.html").read_text(encoding="utf-8")
    mock_session = MagicMock()
    mock_session.get.return_value = MagicMock(status_code=200, text=signin_html, url="https://rise.sajiloworkspace.com/index.php/signin")
    mock_session.post.return_value = MagicMock(
        status_code=200,
        text="<html><body>Dashboard</body></html>",
        url="https://rise.sajiloworkspace.com/index.php/dashboard",
    )
    c1 = MagicMock(name="ci_session", value="new_sess_123")
    c1.name = "ci_session"
    c2 = MagicMock(name="rise_csrf_cookie", value="csrf_456")
    c2.name = "rise_csrf_cookie"
    mock_session.cookies = [c1, c2]

    sess, csrf = login_with_credentials(
        "https://rise.sajiloworkspace.com",
        "ankit@example.com",
        "secret",
        session=mock_session,
    )
    assert sess == "new_sess_123"
    assert csrf == "csrf_456"

    # Failed login returns login page again
    mock_session.post.return_value = MagicMock(
        status_code=200,
        text=signin_html,
        url="https://rise.sajiloworkspace.com/index.php/signin",
    )
    with pytest.raises(AuthenticationError):
        login_with_credentials(
            "https://rise.sajiloworkspace.com",
            "ankit@example.com",
            "wrong",
            session=mock_session,
        )


def test_scraper_detects_missing_and_expired_sessions(tmp_path):
    scraper_no_cookie = RiseNotificationScraper(_config(tmp_path, session_cookie=""))
    with pytest.raises(AuthenticationError):
        scraper_no_cookie.fetch_get_notifications()

    for status_code in (401, 403):
        mock_session = MagicMock()
        mock_session.get.return_value = MagicMock(status_code=status_code, text="", headers={}, url="")
        scraper = RiseNotificationScraper(_config(tmp_path), session=mock_session)
        with pytest.raises(AuthenticationError):
            scraper.fetch_get_notifications()

    mock_session = MagicMock()
    mock_session.get.return_value = MagicMock(
        status_code=302,
        text="",
        headers={"Location": "https://rise.sajiloworkspace.com/index.php/signin"},
        url="",
    )
    scraper = RiseNotificationScraper(_config(tmp_path), session=mock_session)
    with pytest.raises(AuthenticationError):
        scraper.fetch_get_notifications()

    login_html = (FIXTURES / "login_page.html").read_text(encoding="utf-8")
    mock_session.get.return_value = MagicMock(
        status_code=200,
        text=login_html,
        headers={"Content-Type": "text/html"},
        url="https://rise.sajiloworkspace.com/index.php/signin",
    )
    with pytest.raises(AuthenticationError):
        scraper.fetch_get_notifications()


def test_sync_pagination_and_deduplication(tmp_path):
    cfg = _config(tmp_path, max_pages=3)
    db = NotificationDatabase(cfg.db_path)

    item_template = (
        '<a class="list-group-item unread-notification" data-notification-id="{nid}" '
        'data-action-url="https://rise.sajiloworkspace.com/index.php/tasks/view" data-post-id="10">'
        '<div class="w100p"><div class="mb5"><strong>Sneha</strong>'
        '<span class="text-off float-end"><small>Today at 10:00:00 am</small></span></div>'
        '<div class="m0 text-break">Commented on a task.<div>Comment: <p>Ankit check #{nid}</p></div>'
        '<div>Project: ECom</div></div></div></a>'
    )
    page0 = json.dumps({"success": True, "notification_list": "".join(item_template.format(nid=200 - i) for i in range(20))})
    page1 = (FIXTURES / "load_more_20.html").read_text(encoding="utf-8")

    scraper = MagicMock()
    scraper.fetch_get_notifications.return_value = page0
    scraper.fetch_load_more.return_value = page1

    service = SyncService(cfg, db, scraper=scraper)
    res1 = service.sync_once()
    assert res1.success is True
    assert res1.pages_fetched == 2
    assert res1.new_count == 22
    assert res1.mention_count == 21

    res2 = service.sync_once()
    assert res2.success is True
    assert res2.pages_fetched == 1
    assert res2.new_count == 0


def test_flask_ui_login_redirect_settings_and_secret_safety(tmp_path):
    # Unconfigured app redirects / to /login
    unconf_cfg = _config(tmp_path, auth_mode="", session_cookie="")
    app = create_app(config=unconf_cfg, start_poller=False)
    client = app.test_client()

    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    # Submitting /login without required fields returns 400 with validation errors
    bad_post = client.post(
        "/login",
        data={"auth_mode": "cookie", "base_url": "https://rise.sajiloworkspace.com", "mention_names": "Ankit"},
    )
    assert bad_post.status_code == 400
    assert "ci_session" in bad_post.get_data(as_text=True)

    # Submitting /login in login mode signs in, saves .env, and redirects to /
    with patch("app.login_with_credentials", return_value=("SESS_SECRET_XYZ", "CSRF_SECRET_ABC")):
        with patch.object(app.config["SYNC_SERVICE"], "sync_once") as mock_sync:
            mock_sync.return_value = MagicMock(success=True, fetched_count=0, mention_count=0)
            ok_post = client.post(
                "/login",
                data={
                    "auth_mode": "login",
                    "base_url": "https://rise.sajiloworkspace.com",
                    "mention_names": "Ankit Khanal, Ankit",
                    "username": "ankit@example.com",
                    "password": "MY_SECRET_PASSWORD",
                },
                follow_redirects=False,
            )
    assert ok_post.status_code == 302
    assert ok_post.headers["Location"].endswith("/")

    # Settings page updates .env and never leaks password or cookies in HTML
    settings_resp = client.get("/settings")
    assert settings_resp.status_code == 200
    settings_html = settings_resp.get_data(as_text=True)
    assert "MY_SECRET_PASSWORD" not in settings_html
    assert "SESS_SECRET_XYZ" not in settings_html
    assert "CSRF_SECRET_ABC" not in settings_html

    # Inbox renders mentions and never exposes secrets
    db: NotificationDatabase = app.config["RISE_DB"]
    raw = (FIXTURES / "get_notifications.json").read_text(encoding="utf-8")
    items = MentionDetector(("Ankit Khanal", "Ankit")).apply(
        parse_notifications(raw, "https://rise.sajiloworkspace.com")
    )
    db.upsert_notifications(items)

    inbox = client.get("/")
    assert inbox.status_code == 200
    inbox_html = inbox.get_data(as_text=True)
    assert "39436" in inbox_html
    assert "39516" not in inbox_html
    assert "MY_SECRET_PASSWORD" not in inbox_html
    assert "SESS_SECRET_XYZ" not in inbox_html
