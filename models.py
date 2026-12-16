"""Data models for Rise CRM notifications and sync status."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class Notification:
    """Structured representation of a single Rise CRM notification."""

    notification_id: str
    notification_type: str
    is_mention: bool
    is_read: bool
    sender: str
    content: str
    created_at: str
    project_name: Optional[str] = None
    task_name: Optional[str] = None
    task_id: Optional[str] = None
    task_url: Optional[str] = None
    notification_url: Optional[str] = None
    raw_text: str = ""
    raw_html: str = ""
    comment_text: str = ""
    created_at_iso: Optional[str] = None
    discovered_at: Optional[str] = None
    is_viewed: bool = False


@dataclass
class SyncResult:
    """Outcome of a single synchronization run."""

    success: bool
    fetched_count: int = 0
    new_count: int = 0
    updated_count: int = 0
    mention_count: int = 0
    pages_fetched: int = 0
    error_message: Optional[str] = None
    auth_error: bool = False
    synced_at: Optional[str] = None
