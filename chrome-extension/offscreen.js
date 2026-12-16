function collapseWhitespace(text) {
  return (text || "").replace(/\s+/g, " ").trim();
}

function normalizeUrl(rawUrl, baseUrl) {
  if (!rawUrl) return null;
  const cleaned = rawUrl.trim();
  if (!cleaned || cleaned === "#") return null;
  try {
    const resolved = new URL(cleaned, baseUrl.replace(/\/+$/, "") + "/");
    if (resolved.protocol !== "http:" && resolved.protocol !== "https:") {
      return null;
    }
    return resolved.toString();
  } catch {
    return null;
  }
}

function looksLikeLoginPage(body, finalUrl = "") {
  if (finalUrl && finalUrl.toLowerCase().includes("signin")) {
    return true;
  }
  const lowered = (body || "").toLowerCase();
  if (!lowered) return false;
  if (lowered.includes('name="password"') || lowered.includes("name='password'")) {
    return true;
  }
  if (lowered.includes("<title>") && lowered.includes("sign in") && !lowered.includes("list-group-item")) {
    return true;
  }
  return (
    (lowered.includes("index.php/signin") || lowered.includes("signin-form")) &&
    !lowered.includes("list-group-item")
  );
}

function extractLeadingText(container) {
  const parts = [];
  for (const node of container.childNodes) {
    if (node.nodeType === Node.ELEMENT_NODE) {
      const tag = node.tagName.toLowerCase();
      if (["div", "ul", "ol", "p"].includes(tag)) break;
      const txt = collapseWhitespace(node.textContent);
      if (txt) parts.push(txt);
    } else if (node.nodeType === Node.TEXT_NODE) {
      const txt = collapseWhitespace(node.textContent);
      if (txt) parts.push(txt);
    }
  }
  return collapseWhitespace(parts.join(" "));
}

function classifyNotificationType(actionText, hasComment) {
  const lowered = (actionText || "").toLowerCase();
  if (hasComment || lowered.includes("commented")) return "comment";
  if (lowered.includes("assigned")) return "assigned";
  if (lowered.includes("finished") || lowered.includes("completed")) return "finished";
  if (lowered.includes("updated")) return "updated";
  if (lowered.includes("created") || lowered.includes("added")) return "created";
  return "other";
}

function parseRiseTimestamp(createdAt) {
  const text = collapseWhitespace(createdAt);
  if (!text) return null;
  const match = text.match(/^(Today|Yesterday)\s+at\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)$/i);
  if (match) {
    const now = new Date();
    if (match[1].toLowerCase() === "yesterday") {
      now.setDate(now.getDate() - 1);
    }
    let hours = parseInt(match[2], 10);
    const minutes = parseInt(match[3], 10);
    const seconds = match[4] ? parseInt(match[4], 10) : 0;
    const ampm = match[5].toLowerCase();
    if (ampm === "pm" && hours < 12) hours += 12;
    if (ampm === "am" && hours === 12) hours = 0;
    now.setHours(hours, minutes, seconds, 0);
    return now.toISOString();
  }
  const absMatch = text.match(/^(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?$/i);
  if (absMatch) {
    const [, y, m, d, hh, mm, ss, ap] = absMatch;
    let hours = parseInt(hh, 10);
    if (ap) {
      const ampm = ap.toLowerCase();
      if (ampm === "pm" && hours < 12) hours += 12;
      if (ampm === "am" && hours === 12) hours = 0;
    }
    const dt = new Date(Number(y), Number(m) - 1, Number(d), hours, parseInt(mm, 10), ss ? parseInt(ss, 10) : 0);
    return dt.toISOString();
  }
  return null;
}

function extractHtmlFragment(responseText) {
  const stripped = (responseText || "").trim();
  if (!stripped) return "";
  if (stripped.startsWith("{")) {
    try {
      const data = JSON.parse(stripped);
      return String(data.notification_list || "");
    } catch {
      return stripped;
    }
  }
  return stripped;
}

function parseNotificationsHtml(responseText, baseUrl) {
  const html = extractHtmlFragment(responseText);
  if (!html) return [];

  const doc = new DOMParser().parseFromString(html, "text/html");
  const items = doc.querySelectorAll("a.list-group-item");
  const results = [];

  for (const el of items) {
    const notificationId = (el.getAttribute("data-notification-id") || "").trim();
    if (!notificationId) continue;

    const isRead = !el.classList.contains("unread-notification");
    const senderEl = el.querySelector(".w100p .mb5 strong");
    const sender = senderEl ? collapseWhitespace(senderEl.textContent) : "";

    const timeEl = el.querySelector(".w100p .mb5 .text-off small");
    const createdAt = timeEl ? collapseWhitespace(timeEl.textContent) : "";
    const createdAtIso = parseRiseTimestamp(createdAt);

    const postId = (el.getAttribute("data-post-id") || "").trim() || null;
    const actionUrl = normalizeUrl(el.getAttribute("data-action-url"), baseUrl);
    const hrefUrl = normalizeUrl(el.getAttribute("href"), baseUrl);

    let taskUrl = null;
    let notificationUrl = null;
    if (actionUrl && postId) {
      taskUrl = normalizeUrl(`${actionUrl.replace(/\/+$/, "")}/${postId}`, baseUrl);
      notificationUrl = taskUrl;
    } else if (actionUrl) {
      notificationUrl = actionUrl;
    } else if (hrefUrl) {
      notificationUrl = hrefUrl;
    }

    const bodyEl = el.querySelector(".w100p .m0.text-break");
    if (!bodyEl) {
      results.push({
        notification_id: notificationId,
        notification_type: "other",
        is_read: isRead,
        sender,
        created_at: createdAt,
        created_at_iso: createdAtIso,
        task_id: postId,
        task_name: null,
        project_name: null,
        task_url: taskUrl,
        notification_url: notificationUrl,
        comment_text: "",
        content: "",
        raw_text: "",
      });
      continue;
    }

    const actionText = extractLeadingText(bodyEl);
    let taskId = postId;
    let taskName = null;
    let projectName = null;
    let commentText = "";

    for (const child of bodyEl.children) {
      if (child.tagName.toLowerCase() !== "div") continue;
      const divText = collapseWhitespace(child.textContent);
      if (!divText) continue;

      const taskMatch = divText.match(/^Task:\s*(?:#(\d+)\s*-\s*)?(.*)$/i);
      if (taskMatch) {
        if (taskMatch[1] && !taskId) taskId = taskMatch[1];
        taskName = taskMatch[2].trim() || null;
        continue;
      }

      const projectMatch = divText.match(/^Project:\s*(.*)$/i);
      if (projectMatch) {
        projectName = projectMatch[1].trim() || null;
        continue;
      }

      const commentMatch = divText.match(/^Comment:\s*(.*)$/i);
      if (commentMatch) {
        commentText = commentMatch[1].trim();
        continue;
      }
    }

    const rawText = collapseWhitespace(bodyEl.textContent);
    const notificationType = classifyNotificationType(actionText, Boolean(commentText));
    const content = commentText || rawText;

    results.push({
      notification_id: notificationId,
      notification_type: notificationType,
      is_read: isRead,
      sender,
      created_at: createdAt,
      created_at_iso: createdAtIso,
      task_id: taskId,
      task_name: taskName,
      project_name: projectName,
      task_url: taskUrl,
      notification_url: notificationUrl,
      comment_text: commentText,
      content,
      raw_text: rawText,
    });
  }

  return results;
}

function extractUserNameFromDashboard(html) {
  if (!html) return null;
  const doc = new DOMParser().parseFromString(html, "text/html");

  const directSelectors = [
    "#user-dropdown .user-name",
    ".navbar .user-name",
    ".topbar .user-name",
    ".user-name",
  ];
  for (const selector of directSelectors) {
    const el = doc.querySelector(selector);
    const text = el ? collapseWhitespace(el.textContent) : "";
    if (text && text.length >= 2 && text.length <= 80) {
      return text;
    }
  }

  const dropdown = doc.querySelector("#user-dropdown");
  if (dropdown) {
    const clone = dropdown.cloneNode(true);
    clone.querySelectorAll(".dropdown-menu, ul, svg, i, .badge").forEach((n) => n.remove());
    const text = collapseWhitespace(clone.textContent);
    if (text && text.length >= 2 && text.length <= 80) {
      return text;
    }

    const avatarImg = dropdown.querySelector("img[alt]");
    const alt = avatarImg ? collapseWhitespace(avatarImg.getAttribute("alt")) : "";
    if (alt && !/^(avatar|user|profile|image)$/i.test(alt) && alt.length >= 2 && alt.length <= 80) {
      return alt;
    }
  }

  return null;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "PARSE_NOTIFICATIONS") {
    const isLogin = looksLikeLoginPage(message.body, message.finalUrl);
    const items = isLogin ? [] : parseNotificationsHtml(message.body, message.baseUrl);
    sendResponse({ isLogin, items });
  } else if (message?.type === "PARSE_USER_PROFILE") {
    const isLogin = looksLikeLoginPage(message.body, message.finalUrl);
    const fullName = isLogin ? null : extractUserNameFromDashboard(message.body);
    sendResponse({ isLogin, fullName });
  }
});
