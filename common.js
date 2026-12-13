// Shared helpers for Student, Teacher, and Director apps

window.EduApp = (() => {
  const RTC_CONFIG = {
    iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
  };

  function getApiBase() {
    const raw = (window.EDU_CONFIG && window.EDU_CONFIG.apiBase) || "";
    return String(raw).trim().replace(/\/+$/, "");
  }

  function apiUrl(path) {
    if (/^https?:\/\//i.test(path)) return path;
    const base = getApiBase();
    return base ? `${base}${path}` : path;
  }

  function getTokenKey(role) {
    return `edulive_token_${role}`;
  }

  function getToken(role) {
    return localStorage.getItem(getTokenKey(role)) || "";
  }

  function setToken(role, token) {
    if (token) {
      localStorage.setItem(getTokenKey(role), token);
    } else {
      localStorage.removeItem(getTokenKey(role));
    }
  }

  function clearToken(role) {
    localStorage.removeItem(getTokenKey(role));
  }

  async function api(url, options = {}, role = null) {
    const headers = Object.assign({}, options.headers || {});
    if (role) {
      const token = getToken(role);
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
    }
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(apiUrl(url), Object.assign({}, options, { headers }));
    let data = {};
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await res.json();
    } else {
      data = { detail: await res.text() };
    }
    if (!res.ok) {
      const msg = data.detail || data.message || `Request failed (${res.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function toast(message, kind = "info") {
    let container = document.getElementById("toast-container");
    if (!container) {
      container = document.createElement("div");
      container.id = "toast-container";
      container.className = "toast-container";
      document.body.appendChild(container);
    }
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 4200);
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatTime(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return iso;
      return d.toLocaleString();
    } catch {
      return iso;
    }
  }

  function wsUrl(sessionId, role) {
    const token = encodeURIComponent(getToken(role));
    const base = getApiBase();
    if (base) {
      const wsBase = base.replace(/^https:/i, "wss:").replace(/^http:/i, "ws:");
      return `${wsBase}/ws/session/${sessionId}?token=${token}`;
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}/ws/session/${sessionId}?token=${token}`;
  }

  async function loadCatalog() {
    return api("/api/catalog");
  }

  function populateSelect(selectEl, items, valueKey = "name", labelKey = "name", placeholder = "Select...") {
    if (!selectEl) return;
    const current = selectEl.value;
    selectEl.innerHTML = "";
    if (placeholder) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = placeholder;
      selectEl.appendChild(opt);
    }
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item[valueKey];
      opt.textContent = item[labelKey];
      selectEl.appendChild(opt);
    }
    if (current) selectEl.value = current;
  }

  return {
    RTC_CONFIG,
    apiUrl,
    getToken,
    setToken,
    clearToken,
    api,
    toast,
    esc,
    formatTime,
    wsUrl,
    loadCatalog,
    populateSelect,
  };
})();
