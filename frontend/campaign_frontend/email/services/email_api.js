const API_BASE_URL = String(
  import.meta.env.VITE_API_BASE_URL ||
  import.meta.env.VITE_BACKEND_URL ||
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

export async function emailApi(path, options = {}) {
  const token = localStorage.getItem("access_token");
  if (!token) {
    window.location.assign("/login");
    throw new Error("Please sign in to access Campaign.");
  }
  const headers = new Headers(options.headers || {});
  headers.set("Accept", "application/json");
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}/api/campaign/email${path}`, {
    ...options,
    headers,
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) {
    localStorage.removeItem("access_token");
    localStorage.removeItem("auth_user");
    window.location.assign("/login");
    throw new Error("Your session has expired. Please sign in again.");
  }
  if (!response.ok) {
    const detail = data?.detail;
    const message = typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((item) => item?.msg).filter(Boolean).join(", ")
        : "The request could not be completed.";
    throw new Error(message);
  }
  return data;
}

export function requireCampaignLogin() {
  return Boolean(localStorage.getItem("access_token"));
}
