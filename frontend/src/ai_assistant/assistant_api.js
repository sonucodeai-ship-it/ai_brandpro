/** Authenticated API client for the AI BrandPlus assistant and live voice gateway. */
const API_BASE_URL = String(import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
const API_ROOT = `${API_BASE_URL}/api/ai-assistant`;

function getAccessToken() {
  return (
    localStorage.getItem("access_token") ||
    localStorage.getItem("token") ||
    sessionStorage.getItem("access_token") ||
    sessionStorage.getItem("token") ||
    ""
  );
}

function getErrorMessage(payload, status) {
  const detail = payload?.detail ?? payload?.message;
  if (typeof detail === "string" && detail.trim()) return detail.trim();
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => item?.msg || item?.message).filter(Boolean);
    if (messages.length) return messages.join("; ");
  }
  if (status === 401) return "Your session has expired. Please sign in again.";
  if (status === 403) return "You do not have permission to use ROMA.";
  if (status === 404) return "The requested conversation or approval could not be found.";
  if (status === 409) return "This conversation is already being used. Close the other session and try again.";
  if (status === 410) return "This approval has expired. Ask ROMA to prepare it again.";
  if (status === 429) return "ROMA is receiving too many requests. Please wait and try again.";
  if (status >= 500) return "The assistant service is temporarily unavailable. Please try again.";
  return `ROMA request failed (${status || "network error"}).`;
}

async function request(path, options = {}) {
  const token = getAccessToken();
  if (!token) throw new Error("Your session is missing. Please sign in again.");
  const headers = {
    Accept: "application/json",
    Authorization: `Bearer ${token}`,
    ...(options.body ? { "Content-Type": "application/json" } : {}),
    ...options.headers,
  };
  let response;
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      ...options,
      headers,
      credentials: "same-origin",
    });
  } catch (error) {
    throw new Error("Unable to reach AI BrandPlus. Check your connection and try again.", { cause: error });
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(getErrorMessage(payload, response.status));
  return payload;
}

function voiceWebSocketUrl(ticket) {
  const origin = API_BASE_URL || window.location.origin;
  const socketOrigin = origin.replace(/^https:/i, "wss:").replace(/^http:/i, "ws:");
  const url = new URL(`${socketOrigin}/api/ai-assistant/voice/live`);
  // This is a random, one-use ticket with a short TTL, never the login JWT.
  url.searchParams.set("ticket", ticket);
  return url.toString();
}

export const assistantApi = {
  getStatus() { return request("/status"); },
  getContext() { return request("/context"); },
  getTools() { return request("/tools"); },
  getPendingActions(conversationId) {
    const query = conversationId ? `?conversation_id=${encodeURIComponent(conversationId)}` : "";
    return request(`/actions/pending${query}`);
  },
  getConversations({ limit = 40, offset = 0 } = {}) {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return request(`/conversations?${query.toString()}`);
  },
  getConversation(conversationId, { limit = 200 } = {}) {
    const query = new URLSearchParams({ limit: String(limit) });
    return request(`/conversations/${encodeURIComponent(conversationId)}?${query.toString()}`);
  },
  createConversation(title) {
    return request("/conversations", {
      method: "POST",
      body: JSON.stringify({ title: String(title || "New conversation").slice(0, 160) }),
    });
  },
  sendMessage({ conversationId, message }) {
    return request("/chat", {
      method: "POST",
      body: JSON.stringify({ conversation_id: conversationId || null, message: String(message || "").trim() }),
    });
  },
  createVoiceSessionTicket(conversationId) {
    return request("/voice/session-ticket", {
      method: "POST",
      body: JSON.stringify({ conversation_id: conversationId || null }),
    });
  },
  openVoiceSocket(ticket) {
    return new WebSocket(voiceWebSocketUrl(ticket));
  },
  approveAction(actionId) {
    return request(`/actions/${encodeURIComponent(actionId)}/approve`, { method: "POST" });
  },
  rejectAction(actionId) {
    return request(`/actions/${encodeURIComponent(actionId)}/reject`, { method: "POST" });
  },
  archiveConversation(conversationId) {
    return request(`/conversations/${encodeURIComponent(conversationId)}`, { method: "DELETE" });
  },
};
