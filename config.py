"""Application configuration loaded from environment variables and .env."""

from dataclasses import dataclass, replace
import os
from urllib.parse import urlparse
from dotenv import load_dotenv


VALID_AUTH_MODES = ("login", "cookie")


def _format_env_value(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


@dataclass(frozen=True)
class Config:
    """Runtime configuration for the Rise CRM mention inbox."""

    base_url: str
    auth_mode: str
    username: str
    password: str
    session_cookie: str
    csrf_cookie: str
    mention_names: tuple[str, ...]
    poll_interval_seconds: int
    max_pages: int
    request_timeout: int
    db_path: str
    flask_host: str
    flask_port: int
    env_file: str = ".env"

    @classmethod
    def from_env(cls, env_file: str | None = ".env") -> "Config":
        """Load configuration from environment variables (and optional .env file)."""
        if env_file and os.path.exists(env_file):
            load_dotenv(env_file, override=True)

        base_url = os.getenv("RISE_BASE_URL", "https://rise.sajiloworkspace.com").rstrip("/")
        session_cookie = os.getenv("RISE_SESSION", "").strip()
        csrf_cookie = os.getenv("RISE_CSRF", "").strip()
        username = os.getenv("RISE_USERNAME", "").strip()
        password = os.getenv("RISE_PASSWORD", "")

        auth_mode = os.getenv("RISE_AUTH_MODE", "").strip().lower()
        if not auth_mode and session_cookie:
            auth_mode = "cookie"

        raw_names = os.getenv("RISE_MENTION_NAMES", "Ankit Khanal,Ankit")
        mention_names = tuple(
            name.strip() for name in raw_names.split(",") if name.strip()
        )

        poll_interval = max(30, int(os.getenv("RISE_POLL_INTERVAL_SECONDS", "300")))
        max_pages = max(1, int(os.getenv("RISE_MAX_PAGES", "10")))
        request_timeout = max(5, int(os.getenv("RISE_REQUEST_TIMEOUT", "15")))
        db_path = os.getenv("RISE_DB_PATH", "rise_notifications.db")
        flask_host = os.getenv("FLASK_HOST", "127.0.0.1")
        flask_port = int(os.getenv("FLASK_PORT", "5000"))

        return cls(
            base_url=base_url,
            auth_mode=auth_mode,
            username=username,
            password=password,
            session_cookie=session_cookie,
            csrf_cookie=csrf_cookie,
            mention_names=mention_names,
            poll_interval_seconds=poll_interval,
            max_pages=max_pages,
            request_timeout=request_timeout,
            db_path=db_path,
            flask_host=flask_host,
            flask_port=flask_port,
            env_file=env_file or ".env",
        )

    def validate(self) -> list[str]:
        """Return a list of missing or invalid required configuration fields."""
        errors: list[str] = []
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            errors.append("Rise CRM Base URL must be a valid http:// or https:// URL.")

        if not self.mention_names:
            errors.append("At least one mention name is required (e.g. Ankit Khanal, Ankit).")

        if self.auth_mode not in VALID_AUTH_MODES:
            errors.append("Choose an authentication mode: Login Mode or Cookie Mode.")
            return errors

        if self.auth_mode == "login":
            if not self.username:
                errors.append("Username / Email is required in Login Mode.")
            if not self.password:
                errors.append("Password is required in Login Mode.")
        elif self.auth_mode == "cookie":
            if not self.session_cookie:
                errors.append("ci_session cookie (RISE_SESSION) is required in Cookie Mode.")

        return errors

    def is_configured(self) -> bool:
        """Return True when all required fields for the selected mode are present."""
        return len(self.validate()) == 0

    def with_updates(self, **kwargs) -> "Config":
        """Return a new Config instance with updated fields."""
        return replace(self, **kwargs)

    def save_to_env(self, env_file: str | None = None) -> None:
        """Persist current configuration to the .env file with restrictive permissions."""
        target = env_file or self.env_file or ".env"
        lines = [
            f"RISE_BASE_URL={_format_env_value(self.base_url)}",
            f"RISE_AUTH_MODE={_format_env_value(self.auth_mode)}",
            f"RISE_USERNAME={_format_env_value(self.username)}",
            f"RISE_PASSWORD={_format_env_value(self.password)}",
            f"RISE_SESSION={_format_env_value(self.session_cookie)}",
            f"RISE_CSRF={_format_env_value(self.csrf_cookie)}",
            f"RISE_MENTION_NAMES={_format_env_value(', '.join(self.mention_names))}",
            f"RISE_POLL_INTERVAL_SECONDS={_format_env_value(str(self.poll_interval_seconds))}",
            f"RISE_MAX_PAGES={_format_env_value(str(self.max_pages))}",
            f"RISE_REQUEST_TIMEOUT={_format_env_value(str(self.request_timeout))}",
            f"RISE_DB_PATH={_format_env_value(self.db_path)}",
            f"FLASK_HOST={_format_env_value(self.flask_host)}",
            f"FLASK_PORT={_format_env_value(str(self.flask_port))}",
        ]
        with open(target, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
