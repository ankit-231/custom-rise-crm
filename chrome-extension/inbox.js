let activeTab = "mentions";
let cachedNotifications = {};
let cachedSettings = {
  baseUrl: "https://rise.sajiloworkspace.com",
  mentionNames: [],
};
let cachedSyncState = {};

const els = {
  list: document.getElementById("notification-list"),
  syncMeta: document.getElementById("sync-meta"),
  authBanner: document.getElementById("auth-banner"),
  authMessage: document.getElementById("auth-message"),
  authSigninLink: document.getElementById("auth-signin-link"),
  statusBanner: document.getElementById("status-banner"),
  tabMentions: document.getElementById("tab-mentions"),
  tabAll: document.getElementById("tab-all"),
  badgeMentions: document.getElementById("badge-mentions"),
  badgeUnviewed: document.getElementById("badge-unviewed"),
  badgeAll: document.getElementById("badge-all"),
  btnRefresh: document.getElementById("btn-refresh"),
  btnOpenTab: document.getElementById("btn-open-tab"),
  btnSettings: document.getElementById("btn-settings"),
  btnMarkAll: document.getElementById("btn-mark-all"),
  search: document.getElementById("filter-search"),
  sender: document.getElementById("filter-sender"),
  project: document.getElementById("filter-project"),
  date: document.getElementById("filter-date"),
  status: document.getElementById("filter-status"),
};

function isSafeHttpUrl(url) {
  return typeof url === "string" && (url.startsWith("https://") || url.startsWith("http://"));
}

function renderHighlightedText(container, text, mentionNames) {
  container.textContent = "";
  if (!text) return;
  const regexes = buildMentionRegexes(mentionNames);
  if (regexes.length === 0) {
    container.textContent = text;
    return;
  }

  const combined = new RegExp(
    regexes.map((r) => `(${r.source})`).join("|"),
    "gi"
  );
  let lastIndex = 0;
  for (const match of text.matchAll(combined)) {
    if (match.index > lastIndex) {
      container.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const mark = document.createElement("mark");
    mark.className = "mention-highlight";
    mark.textContent = match[0];
    container.appendChild(mark);
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    container.appendChild(document.createTextNode(text.slice(lastIndex)));
  }
}

function sortNotifications(items) {
  return items.sort((a, b) => {
    const da = a.created_at_iso || a.discovered_at || "";
    const db = b.created_at_iso || b.discovered_at || "";
    if (da !== db) return db.localeCompare(da);
    return Number(b.notification_id) - Number(a.notification_id);
  });
}

function populateSelect(selectEl, values, defaultLabel) {
  const prev = selectEl.value;
  selectEl.textContent = "";
  const opt0 = document.createElement("option");
  opt0.value = "";
  opt0.textContent = defaultLabel;
  selectEl.appendChild(opt0);

  for (const val of values) {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = val;
    if (val === prev) opt.selected = true;
    selectEl.appendChild(opt);
  }
}

function render() {
  const allItems = Object.values(cachedNotifications);
  const mentions = allItems.filter((n) => n.is_mention);
  const unviewedMentions = mentions.filter((n) => !n.is_viewed);

  els.badgeMentions.textContent = String(mentions.length);
  els.badgeAll.textContent = String(allItems.length);
  if (unviewedMentions.length > 0) {
    els.badgeUnviewed.textContent = `${unviewedMentions.length} new`;
    els.badgeUnviewed.classList.remove("hidden");
  } else {
    els.badgeUnviewed.classList.add("hidden");
  }

  if (cachedSyncState.lastSuccessAt) {
    const dt = new Date(cachedSyncState.lastSuccessAt);
    els.syncMeta.textContent = `Last synced: ${dt.toLocaleTimeString()}`;
  } else {
    els.syncMeta.textContent = "Not synced yet";
  }

  if (cachedSyncState.authError) {
    els.authMessage.textContent = cachedSyncState.lastError || "Session expired.";
    els.authSigninLink.href = `${(cachedSettings.baseUrl || "").replace(/\/+$/, "")}/index.php/signin`;
    els.authBanner.classList.remove("hidden");
  } else {
    els.authBanner.classList.add("hidden");
  }

  const configuredNames = normalizeMentionNames(cachedSettings.mentionNames);
  if (configuredNames.length === 0 && !cachedSyncState.authError) {
    els.statusBanner.textContent =
      "Mention names not configured yet. Sign in to Rise CRM and click Refresh to auto-detect, or set them in Settings.";
    els.statusBanner.classList.remove("hidden");
  }

  const baseList = activeTab === "mentions" ? mentions : allItems;
  const senders = [...new Set(baseList.map((n) => n.sender).filter(Boolean))].sort();
  const projects = [...new Set(baseList.map((n) => n.project_name).filter(Boolean))].sort();
  populateSelect(els.sender, senders, "All Senders");
  populateSelect(els.project, projects, "All Projects");

  const q = els.search.value.trim().toLowerCase();
  const senderFilter = els.sender.value;
  const projectFilter = els.project.value;
  const dateFilter = els.date.value.trim().toLowerCase();
  const statusFilter = els.status.value;

  const filtered = sortNotifications(
    baseList.filter((item) => {
      if (q) {
        const hay = `${item.content} ${item.raw_text} ${item.task_name || ""} ${item.sender} ${item.project_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (senderFilter && item.sender !== senderFilter) return false;
      if (projectFilter && item.project_name !== projectFilter) return false;
      if (dateFilter) {
        const dateHay = `${item.created_at} ${item.created_at_iso || ""} ${item.discovered_at || ""}`.toLowerCase();
        if (!dateHay.includes(dateFilter)) return false;
      }
      if (statusFilter === "unread" && item.is_viewed) return false;
      if (statusFilter === "read" && !item.is_viewed) return false;
      return true;
    })
  );

  els.list.textContent = "";
  if (filtered.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent =
      activeTab === "mentions"
        ? "No comment mentions match your filters. Click Refresh to sync."
        : "No notifications match your filters.";
    els.list.appendChild(empty);
    return;
  }

  for (const item of filtered) {
    const card = document.createElement("article");
    card.className = `card ${item.is_viewed ? "card-viewed" : "card-unviewed"}`;

    const header = document.createElement("div");
    header.className = "card-header";

    const senderRow = document.createElement("div");
    senderRow.className = "card-sender-row";

    const senderEl = document.createElement("strong");
    senderEl.textContent = item.sender || "Unknown Sender";
    senderRow.appendChild(senderEl);

    const typePill = document.createElement("span");
    typePill.className = "pill";
    typePill.textContent = item.notification_type;
    senderRow.appendChild(typePill);

    if (!item.is_viewed) {
      const newPill = document.createElement("span");
      newPill.className = "pill pill-new";
      newPill.textContent = "New";
      senderRow.appendChild(newPill);
    }

    const timeEl = document.createElement("span");
    timeEl.className = "timestamp";
    timeEl.textContent = item.created_at || item.discovered_at || "";

    header.appendChild(senderRow);
    header.appendChild(timeEl);
    card.appendChild(header);

    if (item.project_name || item.task_name || item.task_id) {
      const meta = document.createElement("div");
      meta.className = "card-meta";
      if (item.project_name) {
        const p = document.createElement("span");
        p.textContent = `Project: ${item.project_name}`;
        meta.appendChild(p);
      }
      if (item.task_name || item.task_id) {
        const t = document.createElement("span");
        t.textContent = `Task: ${item.task_id ? `#${item.task_id} - ` : ""}${item.task_name || ""}`;
        meta.appendChild(t);
      }
      card.appendChild(meta);
    }

    const body = document.createElement("div");
    body.className = "card-body";
    renderHighlightedText(body, item.content, cachedSettings.mentionNames);
    card.appendChild(body);

    const actions = document.createElement("div");
    actions.className = "card-actions";

    const linkUrl = item.task_url || item.notification_url;
    if (isSafeHttpUrl(linkUrl)) {
      const link = document.createElement("a");
      link.href = linkUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.className = "btn btn-primary btn-sm";
      link.textContent = "Open Task in Rise CRM";
      actions.appendChild(link);
    }

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "btn btn-secondary btn-sm";
    toggleBtn.textContent = item.is_viewed ? "Mark Unviewed" : "Mark Viewed";
    toggleBtn.addEventListener("click", async () => {
      cachedNotifications[item.notification_id] = {
        ...item,
        is_viewed: !item.is_viewed,
      };
      await chrome.storage.local.set({ notifications: cachedNotifications });
      await chrome.runtime.sendMessage({ type: "REFRESH_BADGE" });
      render();
    });
    actions.appendChild(toggleBtn);

    const idSpan = document.createElement("span");
    idSpan.className = "notif-id";
    idSpan.textContent = `#${item.notification_id}`;
    actions.appendChild(idSpan);

    card.appendChild(actions);
    els.list.appendChild(card);
  }
}

async function loadState() {
  const data = await chrome.storage.local.get(["notifications", "settings", "syncState"]);
  cachedNotifications = data.notifications || {};
  if (data.settings) cachedSettings = data.settings;
  cachedSyncState = data.syncState || {};
  render();
}

function showStatus(msg) {
  els.statusBanner.textContent = msg;
  els.statusBanner.classList.remove("hidden");
  setTimeout(() => els.statusBanner.classList.add("hidden"), 4000);
}

els.tabMentions.addEventListener("click", () => {
  activeTab = "mentions";
  els.tabMentions.classList.add("active");
  els.tabAll.classList.remove("active");
  render();
});

els.tabAll.addEventListener("click", () => {
  activeTab = "all";
  els.tabAll.classList.add("active");
  els.tabMentions.classList.remove("active");
  render();
});

els.btnRefresh.addEventListener("click", async () => {
  els.btnRefresh.disabled = true;
  els.btnRefresh.textContent = "Syncing...";
  const res = await chrome.runtime.sendMessage({ type: "SYNC_NOW" });
  await loadState();
  els.btnRefresh.disabled = false;
  els.btnRefresh.textContent = "Refresh";
  if (res?.success) {
    showStatus(`Synced ${res.fetchedCount} notifications (${res.newMentions} new mentions).`);
  }
});

els.btnOpenTab.addEventListener("click", () => {
  chrome.tabs.create({ url: chrome.runtime.getURL("inbox.html") });
});

els.btnSettings.addEventListener("click", () => {
  chrome.runtime.openOptionsPage();
});

els.btnMarkAll.addEventListener("click", async () => {
  for (const [id, item] of Object.entries(cachedNotifications)) {
    if (activeTab === "all" || item.is_mention) {
      cachedNotifications[id] = { ...item, is_viewed: true };
    }
  }
  await chrome.storage.local.set({ notifications: cachedNotifications });
  await chrome.runtime.sendMessage({ type: "REFRESH_BADGE" });
  render();
});

[els.search, els.sender, els.project, els.date, els.status].forEach((el) => {
  el.addEventListener("input", render);
  el.addEventListener("change", render);
});

chrome.storage.onChanged.addListener(() => {
  loadState();
});

loadState();
