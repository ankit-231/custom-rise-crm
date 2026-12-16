function escapeRegex(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function buildMentionRegexes(mentionNames) {
  const cleaned = [...new Set((mentionNames || []).map((n) => n.replace(/\s+/g, " ").trim()).filter(Boolean))];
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
