/* BloodBridge REST API client — talks ONLY to /api/* on the same origin (no CORS needed in prod). */
window.BB = window.BB || {};

(function (BB) {
  let _csrfToken = null;
  let _configCache = null;

  async function ensureCsrf() {
    if (_csrfToken) return _csrfToken;
    const res = await fetch("/api/auth/csrf", { credentials: "same-origin" });
    if (res.ok) {
      const data = await res.json();
      _csrfToken = data.csrf_token;
    }
    return _csrfToken;
  }

  async function request(method, path, body = null, retryCsrf = true) {
    const upper = method.toUpperCase();
    const headers = { Accept: "application/json" };
    if (body !== null) headers["Content-Type"] = "application/json";
    if (!["GET", "HEAD", "OPTIONS"].includes(upper)) {
      const tok = await ensureCsrf();
      if (tok) headers["X-CSRFToken"] = tok;
    }

    const res = await fetch(path, {
      method: upper,
      credentials: "same-origin",
      headers,
      body: body !== null ? JSON.stringify(body) : undefined
    });

    const data = await res.json().catch(() => ({}));
    if (res.status === 400 && data.code === "csrf_error" && retryCsrf) {
      _csrfToken = null;
      return request(method, path, body, false);
    }
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (${res.status})`);
      err.status = res.status;
      err.code = data.code;
      err.payload = data;
      throw err;
    }
    return data;
  }

  async function getConfig() {
    if (_configCache) return _configCache;
    try {
      _configCache = await request("GET", "/api/auth/config");
    } catch (_) {
      _configCache = {
        demo_mode: false,
        blood_bank_phone: "+914012345678",
        enabled_languages: ["en", "te", "hi", "ta", "kn"]
      };
    }
    return _configCache;
  }

  BB.api = {
    get: (p) => request("GET", p),
    post: (p, b) => request("POST", p, b || {}),
    patch: (p, b) => request("PATCH", p, b || {}),
    ensureCsrf,
    getConfig,
    resetCsrf: () => { _csrfToken = null; }
  };
})(window.BB);
