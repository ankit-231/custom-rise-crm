# Rise CRM Mention Notification Inbox

> [!WARNING]
> **Deprecation Notice:** The Python + Flask application (`app.py`, `scraper.py`, `sync_service.py`, etc.) is **now deprecated** and no longer maintained. Only the **Chrome Extension** (`chrome-extension/`) is supported.

A Chrome extension that fetches notifications from Rise CRM using your active browser session, extracts comment notifications mentioning your name, and presents a searchable, filterable inbox.

## Chrome Extension (Supported)

A Manifest V3 Chrome extension is included in `chrome-extension/` so you can run the Mention Inbox directly inside Chrome using your active Rise CRM browser session (no cookies or passwords needed). On first sync while signed in, it automatically detects your name from your Rise CRM profile/dashboard and configures mention matching for you (which you can also customize anytime in **Settings**).

### Install in Chrome

1. Make sure you are signed into `https://rise.sajiloworkspace.com` in Chrome.
2. Open `chrome://extensions` in Chrome.
3. Enable **Developer mode** (toggle in the top-right corner).
4. Click **Load unpacked**.
5. Select the `chrome-extension/` folder inside this repository.
6. Pin **Rise CRM Mention Inbox** from the Chrome Extensions (puzzle piece) menu.
7. Click the extension icon to open the **Mention Inbox** (or click **Open Tab** for a full-page view, and **Settings** to customize mention names or polling interval).

> After making any edits to files in `chrome-extension/`, click the **Reload** (circular arrow) icon on the extension card in `chrome://extensions`.

## Observed Rise CRM Endpoints & Pagination

- `GET /index.php/notifications/get_notifications`: Returns JSON (`{"success": true, "notification_list": "<html>..."}`) containing the latest 20 notifications (offset `0`).
- `GET /index.php/notifications/load_more/<offset>`: Returns an HTML fragment containing the next 20 `<a class="list-group-item">` notification items (`load_more/20`, `load_more/40`, ...).
- `get_notifications` and `load_more/20` do **not** overlap under normal ordering (`get_notifications` serves items `0..19`, `load_more/20` serves `20..39`, `load_more/40` serves `40..59`).

---

## Deprecated: Python + Flask App

The local Python + Flask app below is **deprecated** and kept only for historical reference.

### Setup

```bash
uv sync
```

Copy `.env.example` to `.env` and fill in your Rise CRM cookies from an authenticated browser session:

```env
RISE_BASE_URL="https://rise.sajiloworkspace.com"
RISE_SESSION="your_ci_session_cookie"
RISE_CSRF="your_rise_csrf_cookie"
RISE_MENTION_NAMES="Your Name,First"
```

> Never commit `.env` or share session cookies. The app binds to `127.0.0.1` by default and never logs or renders cookie values.

### Usage

Run the local web dashboard (includes automatic 5-minute background polling):

```bash
uv run app.py
```

Then open `http://127.0.0.1:5000` in your browser.

Run a one-time synchronization from the CLI:

```bash
uv run app.py --sync-once
```

Or run `sync_service.py` directly (pass `--full` to fetch up to `RISE_MAX_PAGES`):

```bash
uv run sync_service.py --full
```

### Running Tests

```bash
uv run pytest -v
```

## TODO
- [ ] When a timer is on for more than 1 hour, send a notification that reminds the user that the timer is on. With the ability to mark, don't notify for this timer session.
- [ ] When no timers are on during office hours (allow setting office start time and close time), send a reminder about no timers are on every 20 minutes (configurable). Also, be able to set lunch hours so that we are reminded to clock out and clock in during lunch break.
- [ ] if we haven't clocked in even after 20 minutes of coming to office (calculated by the office start time), send a reminder to clock in. Similarly, send a reminder to clock out after office ends.