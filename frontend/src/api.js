// Every request goes to the same origin (the local platform). Nothing here contacts another host.

async function request(path, options) {
  const response = await fetch(path, options);
  if (response.status === 401 && path !== "/api/login") window.dispatchEvent(new Event("aa-unauthorized"));
  if (!response.ok) {
    let detail = `${response.status}`;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* keep the status code */
    }
    throw new Error(detail);
  }
  return response.json();
}

export const api = {
  me: () => request("/api/me"),
  login: (user, password) =>
    request("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ user, password }) }),
  logout: () => request("/api/logout", { method: "POST" }),
  status: () => request("/api/status"),
  files: () => request("/api/files"),
  fileEvents: (limit = 50) => request(`/api/files/events?limit=${limit}`),
  periods: () => request("/api/periods"),
  runs: (kind) => request(`/api/runs?limit=200${kind ? `&kind=${kind}` : ""}`),
  runFiles: (id) => request(`/api/runs/${id}/files`),
  createRun: (kind, labels) =>
    request("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, labels }),
    }),
  alerts: ({ q = "", period = "", sort = "burden_mttr_min", descending = true, limit = 25, offset = 0 }) => {
    const params = new URLSearchParams({ q, sort, descending, limit, offset });
    if (period) params.set("period", period);
    return request(`/api/alerts?${params}`);
  },
  alert: (key) => request(`/api/alerts/${encodeURIComponent(key)}`),
};

export const reportUrl = (path) => `/reports/${path.split("/").map(encodeURIComponent).join("/")}`;

export function formatNumber(value, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  return Number(value).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function formatMinutes(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  if (value < 120) return `${formatNumber(value, 1)} min`;
  if (value < 2880) return `${formatNumber(value / 60, 1)} h`;
  return `${formatNumber(value / 1440, 1)} d`;
}

export function formatTime(iso) {
  if (!iso) return "–";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}
