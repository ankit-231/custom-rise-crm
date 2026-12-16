"""Flask web interface and CLI entry point for the Rise CRM Mention Inbox."""

import argparse
import re
from typing import Optional

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from markupsafe import Markup, escape

from config import Config, VALID_AUTH_MODES
from database import NotificationDatabase
from scraper import AuthenticationError, RiseScraperError, login_with_credentials
from sync_service import SyncService


def _compile_mention_patterns(mention_names: tuple[str, ...]) -> list[re.Pattern[str]]:
    return [
        re.compile(
            rf"(?<!\w)@?{r'\s+'.join(re.escape(p) for p in name.split())}(?!\w)",
            re.IGNORECASE,
        )
        for name in sorted(set(mention_names), key=len, reverse=True)
        if name.strip()
    ]


def create_app(
    config: Optional[Config] = None,
    start_poller: bool = False,
) -> Flask:
    """Create and configure the Flask application."""
    cfg = config or Config.from_env()
    db = NotificationDatabase(cfg.db_path)
    sync_service = SyncService(cfg, db)

    app = Flask(__name__)
    # Local-only ephemeral key for flash messages; never derived from Rise cookies.
    app.secret_key = "rise-mention-inbox-local-ui"

    app.config["RISE_CONFIG"] = cfg
    app.config["RISE_DB"] = db
    app.config["SYNC_SERVICE"] = sync_service

    def current_config() -> Config:
        return app.config["RISE_CONFIG"]

    def apply_new_config(new_cfg: Config) -> None:
        app.config["RISE_CONFIG"] = new_cfg
        sync_service.update_config(new_cfg)

    @app.template_filter("highlight_mentions")
    def highlight_mentions_filter(text: str) -> Markup:
        if not text:
            return Markup("")
        escaped = str(escape(text))
        for pattern in _compile_mention_patterns(current_config().mention_names):
            escaped = pattern.sub(
                lambda m: f'<mark class="mention-highlight">{m.group(0)}</mark>',
                escaped,
            )
        return Markup(escaped)

    @app.template_filter("safe_http_url")
    def safe_http_url_filter(url: Optional[str]) -> Optional[str]:
        if url and (url.startswith("https://") or url.startswith("http://")):
            return url
        return None

    @app.context_processor
    def inject_nav_context():
        c = current_config()
        return {
            "active_config": c,
            "is_configured": c.is_configured(),
            "mention_names": c.mention_names,
            "poll_interval": c.poll_interval_seconds,
            "sync_state": db.get_sync_state(),
            "stats": db.get_stats(),
        }

    @app.route("/", methods=["GET"])
    def index():
        c = current_config()
        if not c.is_configured():
            for err in c.validate():
                flash(err, "warning")
            return redirect(url_for("login"))

        tab = request.args.get("tab", "mentions")
        if tab not in ("mentions", "all"):
            tab = "mentions"
        mentions_only = tab == "mentions"

        search = request.args.get("q", "").strip()
        sender = request.args.get("sender", "").strip()
        project = request.args.get("project", "").strip()
        date_filter = request.args.get("date", "").strip()
        viewed_filter = request.args.get("status", "all").strip()
        if viewed_filter not in ("all", "unread", "read"):
            viewed_filter = "all"

        notifications = db.query_notifications(
            mentions_only=mentions_only,
            search=search,
            sender=sender,
            project=project,
            date_filter=date_filter,
            viewed_filter=viewed_filter,
        )
        filter_options = db.get_filter_options(mentions_only=mentions_only)

        return render_template(
            "index.html",
            notifications=notifications,
            tab=tab,
            search=search,
            sender=sender,
            project=project,
            date_filter=date_filter,
            viewed_filter=viewed_filter,
            senders=filter_options["senders"],
            projects=filter_options["projects"],
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        c = current_config()
        if request.method == "GET":
            return render_template(
                "login.html",
                tab="login",
                selected_mode=c.auth_mode if c.auth_mode in VALID_AUTH_MODES else "",
                form_base_url=c.base_url,
                form_username=c.username,
                form_mention_names=", ".join(c.mention_names),
                errors=[],
            )

        auth_mode = request.form.get("auth_mode", "").strip().lower()
        base_url = request.form.get("base_url", "").strip().rstrip("/")
        raw_names = request.form.get("mention_names", "").strip()
        mention_names = tuple(n.strip() for n in raw_names.split(",") if n.strip())

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        session_cookie = request.form.get("session_cookie", "").strip()
        csrf_cookie = request.form.get("csrf_cookie", "").strip()

        candidate = c.with_updates(
            base_url=base_url,
            auth_mode=auth_mode,
            username=username if auth_mode == "login" else c.username,
            password=password if auth_mode == "login" else c.password,
            session_cookie=session_cookie if auth_mode == "cookie" else c.session_cookie,
            csrf_cookie=csrf_cookie if auth_mode == "cookie" else c.csrf_cookie,
            mention_names=mention_names,
        )
        errors = candidate.validate()
        if errors:
            return render_template(
                "login.html",
                tab="login",
                selected_mode=auth_mode,
                form_base_url=base_url or c.base_url,
                form_username=username,
                form_mention_names=raw_names,
                errors=errors,
            ), 400

        if auth_mode == "login":
            try:
                new_session, new_csrf = login_with_credentials(
                    base_url=candidate.base_url,
                    username=candidate.username,
                    password=candidate.password,
                    timeout=candidate.request_timeout,
                )
            except (AuthenticationError, RiseScraperError) as exc:
                return render_template(
                    "login.html",
                    tab="login",
                    selected_mode=auth_mode,
                    form_base_url=base_url,
                    form_username=username,
                    form_mention_names=raw_names,
                    errors=[str(exc)],
                ), 401
            candidate = candidate.with_updates(
                session_cookie=new_session,
                csrf_cookie=new_csrf,
            )

        candidate.save_to_env()
        apply_new_config(candidate)

        result = sync_service.sync_once()
        if result.success:
            flash(
                f"Signed in and synced {result.fetched_count} notifications "
                f"({result.mention_count} mentions).",
                "success",
            )
        else:
            flash(
                f"Configuration saved, but initial sync reported: {result.error_message}",
                "warning",
            )
        return redirect(url_for("index"))

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        c = current_config()
        if request.method == "GET":
            return render_template("settings.html", tab="settings", errors=[])

        auth_mode = request.form.get("auth_mode", "").strip().lower()
        base_url = request.form.get("base_url", "").strip().rstrip("/")
        raw_names = request.form.get("mention_names", "").strip()
        mention_names = tuple(n.strip() for n in raw_names.split(",") if n.strip())

        errors: list[str] = []
        try:
            poll_interval = int(request.form.get("poll_interval_seconds", str(c.poll_interval_seconds)))
            if poll_interval < 30:
                errors.append("Poll interval must be at least 30 seconds.")
        except ValueError:
            poll_interval = c.poll_interval_seconds
            errors.append("Poll interval must be a valid integer.")

        try:
            max_pages = int(request.form.get("max_pages", str(c.max_pages)))
            if max_pages < 1:
                errors.append("Max historical pages must be at least 1.")
        except ValueError:
            max_pages = c.max_pages
            errors.append("Max historical pages must be a valid integer.")

        try:
            request_timeout = int(request.form.get("request_timeout", str(c.request_timeout)))
            if request_timeout < 5:
                errors.append("Request timeout must be at least 5 seconds.")
        except ValueError:
            request_timeout = c.request_timeout
            errors.append("Request timeout must be a valid integer.")

        username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")
        new_session = request.form.get("session_cookie", "").strip()
        new_csrf = request.form.get("csrf_cookie", "").strip()

        effective_password = new_password if new_password else c.password
        effective_session = new_session if new_session else c.session_cookie
        effective_csrf = new_csrf if new_csrf else c.csrf_cookie

        candidate = c.with_updates(
            base_url=base_url,
            auth_mode=auth_mode,
            username=username if auth_mode == "login" else c.username,
            password=effective_password if auth_mode == "login" else c.password,
            session_cookie=effective_session if auth_mode == "cookie" else c.session_cookie,
            csrf_cookie=effective_csrf if auth_mode == "cookie" else c.csrf_cookie,
            mention_names=mention_names,
            poll_interval_seconds=poll_interval,
            max_pages=max_pages,
            request_timeout=request_timeout,
        )
        errors.extend(candidate.validate())
        if errors:
            return render_template("settings.html", tab="settings", errors=errors), 400

        should_login = (
            auth_mode == "login"
            and (
                bool(new_password)
                or username != c.username
                or c.auth_mode != "login"
                or not candidate.session_cookie
            )
        )
        if should_login:
            try:
                logged_session, logged_csrf = login_with_credentials(
                    base_url=candidate.base_url,
                    username=candidate.username,
                    password=candidate.password,
                    timeout=candidate.request_timeout,
                )
            except (AuthenticationError, RiseScraperError) as exc:
                return render_template("settings.html", tab="settings", errors=[str(exc)]), 401
            candidate = candidate.with_updates(
                session_cookie=logged_session,
                csrf_cookie=logged_csrf,
            )

        candidate.save_to_env()
        apply_new_config(candidate)
        flash("Settings saved to .env and applied.", "success")
        return redirect(url_for("settings"))

    @app.route("/sync", methods=["POST"])
    def trigger_sync():
        c = current_config()
        if not c.is_configured():
            flash("Please configure Login Mode or Cookie Mode first.", "warning")
            return redirect(url_for("login"))

        force_full = request.form.get("full") == "1"
        result = sync_service.sync_once(force_full=force_full)
        if result.success:
            flash(
                f"Synced {result.fetched_count} notifications "
                f"({result.new_count} new, {result.mention_count} mentions).",
                "success",
            )
        else:
            flash(result.error_message or "Synchronization failed.", "error")

        return redirect(
            url_for(
                "index",
                tab=request.form.get("tab", "mentions"),
                q=request.form.get("q", ""),
                sender=request.form.get("sender", ""),
                project=request.form.get("project", ""),
                date=request.form.get("date", ""),
                status=request.form.get("status", "all"),
            )
        )

    @app.route("/notifications/<notification_id>/toggle-viewed", methods=["POST"])
    def toggle_viewed(notification_id: str):
        desired = request.form.get("viewed")
        viewed = desired == "1" if desired is not None else True
        updated = db.mark_viewed(notification_id, viewed=viewed)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": updated, "is_viewed": viewed})
        return redirect(request.referrer or url_for("index"))

    @app.route("/notifications/mark-all-viewed", methods=["POST"])
    def mark_all_viewed():
        tab = request.form.get("tab", "mentions")
        count = db.mark_all_viewed(mentions_only=(tab == "mentions"))
        flash(f"Marked {count} notification(s) as viewed.", "success")
        return redirect(request.referrer or url_for("index", tab=tab))

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify(
            {
                "status": "ok",
                "configured": current_config().is_configured(),
                "auth_mode": current_config().auth_mode or None,
                "stats": db.get_stats(),
                "sync_state": db.get_sync_state(),
            }
        )

    if start_poller:
        sync_service.start_background_polling()

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description="Rise CRM Mention Inbox")
    parser.add_argument(
        "--sync-once",
        action="store_true",
        help="Run a single synchronization and exit without starting the web server.",
    )
    parser.add_argument(
        "--no-poll",
        action="store_true",
        help="Disable automatic background polling when running the web server.",
    )
    args = parser.parse_args()

    cfg = Config.from_env()

    if args.sync_once:
        if not cfg.is_configured():
            for err in cfg.validate():
                print(f"Configuration error: {err}")
            return 1
        db = NotificationDatabase(cfg.db_path)
        service = SyncService(cfg, db)
        result = service.sync_once()
        if result.success:
            print(
                f"Sync complete: fetched={result.fetched_count}, "
                f"new={result.new_count}, updated={result.updated_count}, "
                f"mentions={result.mention_count}, pages={result.pages_fetched}"
            )
            return 0
        print(f"Sync failed (auth_error={result.auth_error}): {result.error_message}")
        return 1

    app = create_app(config=cfg, start_poller=not args.no_poll)
    app.run(host=cfg.flask_host, port=cfg.flask_port, debug=False, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
