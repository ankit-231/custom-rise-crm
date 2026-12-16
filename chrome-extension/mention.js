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
  if (!notification) {
    return false;
  }
  const regexes = buildMentionRegexes(mentionNames);
  if (regexes.length === 0) {
    return false;
  }
  const haystack = [notification.comment_text, notification.raw_text, notification.content]
    .filter(Boolean)
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
  if (!haystack) {
    return false;
  }
  return regexes.some((rx) => rx.test(haystack));
}
