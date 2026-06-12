// Frontend configuration.
// In dev (Tauri or local), API_BASE points at the local FastAPI server.
// In production (Vercel), it points at the same origin's /api path.
(function() {
  var isLocal = location.hostname === "localhost" || location.hostname === "127.0.0.1";
  window.QTC_CONFIG = {
    API_BASE: isLocal
      ? "http://127.0.0.1:8000/api"
      : "/api"
  };
})();
