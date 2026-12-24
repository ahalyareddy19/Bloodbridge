/* BloodBridge Realtime Client (Socket.IO under /socket.io, same origin) */
window.BB = window.BB || {};

(function (BB) {
  let _socket = null;
  const _listeners = {};

  function setLivePill(online) {
    document.querySelectorAll("[data-live-pill]").forEach((el) => {
      el.classList.toggle("offline", !online);
      const txt = el.querySelector("[data-live-text]");
      if (txt && BB.i18n) txt.textContent = BB.i18n.t(online ? "live_connected" : "live_reconnecting");
    });
  }

  function emitLocal(name, payload) {
    (_listeners[name] || []).forEach((fn) => {
      try { fn(payload); } catch (_) {}
    });
  }

  function connect() {
    if (_socket) return _socket;
    if (typeof window.io !== "function") {
      setLivePill(false);
      return null;
    }
    _socket = window.io({ path: "/socket.io", transports: ["websocket", "polling"] });
    _socket.on("connect", () => setLivePill(true));
    _socket.on("disconnect", () => setLivePill(false));
    ["inventory_updated", "request_created", "request_updated"].forEach((ev) => {
      _socket.on(ev, (msg) => emitLocal(ev, msg));
    });
    return _socket;
  }

  function on(eventName, handler) {
    _listeners[eventName] = _listeners[eventName] || [];
    _listeners[eventName].push(handler);
  }

  function subscribeRequest(requestId) {
    const s = connect();
    if (s && requestId) s.emit("subscribe_request", { request_id: requestId });
  }

  BB.realtime = { connect, on, subscribeRequest };
})(window.BB);
