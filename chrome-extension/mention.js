function escapeRegex(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normalizeMentionNames(mentionNames) {
  return [
    ...new Set(
      (mentionNames || [])
        .map((n) => String(n || "").replace(/\s+/g, " ").trim())
        .filter(Boolean)
    ),
  ];
}

function deriveMentionNames(fullName) {
  const cleaned = String(fullName || "").replace(/\s+/g, " ").trim();
  if (!cleaned) return [];
  const parts = cleaned.split(" ").filter(Boolean);
  const candidates = [cleaned];
  if (parts.length > 1 && parts[0].length >= 2) {
    candidates.push(parts[0]);
  }
  return normalizeMentionNames(candidates);
}

function buildMentionRegexes(mentionNames) {
  const cleaned = normalizeMentionNames(mentionNames);
  cleaned.sort((a, b) => b.length - a.length);
  return cleaned.map((name) => {
    const joined = name.split(" ").map(escapeRegex).join("\\s+");
    return new RegExp(`(?<!\\w)@?${joined}(?!\\w)`, "i");
  });
}

function isCommentMention(notification, mentionNames) {
  if (!notification || notification.notification_type !== "comment") {
    return false;
  }
  if (!notification.comment_text) {
    return false;
  }
  const regexes = buildMentionRegexes(mentionNames);
  const normalized = notification.comment_text.replace(/\s+/g, " ").trim();
  return regexes.some((rx) => rx.test(normalized));
}
