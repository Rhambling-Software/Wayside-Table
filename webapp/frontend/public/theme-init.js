/*
 * Applies the theme before first paint.
 *
 * ThemeProvider sets the `dark` class from an effect, which only runs after
 * React mounts and paints, so a light-mode user got a dark flash on every cold
 * load. This has to run synchronously in <head>, before the first paint.
 *
 * It is a separate file rather than an inline <script> on purpose: nginx serves
 * the app with `script-src 'self'` (see webapp/frontend/nginx.conf), which
 * blocks inline scripts. Inlining it would work in dev and in `vite preview`
 * and then silently do nothing in production. A CSP hash would keep it inline
 * but breaks — silently, again — on any whitespace change.
 *
 * Deliberately duplicates the resolution logic in src/ui/theme.js, which
 * remains the source of truth once React is running. Keep the two in sync
 * (#108).
 */
(function () {
  try {
    var stored = localStorage.getItem("qb_theme");
    var theme =
      stored === "dark" || stored === "light"
        ? stored
        : window.matchMedia &&
          window.matchMedia("(prefers-color-scheme: light)").matches
        ? "light"
        : "dark";
    // The attribute the design system reads (src/ui/tokens.css) and the class
    // the pages not yet rebuilt read; src/ui/theme.js keeps them in step.
    document.documentElement.setAttribute("data-mode", theme);
    if (theme === "dark") document.documentElement.classList.add("dark");
  } catch (e) {
    // localStorage can throw in private browsing; fall back to the CSS default
    // rather than blocking the app from booting.
  }
})();
