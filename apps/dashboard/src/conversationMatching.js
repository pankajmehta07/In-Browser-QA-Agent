function goalKey(goal) {
  return goal.normalize("NFKC").toLowerCase().trim().replace(/\bthe\b/g, "").replace(/[.!?]+$/g, "").replace(/\s+/g, " ").trim();
}

function urlKey(value) {
  try {
    const url = new URL(value);
    url.pathname = url.pathname.replace(/\/+$/, "") || "/";
    return url.href;
  } catch { return null; }
}

export function matchingConversations(sessions, targetUrl, goal, mode, savedSession) {
  const url = urlKey(targetUrl), key = goalKey(goal);
  if (!url || !key) return [];
  return sessions.filter(session => session.draftCount > 0 && urlKey(session.targetUrl) === url
    && goalKey(session.goal || "") === key && (session.agentVersion === 3 ? "llm_v3" : session.agentVersion === 2 ? "llm_v2" : "legacy") === mode
    && Boolean(session.useSavedSession) === savedSession)
    .sort((left, right) => (right.updatedAt || "").localeCompare(left.updatedAt || ""));
}
