import { createContext, useContext, useEffect, useState } from "react";
import { applyMode, resolveMode } from "../ui/theme.js";

const ThemeContext = createContext(null);

/**
 * Resolve the theme to start with.
 *
 * An explicit stored choice always wins. Absent one, follow the OS via
 * `prefers-color-scheme` rather than assuming dark (#108) — the old
 * `?? "dark"` default meant a light-mode user was shown a dark app they never
 * asked for.
 *
 * Mirrored by the inline pre-paint script in index.html; keep the two in sync.
 */
function resolveInitialTheme() {
  return resolveMode();
}

/**
 * Persists the theme preference in localStorage and applies the `dark`
 * class to <html> so Tailwind's darkMode:"class" picks it up.
 */
export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(resolveInitialTheme);

  // Both the `data-mode` attribute the design system reads and the `dark`
  // class the not-yet-rebuilt pages read (src/ui/theme.js).
  useEffect(() => {
    applyMode(theme);
  }, [theme]);

  // Only an explicit toggle writes the override. This effect used to persist
  // `theme` on every mount, which would now defeat the point of following the
  // OS: the first visit would immediately store the resolved value, so
  // prefers-color-scheme was consulted exactly once and a user who never
  // touched the toggle stayed pinned to whatever their OS said that day.
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    try {
      localStorage.setItem("qb_theme", next);
    } catch {
      // Private browsing: the choice still applies for this session.
    }
    setTheme(next);
  };

  return (
    <ThemeContext.Provider value={{ theme, toggle }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be inside ThemeProvider");
  return ctx;
}
