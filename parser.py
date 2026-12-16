"""HTML and JSON response parser for Rise CRM notifications."""

from datetime import datetime, timedelta
import html
import json
import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from models import Notification


_WHITESPACE_RE = re.compile(r"\s+")
_TASK_RE = re.compile(r"^Task:\s*(?:#(\d+)\s*-\s*)?(.*)$", re.IGNORECASE)
_PROJECT_RE = re.compile(r"^Project:\s*(.*)$", re.IGNORECASE)
_COMMENT_RE = re.compile(r"^Comment:\s*(.*)$", re.IGNORECASE | re.DOTALL)
_TIME_AT_RE = re.compile(
    r"^(Today|Yesterday)\s+at\s+(\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm))$",
    re.IGNORECASE,
)


def collapse_whitespace(text: str) -> str:
    """Decode HTML entities and collapse runs of whitespace into single spaces."""
    if not text:
        return ""
    unescaped = html.unescape(text)
    return _WHITESPACE_RE.sub(" ", unescaped).strip()


def normalize_url(url: Optional[str], base_url: str) -> Optional[str]:
    """Convert a relative URL to an absolute http(s) URL, rejecting unsafe schemes."""
    if not url:
        return None
    cleaned = url.strip()
    if not cleaned or cleaned == "#":
        return None
    joined = urljoin(base_url.rstrip("/") + "/", cleaned)
    parsed = urlparse(joined)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return joined


def parse_rise_timestamp(
    created_at: str, reference_now: Optional[datetime] = None
) -> Optional[str]:
    """Best-effort conversion of Rise relative/absolute timestamps to ISO-8601."""
    if not created_at:
        return None
    now = reference_now or datetime.now()
    text = collapse_whitespace(created_at)

    match = _TIME_AT_RE.match(text)
    if match:
        day_word, time_part = match.group(1).lower(), match.group(2).upper()
        base_date = now.date() if day_word == "today" else (now - timedelta(days=1)).date()
        for fmt in ("%I:%M:%S %p", "%I:%M %p"):
            try:
                parsed_time = datetime.strptime(time_part, fmt).time()
                return datetime.combine(base_date, parsed_time).isoformat(timespec="seconds")
            except ValueError:
                continue

    for fmt in (
        "%Y-%m-%d %I:%M:%S %p",
        "%Y-%m-%d %I:%M %p",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d at %I:%M:%S %p",
        "%d/%m/%Y at %I:%M:%S %p",
        "%m/%d/%Y at %I:%M:%S %p",
        "%d-%m-%Y %H:%M:%S",
    ):
        try:
            return datetime.strptime(text, fmt).isoformat(timespec="seconds")
        except ValueError:
            continue

    return None


def classify_notification_type(action_text: str, has_comment: bool) -> str:
    """Classify a Rise CRM notification action phrase into a normalized type."""
    lowered = action_text.lower()
    if has_comment or "commented" in lowered:
        return "comment"
    if "assigned" in lowered:
        return "assigned"
    if "finished" in lowered or "completed" in lowered:
        return "finished"
    if "updated" in lowered:
        return "updated"
    if "created" in lowered or "added" in lowered:
        return "created"
    return "other"


def extract_notification_html(response_text: str) -> str:
    """Extract HTML from either a get_notifications JSON payload or load_more HTML."""
    stripped = (response_text or "").strip()
    if not stripped:
        return ""
    if stripped.startswith("{"):
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            return stripped
        if isinstance(payload, dict):
            return str(payload.get("notification_list") or "")
    return stripped


def _extract_leading_text(container: Tag) -> str:
    """Extract text directly inside container before child block elements."""
    parts: list[str] = []
    for child in container.children:
        if isinstance(child, Tag) and child.name in ("div", "ul", "ol", "p"):
            break
        text = child.get_text(" ", strip=True) if isinstance(child, Tag) else str(child)
        if text and text.strip():
            parts.append(text.strip())
    return collapse_whitespace(" ".join(parts))


def parse_notification_element(
    element: Tag,
    base_url: str,
    reference_now: Optional[datetime] = None,
) -> Optional[Notification]:
    """Parse a single <a class='list-group-item'> element into a Notification."""
    notification_id = (element.get("data-notification-id") or "").strip()
    if not notification_id:
        return None

    classes = element.get("class") or []
    is_read = "unread-notification" not in classes

    sender_el = element.select_one(".w100p .mb5 strong")
    sender = collapse_whitespace(sender_el.get_text(" ", strip=True)) if sender_el else ""

    time_el = element.select_one(".w100p .mb5 .text-off small")
    created_at = collapse_whitespace(time_el.get_text(" ", strip=True)) if time_el else ""
    created_at_iso = parse_rise_timestamp(created_at, reference_now=reference_now)

    post_id = (element.get("data-post-id") or "").strip() or None
    action_url = normalize_url(element.get("data-action-url"), base_url)
    href_url = normalize_url(element.get("href"), base_url)

    task_url: Optional[str] = None
    notification_url: Optional[str] = None
    if action_url and post_id:
        task_url = normalize_url(f"{action_url.rstrip('/')}/{post_id}", base_url)
        notification_url = task_url
    elif action_url:
        notification_url = action_url
    elif href_url:
        notification_url = href_url

    body_el = element.select_one(".w100p .m0.text-break")
    if not body_el:
        return Notification(
            notification_id=notification_id,
            notification_type="other",
            is_mention=False,
            is_read=is_read,
            sender=sender,
            content="",
            created_at=created_at,
            created_at_iso=created_at_iso,
            task_id=post_id,
            task_url=task_url,
            notification_url=notification_url,
            raw_text="",
            raw_html=str(element),
        )

    action_text = _extract_leading_text(body_el)
    task_id = post_id
    task_name: Optional[str] = None
    project_name: Optional[str] = None
    comment_text = ""

    for child_div in body_el.find_all("div", recursive=False):
        div_text = collapse_whitespace(child_div.get_text(" ", strip=True))
        if not div_text:
            continue
        task_match = _TASK_RE.match(div_text)
        if task_match:
            if task_match.group(1) and not task_id:
                task_id = task_match.group(1)
            task_name = task_match.group(2).strip() or None
            continue

        project_match = _PROJECT_RE.match(div_text)
        if project_match:
            project_name = project_match.group(1).strip() or None
            continue

        comment_match = _COMMENT_RE.match(div_text)
        if comment_match:
            comment_text = comment_match.group(1).strip()
            continue

    raw_text = collapse_whitespace(body_el.get_text(" ", strip=True))
    notification_type = classify_notification_type(action_text, has_comment=bool(comment_text))
    content = comment_text if comment_text else raw_text

    return Notification(
        notification_id=notification_id,
        notification_type=notification_type,
        is_mention=False,
        is_read=is_read,
        sender=sender,
        content=content,
        created_at=created_at,
        project_name=project_name,
        task_name=task_name,
        task_id=task_id,
        task_url=task_url,
        notification_url=notification_url,
        raw_text=raw_text,
        raw_html=str(body_el),
        comment_text=comment_text,
        created_at_iso=created_at_iso,
    )


def parse_notifications(
    response_text: str,
    base_url: str,
    reference_now: Optional[datetime] = None,
) -> list[Notification]:
    """Parse all notification items from a Rise CRM response."""
    html_fragment = extract_notification_html(response_text)
    if not html_fragment:
        return []

    soup = BeautifulSoup(html_fragment, "html.parser")
    results: list[Notification] = []
    for item in soup.select("a.list-group-item"):
        parsed = parse_notification_element(item, base_url=base_url, reference_now=reference_now)
        if parsed is not None:
            results.append(parsed)
    return results
