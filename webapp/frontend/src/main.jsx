import React from "react";
import ReactDOM from "react-dom/client";
// First, and before anything that pulls in a component: the bundler emits CSS
// in the order the modules are evaluated, and `index.css` is the design
// system's base — the tokens and the type rules that a component's own
// stylesheet is written to override (`src/ui/index.css` says as much: the
// tokens, the base, *then* each component's file). Imported after
// `App.jsx`, as it was, base.css landed last and won every tie against the
// component it is meant to sit under — which is how `.qb` on the app bar would
// have repainted the bar in paper.
//
// The faces come from JavaScript rather than an `@import` in the stylesheet,
// because Tailwind's PostCSS pass loses the path Vite needs to find the font
// files (#891; `src/ui/fonts.js` has the whole story).
import "./ui/fonts.js";
import "./index.css";
import App from "./App.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import { watchForNewVersion } from "./newVersion.js";

// A lazily-imported route chunk can 404 when the server has been redeployed
// (new asset hashes) while a tab still holds the old index.html — Vite fires
// `vite:preloadError`. Reload once to pull fresh hashes instead of dead-ending
// on the error boundary, and say so while it happens (`SH-013`); the guard
// against a loop, and the sentence, are in `newVersion.js`.
watchForNewVersion();

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>
);
