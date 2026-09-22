/**
 * The theme, resolved and applied (build plan §3.1).
 *
 * One rule, in one place, with two callers: public/theme-init.js runs an
 * inlined copy before first paint (it cannot import a module; keep it in
 * step by hand), and src/hooks/useTheme.jsx calls `applyMode` from React
 * once it is running.
 *
 * The mode lands on <html> twice, on purpose, while the rebuild is under way:
 *
 *   - `data-mode="dark"` is what the design system reads (src/ui/tokens.css)
 *     and what Tailwind's `dark:` variant is defined against in src/index.css;
 *   - the `dark` class is what the pages not yet rebuilt were written
 *     against. It goes when the last of them does.
 *
 * A stored choice always wins; without one the OS decides, and only an
 * explicit toggle writes a choice (#108).
 */

export const MODE_KEY = "qb_theme";

/** "light" or "dark": the stored choice, else the OS's, else dark. */
export function resolveMode() {
  try {
    const stored = localStorage.getItem(MODE_KEY);
    if (stored === "dark" || stored === "light") return stored;
  } catch {
    // Private browsing can throw on localStorage; fall through to the OS.
  }
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  return "dark";
}

/** Put the mode on <html>: the attribute the library reads, and the class the old pages read. */
export function applyMode(mode) {
  const root = document.documentElement;
  root.setAttribute("data-mode", mode);
  root.classList.toggle("dark", mode === "dark");
}

/** What <html> currently says, or null before anything applied it. */
export function currentMode() {
  const v = document.documentElement.getAttribute("data-mode");
  return v === "dark" || v === "light" ? v : null;
}
