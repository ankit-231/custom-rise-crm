const DEFAULTS = {
  baseUrl: "https://rise.sajiloworkspace.com",
  mentionNames: [],
  pollIntervalMinutes: 5,
  maxPages: 5,
  desktopNotifications: true,
};

const form = document.getElementById("options-form");
const baseUrlEl = document.getElementById("baseUrl");
const mentionNamesEl = document.getElementById("mentionNames");
const pollEl = document.getElementById("pollIntervalMinutes");
const maxPagesEl = document.getElementById("maxPages");
const desktopEl = document.getElementById("desktopNotifications");
const detectBtnEl = document.getElementById("btn-detect-name");
const saveStatusEl = document.getElementById("save-status");
const errorBoxEl = document.getElementById("error-box");

async function detectMentionNames(silent = false) {
  errorBoxEl.classList.add("hidden");
  if (!silent) {
    saveStatusEl.classList.add("hidden");
    detectBtnEl.disabled = true;
    detectBtnEl.textContent = "Detecting...";
  }
  try {
    const baseUrl = baseUrlEl.value.trim().replace(/\/+$/, "");
    const res = await chrome.runtime.sendMessage({ type: "DETECT_USER_NAME", baseUrl });
    if (res?.success && Array.isArray(res.mentionNames) && res.mentionNames.length > 0) {
      mentionNamesEl.value = res.mentionNames.join(", ");
      if (!silent) {
        saveStatusEl.textContent = `Detected "${res.fullName}" from your Rise CRM session.`;
        saveStatusEl.classList.remove("hidden");
      }
    } else if (!silent) {
      errorBoxEl.textContent = res?.error || "Could not detect your name from Rise CRM. Enter it manually.";
      errorBoxEl.classList.remove("hidden");
    }
  } finally {
    if (!silent) {
      detectBtnEl.disabled = false;
      detectBtnEl.textContent = "Detect from Rise CRM";
    }
  }
}

async function loadOptions() {
  const { settings } = await chrome.storage.local.get("settings");
  const cfg = { ...DEFAULTS, ...(settings || {}) };
  baseUrlEl.value = cfg.baseUrl;
  mentionNamesEl.value = (cfg.mentionNames || []).join(", ");
  pollEl.value = String(cfg.pollIntervalMinutes);
  maxPagesEl.value = String(cfg.maxPages);
  desktopEl.checked = Boolean(cfg.desktopNotifications);
  if (!cfg.mentionNames || cfg.mentionNames.length === 0) {
    detectMentionNames(true);
  }
}

detectBtnEl.addEventListener("click", () => {
  detectMentionNames(false);
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorBoxEl.classList.add("hidden");
  saveStatusEl.classList.add("hidden");

  const baseUrl = baseUrlEl.value.trim().replace(/\/+$/, "");
  const mentionNames = mentionNamesEl.value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const pollIntervalMinutes = parseInt(pollEl.value, 10);
  const maxPages = parseInt(maxPagesEl.value, 10);

  if (!baseUrl.startsWith("https://") && !baseUrl.startsWith("http://")) {
    errorBoxEl.textContent = "Base URL must start with https:// or http://";
    errorBoxEl.classList.remove("hidden");
    return;
  }
  if (mentionNames.length === 0) {
    errorBoxEl.textContent = "Enter at least one mention name.";
    errorBoxEl.classList.remove("hidden");
    return;
  }

  await chrome.storage.local.set({
    settings: {
      baseUrl,
      mentionNames,
      pollIntervalMinutes: Math.max(1, pollIntervalMinutes || 5),
      maxPages: Math.max(1, maxPages || 5),
      desktopNotifications: desktopEl.checked,
    },
  });

  await chrome.runtime.sendMessage({ type: "SETTINGS_UPDATED" });
  saveStatusEl.textContent = "Settings saved and synced.";
  saveStatusEl.classList.remove("hidden");
});

loadOptions();
