import React from "react";
import ReactDOM from "react-dom/client";
// First, and before anything that pulls in a component: the bundler emits CSS
// in the order the modules are evaluated, and `index.css` is the design
// system's base — the tokens and the type rules that a component's own
// stylesheet is written to override (`src/ui/index.css` says as much: the
// faces, the tokens, the base, *then* each component's file). Imported after
// `App.jsx`, as it was, base.css landed last and won every tie against the
// component it is meant to sit under — which is how `.qb` on the app bar would
// have repainted the bar in paper.
import "./index.css";
import App from "./App.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";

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
