"""HTTP client for fetching Rise CRM notifications and authenticating sessions."""

from typing import Optional
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
import requests

from config import Config


class RiseScraperError(Exception):
    """Base error for Rise CRM scraping failures."""


class AuthenticationError(RiseScraperError):
    """Raised when session cookies are missing, expired, or rejected."""


_LOGIN_INDICATORS = (
    'name="password"',
    "name='password'",
    "index.php/signin",
    "signin-form",
    "login-box",
    "forgot_password",
)


def looks_like_login_page(body: str, final_url: str = "") -> bool:
    """Detect whether an HTTP response is a Rise CRM login/signin page."""
    if final_url and "signin" in final_url.lower():
        return True
    lowered = (body or "").lower()
    if not lowered:
        return False
    if 'name="password"' in lowered or "name='password'" in lowered:
        return True
    if "<title>" in lowered and "sign in" in lowered and "list-group-item" not in lowered:
        return True
    return any(ind in lowered for ind in _LOGIN_INDICATORS) and "list-group-item" not in lowered


def _extract_cookie(session: requests.Session, name: str) -> str:
    """Return the latest non-empty cookie value with the given name."""
    value = ""
    for cookie in session.cookies:
        if cookie.name == name and cookie.value:
            value = cookie.value
    return value


def login_with_credentials(
    base_url: str,
    username: str,
    password: str,
    timeout: int = 15,
    session: Optional[requests.Session] = None,
) -> tuple[str, str]:
    """Sign in to Rise CRM with username/password and return (ci_session, rise_csrf_cookie)."""
    if not username or not password:
        raise AuthenticationError("Username and password are required for Login Mode.")

    clean_base = base_url.rstrip("/")
    signin_url = f"{clean_base}/index.php/signin"
    sess = session or requests.Session()
    sess.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
    )

    try:
        signin_resp = sess.get(signin_url, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        raise RiseScraperError(f"Network error contacting Rise CRM login page: {exc}") from exc

    if signin_resp.status_code >= 400:
        raise RiseScraperError(
            f"Unexpected HTTP {signin_resp.status_code} loading Rise CRM sign-in page."
        )

    soup = BeautifulSoup(signin_resp.text, "html.parser")
    form = None
    for candidate in soup.find_all("form"):
        if candidate.find("input", {"type": "password"}):
            form = candidate
            break

    payload: dict[str, str] = {}
    action_url = f"{clean_base}/index.php/signin/authenticate"
    user_field = "email"
    pass_field = "password"

    if form is not None:
        raw_action = (form.get("action") or "").strip()
        if raw_action:
            action_url = urljoin(clean_base + "/", raw_action)
        for inp in form.find_all("input"):
            name = (inp.get("name") or "").strip()
            if not name:
                continue
            itype = (inp.get("type") or "text").lower()
            if itype == "hidden":
                payload[name] = inp.get("value") or ""
            elif itype == "password":
                pass_field = name
            elif itype in ("email", "text") and name in ("email", "username", "login"):
                user_field = name

    payload[user_field] = username
    payload[pass_field] = password

    try:
        auth_resp = sess.post(
            action_url,
            data=payload,
            headers={"Referer": signin_url, "Origin": clean_base},
            timeout=timeout,
            allow_redirects=True,
        )
    except requests.RequestException as exc:
        raise RiseScraperError(f"Network error during Rise CRM sign-in: {exc}") from exc

    if auth_resp.status_code in (401, 403):
        raise AuthenticationError("Invalid Rise CRM credentials.")

    if looks_like_login_page(auth_resp.text, final_url=str(auth_resp.url)):
        err_soup = BeautifulSoup(auth_resp.text, "html.parser")
        alert = err_soup.select_one(".alert-danger, .alert-error")
        detail = alert.get_text(" ", strip=True) if alert else "Invalid username or password."
        raise AuthenticationError(detail)

    ci_session = _extract_cookie(sess, "ci_session")
    csrf_cookie = _extract_cookie(sess, "rise_csrf_cookie")
    if not ci_session:
        raise AuthenticationError("Sign-in succeeded but no ci_session cookie was issued.")

    return ci_session, csrf_cookie


class RiseNotificationScraper:
    """Fetches notification pages from Rise CRM with a configured requests.Session."""

    def __init__(self, config: Config, session: Optional[requests.Session] = None):
        self.config = config
        self._custom_session = session is not None
        self.session = session or self._build_session(config)

    def update_config(self, config: Config) -> None:
        """Apply updated Config and rebuild session cookies if not using a mock session."""
        self.config = config
        if not self._custom_session:
            self.session = self._build_session(config)

    @staticmethod
    def _build_session(config: Config) -> requests.Session:
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/html, */*; q=0.8",
                "Referer": f"{config.base_url}/index.php/dashboard",
            }
        )
        domain = urlparse(config.base_url).hostname or ""
        if config.session_cookie:
            session.cookies.set("ci_session", config.session_cookie, domain=domain)
        if config.csrf_cookie:
            session.cookies.set("rise_csrf_cookie", config.csrf_cookie, domain=domain)
        return session

    def authenticate_with_credentials(self) -> tuple[str, str]:
        """Log in using configured username/password and update the active session."""
        ci_session, csrf_cookie = login_with_credentials(
            base_url=self.config.base_url,
            username=self.config.username,
            password=self.config.password,
            timeout=self.config.request_timeout,
        )
        self.config = self.config.with_updates(
            session_cookie=ci_session,
            csrf_cookie=csrf_cookie,
        )
        if not self._custom_session:
            self.session = self._build_session(self.config)
        return ci_session, csrf_cookie

    def _get(self, path: str, allow_relogin: bool = True) -> str:
        if not self.config.session_cookie:
            if (
                allow_relogin
                and self.config.auth_mode == "login"
                and self.config.username
                and self.config.password
            ):
                self.authenticate_with_credentials()
            else:
                raise AuthenticationError(
                    "RISE_SESSION is not set. Configure Login Mode or Cookie Mode in Settings."
                )

        url = f"{self.config.base_url}{path}"
        try:
            response = self.session.get(
                url,
                timeout=self.config.request_timeout,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise RiseScraperError(f"Network error contacting Rise CRM: {exc}") from exc

        auth_failed = False
        error_msg = ""

        if response.status_code in (401, 403):
            auth_failed = True
            error_msg = f"Authentication failed (HTTP {response.status_code})."
        elif response.status_code in (301, 302, 303, 307, 308):
            auth_failed = True
            location = response.headers.get("Location", "")
            error_msg = f"Session expired or redirected to login ({location or response.status_code})."
        elif response.status_code == 200 and looks_like_login_page(
            response.text, final_url=str(response.url)
        ):
            auth_failed = True
            error_msg = "Rise CRM returned a login page. Your session has expired."

        if auth_failed:
            if (
                allow_relogin
                and self.config.auth_mode == "login"
                and self.config.username
                and self.config.password
            ):
                self.authenticate_with_credentials()
                return self._get(path, allow_relogin=False)
            raise AuthenticationError(error_msg)

        if response.status_code != 200:
            raise RiseScraperError(
                f"Unexpected HTTP {response.status_code} from {path}."
            )

        return response.text

    def fetch_get_notifications(self) -> str:
        """Fetch the initial notification popup payload (first 20 notifications)."""
        return self._get("/index.php/notifications/get_notifications")

    def fetch_load_more(self, offset: int) -> str:
        """Fetch a paginated notification batch starting at the given offset."""
        if offset < 0:
            raise ValueError("offset must be non-negative")
        return self._get(f"/index.php/notifications/load_more/{offset}")
