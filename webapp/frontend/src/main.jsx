import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import "./index.css";

// A lazily-imported route chunk can 404 when the server has been redeployed
// (new asset hashes) while a tab still holds the old index.html — Vite fires
// `vite:preloadError`. Reload once to pull fresh hashes instead of dead-ending
// on the error boundary. Time-guarded so a genuinely missing chunk can't spin.
window.addEventListener("vite:preloadError", () => {
  const now = Date.now();
  const last = Number(sessionStorage.getItem("qb_preload_reload_at") || 0);
  if (now - last > 10000) {
    sessionStorage.setItem("qb_preload_reload_at", String(now));
    window.location.reload();
  }
});

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>
);
