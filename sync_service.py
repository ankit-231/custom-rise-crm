"""Synchronization service with pagination, deduplication, and background polling."""

import argparse
from datetime import datetime, timezone
import logging
import threading
from typing import Optional

from config import Config
from database import NotificationDatabase
from mention_detector import MentionDetector
from models import SyncResult
from parser import parse_notifications
from scraper import AuthenticationError, RiseNotificationScraper, RiseScraperError


logger = logging.getLogger(__name__)
PAGE_SIZE = 20


class SyncService:
    """Coordinates fetching, parsing, mention detection, and SQLite storage."""

    def __init__(
        self,
        config: Config,
        db: NotificationDatabase,
        scraper: Optional[RiseNotificationScraper] = None,
        detector: Optional[MentionDetector] = None,
    ):
        self.config = config
        self.db = db
        self.scraper = scraper or RiseNotificationScraper(config)
        self.detector = detector or MentionDetector(config.mention_names)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def is_syncing(self) -> bool:
        return self._lock.locked()

    def update_config(self, config: Config) -> None:
        """Reload configuration across scraper and mention detector."""
        self.config = config
        self.scraper.update_config(config)
        self.detector = MentionDetector(config.mention_names)

    def sync_once(self, force_full: bool = False) -> SyncResult:
        """Run one synchronization pass without overlapping concurrent runs."""
        if not self._lock.acquire(blocking=False):
            return SyncResult(
                success=False,
                error_message="Synchronization is already in progress.",
                synced_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )

        synced_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        total_fetched = 0
        total_new = 0
        total_updated = 0
        total_mentions = 0
        pages_fetched = 0

        try:
            for page_idx in range(self.config.max_pages):
                offset = page_idx * PAGE_SIZE
                if page_idx == 0:
                    raw = self.scraper.fetch_get_notifications()
                else:
                    raw = self.scraper.fetch_load_more(offset)

                pages_fetched += 1
                items = parse_notifications(raw, base_url=self.config.base_url)
                if not items:
                    break

                self.detector.apply(items)
                existing_ids = self.db.get_existing_ids([n.notification_id for n in items])
                all_known = len(existing_ids) == len(items)

                new_count, updated_count = self.db.upsert_notifications(items)
                total_fetched += len(items)
                total_new += new_count
                total_updated += updated_count
                total_mentions += sum(1 for n in items if n.is_mention)

                # Stop early on incremental sync once an entire page is already stored.
                if not force_full and all_known:
                    break
                if len(items) < PAGE_SIZE:
                    break

            # If Login Mode refreshed session cookies during sync, persist them.
            if isinstance(self.scraper.config, Config) and self.scraper.config != self.config:
                self.config = self.scraper.config
                self.config.save_to_env()

            result = SyncResult(
                success=True,
                fetched_count=total_fetched,
                new_count=total_new,
                updated_count=total_updated,
                mention_count=total_mentions,
                pages_fetched=pages_fetched,
                synced_at=synced_at,
            )
            self.db.record_sync_result(result)
            return result

        except AuthenticationError as exc:
            result = SyncResult(
                success=False,
                fetched_count=total_fetched,
                new_count=total_new,
                updated_count=total_updated,
                mention_count=total_mentions,
                pages_fetched=pages_fetched,
                error_message=str(exc),
                auth_error=True,
                synced_at=synced_at,
            )
            self.db.record_sync_result(result)
            return result
        except RiseScraperError as exc:
            result = SyncResult(
                success=False,
                fetched_count=total_fetched,
                new_count=total_new,
                updated_count=total_updated,
                mention_count=total_mentions,
                pages_fetched=pages_fetched,
                error_message=str(exc),
                auth_error=False,
                synced_at=synced_at,
            )
            self.db.record_sync_result(result)
            return result
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("Unexpected error during sync")
            result = SyncResult(
                success=False,
                error_message=f"Unexpected sync error: {exc}",
                synced_at=synced_at,
            )
            self.db.record_sync_result(result)
            return result
        finally:
            self._lock.release()

    def start_background_polling(self) -> None:
        """Start periodic background polling if not already running."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            name="rise-sync-poller",
            daemon=True,
        )
        self._thread.start()

    def stop_background_polling(self) -> None:
        """Signal the background polling thread to stop."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def _poll_loop(self) -> None:
        # Run an initial sync immediately, then wait poll_interval_seconds between runs.
        while not self._stop_event.is_set():
            self.sync_once()
            if self._stop_event.wait(timeout=self.config.poll_interval_seconds):
                break


def main() -> int:
    """CLI entry point for running a one-time synchronization."""
    parser = argparse.ArgumentParser(description="Sync Rise CRM notifications once.")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Fetch up to RISE_MAX_PAGES even if all items on a page are already stored.",
    )
    args = parser.parse_args()

    config = Config.from_env()
    db = NotificationDatabase(config.db_path)
    service = SyncService(config, db)
    result = service.sync_once(force_full=args.full)

    if result.success:
        print(
            f"Sync complete: fetched={result.fetched_count}, "
            f"new={result.new_count}, updated={result.updated_count}, "
            f"mentions={result.mention_count}, pages={result.pages_fetched}"
        )
        return 0
    print(f"Sync failed (auth_error={result.auth_error}): {result.error_message}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
