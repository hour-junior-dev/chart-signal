async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

export const api = {
  health: () => request("/api/health"),
  ticker: () => request("/api/ticker"),
  price: (symbol = "XAUUSD") => request(`/api/price?symbol=${encodeURIComponent(symbol)}`),
  candles: (symbol = "XAUUSD", timeframe = "15m", limit = 120) =>
    request(`/api/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&limit=${limit}`),
  pulse: (timeframe = "15m") => request(`/api/pulse?timeframe=${encodeURIComponent(timeframe)}`),
  eaEngine: (symbol = "XAUUSD") => request(`/api/ea-engine?symbol=${encodeURIComponent(symbol)}`),
  sessions: () => request("/api/sessions"),
  accountRisk: () => request("/api/account/risk"),
  news: () => request("/api/news"),
  scan: (body) => request("/api/scan", { method: "POST", body: JSON.stringify(body) }),
  signals: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v && v !== "ALL") qs.set(k, v);
    });
    return request(`/api/signals?${qs.toString()}`);
  },
  closeSignal: (id, body) => request(`/api/signals/${id}/close`, { method: "POST", body: JSON.stringify(body) }),
  gradeNow: () => request("/api/signals/grade-now", { method: "POST" }),
  notifySignal: (id) => request(`/api/signals/${id}/notify`, { method: "POST" }),
  trackRecord: (source = "ALL") =>
    request(`/api/track-record${source && source !== "ALL" ? `?source=${encodeURIComponent(source)}` : ""}`),
  getSettings: () => request("/api/settings"),
  saveSettings: (body) => request("/api/settings", { method: "POST", body: JSON.stringify(body) }),
  testTelegram: () => request("/api/telegram/test", { method: "POST" }),
  sendEaWebhook: (body) => request("/api/ea-webhook", { method: "POST", body: JSON.stringify(body) }),
  autoScannerStatus: () => request("/api/auto-scanner/status"),
  toggleAutoScanner: (body) => request("/api/auto-scanner/toggle", { method: "POST", body: JSON.stringify(body) }),
  runAutoScannerNow: () => request("/api/auto-scanner/run-now", { method: "POST" }),
};

// Shared singleton EventSource for /api/stream (ref-counted across Vue components)
let sharedEventSource = null;
const streamListeners = {
  tick: new Set(),
  account_risk: new Set(),
  signal_new: new Set(),
  signal_outcome: new Set(),
};

function totalStreamListeners() {
  return Object.values(streamListeners).reduce((sum, set) => sum + set.size, 0);
}

function ensureStreamOpen() {
  if (sharedEventSource || typeof EventSource === "undefined") return;
  const es = new EventSource("/api/stream");
  for (const eventName of Object.keys(streamListeners)) {
    es.addEventListener(eventName, (ev) => {
      try {
        const data = JSON.parse(ev.data);
        for (const fn of streamListeners[eventName]) fn(data);
      } catch {
        // ignore malformed SSE frame
      }
    });
  }
  sharedEventSource = es;
}

export function subscribeStream(handlers = {}) {
  const active = [];
  for (const [eventName, fn] of Object.entries(handlers)) {
    if (typeof fn === "function" && streamListeners[eventName]) {
      streamListeners[eventName].add(fn);
      active.push([eventName, fn]);
    }
  }
  if (active.length) ensureStreamOpen();

  return () => {
    for (const [eventName, fn] of active) {
      streamListeners[eventName].delete(fn);
    }
    if (sharedEventSource && totalStreamListeners() === 0) {
      sharedEventSource.close();
      sharedEventSource = null;
    }
  };
}
