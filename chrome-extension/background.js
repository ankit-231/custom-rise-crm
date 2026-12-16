importScripts("mention.js");

const DEFAULT_SETTINGS = {
  baseUrl: "https://rise.sajiloworkspace.com",
  mentionNames: ["Ankit Khanal", "Ankit"],
  pollIntervalMinutes: 5,
  maxPages: 5,
  desktopNotifications: true,
};

const ALARM_NAME = "rise-mention-sync";
const PAGE_SIZE = 20;
let isSyncing = false;

async function getSettings() {
  const { settings } = await chrome.storage.local.get("settings");
  return { ...DEFAULT_SETTINGS, ...(settings || {}) };
}

async function ensureAlarm() {
  const settings = await getSettings();
  const periodInMinutes = Math.max(1, Number(settings.pollIntervalMinutes) || 5);
  await chrome.alarms.clear(ALARM_NAME);
  chrome.alarms.create(ALARM_NAME, { periodInMinutes });
}

async function ensureOffscreenDocument() {
  const existing = await chrome.runtime.getContexts({
    contextTypes: ["OFFSCREEN_DOCUMENT"],
    documentUrls: [chrome.runtime.getURL("offscreen.html")],
  });
  if (existing.length > 0) return;

  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["DOM_PARSER"],
    justification: "Parse Rise CRM notification HTML fragments cleanly.",
  });
}

async function parseViaOffscreen(body, baseUrl, finalUrl) {
  await ensureOffscreenDocument();
  return chrome.runtime.sendMessage({
    type: "PARSE_NOTIFICATIONS",
    body,
    baseUrl,
    finalUrl,
  });
}

async function fetchEndpoint(baseUrl, path) {
  const url = `${baseUrl.replace(/\/+$/, "")}${path}`;
  const resp = await fetch(url, {
    method: "GET",
    credentials: "include",
    headers: {
      "X-Requested-With": "XMLHttpRequest",
      "Accept": "application/json, text/html, */*; q=0.8",
    },
    redirect: "follow",
  });

  if (resp.status === 401 || resp.status === 403) {
    const err = new Error(`Authentication failed (HTTP ${resp.status}). Sign in to Rise CRM.`);
    err.authError = true;
    throw err;
  }

  if (resp.url && resp.url.toLowerCase().includes("signin")) {
    const err = new Error("Session expired. Sign in to Rise CRM in Chrome.");
    err.authError = true;
    throw err;
  }

  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status} fetching ${path}`);
  }

  const body = await resp.text();
  return { body, finalUrl: resp.url || url };
}

async function updateBadge(notificationsMap) {
  const unviewedMentions = Object.values(notificationsMap).filter(
    (n) => n.is_mention && !n.is_viewed
  ).length;
  await chrome.action.setBadgeText({
    text: unviewedMentions > 0 ? String(unviewedMentions) : "",
  });
  await chrome.action.setBadgeBackgroundColor({ color: "#2563eb" });
}

async function syncNotifications(forceFull = false) {
  if (isSyncing) {
    return { success: false, error: "Synchronization already in progress." };
  }
  isSyncing = true;
  const nowIso = new Date().toISOString();

  try {
    const settings = await getSettings();
    const { notifications: existingMap = {} } = await chrome.storage.local.get("notifications");
    const updatedMap = { ...existingMap };

    let fetchedCount = 0;
    let newMentions = [];
    const maxPages = Math.max(1, Number(settings.maxPages) || 5);

    for (let pageIdx = 0; pageIdx < maxPages; pageIdx++) {
      const path =
        pageIdx === 0
          ? "/index.php/notifications/get_notifications"
          : `/index.php/notifications/load_more/${pageIdx * PAGE_SIZE}`;

      const { body, finalUrl } = await fetchEndpoint(settings.baseUrl, path);
      const parsed = await parseViaOffscreen(body, settings.baseUrl, finalUrl);

      if (parsed.isLogin) {
        const err = new Error("Rise CRM returned a login page. Please sign in to Rise CRM in Chrome.");
        err.authError = true;
        throw err;
      }

      const items = parsed.items || [];
      if (items.length === 0) break;

      let allKnown = true;
      for (const item of items) {
        const prev = updatedMap[item.notification_id];
        if (!prev) allKnown = false;

        const isMention = isCommentMention(item, settings.mentionNames);
        const merged = {
          ...item,
          is_mention: isMention,
          is_viewed: prev ? Boolean(prev.is_viewed) : false,
          discovered_at: prev ? prev.discovered_at : nowIso,
          updated_at: nowIso,
        };
        updatedMap[item.notification_id] = merged;

        if (!prev && isMention) {
          newMentions.push(merged);
        }
      }

      fetchedCount += items.length;
      if (!forceFull && allKnown) break;
      if (items.length < PAGE_SIZE) break;
    }

    const syncState = {
      lastSyncAt: nowIso,
      lastSuccessAt: nowIso,
      lastError: null,
      authError: false,
      lastFetchedCount: fetchedCount,
    };

    await chrome.storage.local.set({ notifications: updatedMap, syncState });
    await updateBadge(updatedMap);

    if (settings.desktopNotifications && newMentions.length > 0) {
      const first = newMentions[0];
      const title =
        newMentions.length === 1
          ? `Mentioned by ${first.sender || "Rise CRM"}`
          : `${newMentions.length} new Rise CRM mentions`;
      const message =
        newMentions.length === 1
          ? first.content.slice(0, 140)
          : `Latest from ${first.sender}: ${first.content.slice(0, 100)}`;

      chrome.notifications.create(`rise-mention-${Date.now()}`, {
        type: "basic",
        iconUrl:
          "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        title,
        message,
      });
    }

    return { success: true, fetchedCount, newMentions: newMentions.length };
  } catch (err) {
    const { syncState: prevSync = {}, notifications = {} } = await chrome.storage.local.get([
      "syncState",
      "notifications",
    ]);
    await chrome.storage.local.set({
      syncState: {
        ...prevSync,
        lastSyncAt: nowIso,
        lastError: err.message || "Sync failed.",
        authError: Boolean(err.authError),
      },
    });
    await updateBadge(notifications);
    return { success: false, error: err.message, authError: Boolean(err.authError) };
  } finally {
    isSyncing = false;
  }
}

chrome.runtime.onInstalled.addListener(async () => {
  const { settings } = await chrome.storage.local.get("settings");
  if (!settings) {
    await chrome.storage.local.set({ settings: DEFAULT_SETTINGS });
  }
  await ensureAlarm();
  syncNotifications();
});

chrome.runtime.onStartup.addListener(async () => {
  await ensureAlarm();
  syncNotifications();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    syncNotifications();
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "SYNC_NOW") {
    syncNotifications(Boolean(message.forceFull)).then(sendResponse);
    return true;
  }
  if (message?.type === "SETTINGS_UPDATED") {
    ensureAlarm().then(() => {
      syncNotifications().then(sendResponse);
    });
    return true;
  }
  if (message?.type === "REFRESH_BADGE") {
    chrome.storage.local.get("notifications").then(({ notifications = {} }) => {
      updateBadge(notifications).then(() => sendResponse({ ok: true }));
    });
    return true;
  }
});
