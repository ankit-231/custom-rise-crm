"""Mention detection for Rise CRM comment notifications."""

import html
import re
from typing import Sequence

from models import Notification


_WHITESPACE_RE = re.compile(r"\s+")


class MentionDetector:
    """Identifies comment notifications that explicitly mention configured names."""

    def __init__(self, mention_names: Sequence[str]):
        cleaned = [
            _WHITESPACE_RE.sub(" ", name).strip()
            for name in mention_names
            if name and name.strip()
        ]
        # Match longest names first (e.g. "Ankit Khanal" before "Ankit").
        self.mention_names = sorted(set(cleaned), key=len, reverse=True)
        self._patterns = [self._compile_name_pattern(name) for name in self.mention_names]

    @staticmethod
    def _compile_name_pattern(name: str) -> re.Pattern[str]:
        parts = [re.escape(part) for part in name.split()]
        joined = r"\s+".join(parts)
        return re.compile(rf"(?<!\w)@?{joined}(?!\w)", re.IGNORECASE)

    def text_mentions_user(self, text: str) -> bool:
        """Return True if the given text contains any configured mention name."""
        if not text or not self._patterns:
            return False
        normalized = _WHITESPACE_RE.sub(" ", html.unescape(text)).strip()
        return any(pattern.search(normalized) for pattern in self._patterns)

    def is_comment_mention(self, notification: Notification) -> bool:
        """Return True only when the notification is a comment mentioning the user."""
        if notification.notification_type != "comment":
            return False
        if not notification.comment_text:
            return False
        return self.text_mentions_user(notification.comment_text)

    def apply(self, notifications: Sequence[Notification]) -> list[Notification]:
        """Set is_mention on each notification in-place and return the list."""
        for notif in notifications:
            notif.is_mention = self.is_comment_mention(notif)
        return list(notifications)
