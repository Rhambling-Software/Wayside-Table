/**
 * The theme, as three choices rather than two (SH-4).
 *
 * `mode` is what the person chose — "light", "dark" or **"auto"** — and
 * `theme` is what that resolves to right now. A two-state toggle could not say
 * "follow the system", which is the default and what most people want, so the
 * account menu and the Contents sheet both draw a three-way `Segmented` and
 * call `setMode`.
 *
 * The rules, unchanged from #108 and now expressible:
 *
 *   - a stored choice always wins, and only an explicit choice writes one;
 *   - "auto" *removes* the stored choice, so the next visit consults the OS
 *     again rather than being pinned to whatever it said the day you picked;
 *   - in auto, the OS is followed **live**: a `matchMedia` listener means a
 *     laptop that switches to dark at sunset switches the app with it, without
 *     a reload.
 *
 * The DOM is `applyMode`'s job (`src/ui/theme.js`), which sets both the
 * `data-mode` attribute the design system reads and the `dark` class the pages
 * not yet rebuilt were written against. `public/theme-init.js` runs the same
 * resolution before first paint; keep the two in step.
 *
 * `toggle` is kept for anything still calling it: it flips between light and
 * dark from wherever auto currently stands, which is what a two-state control
 * meant by "the other one".
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { applyMode, MODE_KEY } from "../ui/theme.js";

const ThemeContext = createContext(null);

const MODES = ["light", "dark", "auto"];

/** The stored choice, or "auto" when there is none (or it is nonsense). */
function storedMode() {
  try {
    const stored = localStorage.getItem(MODE_KEY);
    if (stored === "dark" || stored === "light") return stored;
  } catch {
    // Private browsing can throw on localStorage; nobody chose anything, then.
  }
  return "auto";
}

/** What the OS is asking for. Dark when it has no opinion, as before (#108). */
function osMode() {
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  return "dark";
}

export function ThemeProvider({ children }) {
  const [mode, setModeState] = useState(storedMode);
  // The OS's answer is a fact about the machine, not a choice, so it is held
  // separately and subscribed to unconditionally — `theme` below is derived
  // from the two. Keeping it derived rather than assigning it from an effect
  // is also what keeps this clear of the compiler's set-state-in-effect rule.
  const [os, setOs] = useState(osMode);

  const theme = mode === "auto" ? os : mode;

  useEffect(() => {
    applyMode(theme);
  }, [theme]);

  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: light)");
    if (!mq?.addEventListener) return undefined;
    const onChange = (e) => setOs(e.matches ? "light" : "dark");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const setMode = useCallback((next) => {
    if (!MODES.includes(next)) return;
    try {
      // Auto is the *absence* of a choice, not a third stored value: the
      // pre-paint script and `resolveMode` both read "no key" as "ask the OS",
      // and a stored "auto" would have to be understood in three places.
      if (next === "auto") localStorage.removeItem(MODE_KEY);
      else localStorage.setItem(MODE_KEY, next);
    } catch {
      // Private browsing: the choice still applies for this session.
    }
    setModeState(next);
  }, []);

  const toggle = useCallback(() => {
    setMode(theme === "dark" ? "light" : "dark");
  }, [setMode, theme]);

  const value = useMemo(
    () => ({ theme, mode, setMode, toggle }),
    [theme, mode, setMode, toggle],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be inside ThemeProvider");
  return ctx;
}
