/**
 * Theme resolution tests (#108).
 *
 * The rules under test:
 *   - a stored qb_theme always wins;
 *   - with no stored choice, follow the OS via prefers-color-scheme (this used
 *     to be hard-coded to "dark");
 *   - only an explicit toggle writes the override, so a user who never touches
 *     it keeps following their OS on later visits.
 */

import { render, screen, act } from "@testing-library/react";
import { ThemeProvider, useTheme } from "./useTheme.jsx";

/** Point matchMedia at a given OS preference. */
function mockOsPrefersLight(prefersLight) {
  window.matchMedia = (query) => ({
    matches: query.includes("prefers-color-scheme: light") ? prefersLight : false,
    media: query,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  });
}

function Probe() {
  const { theme, toggle } = useTheme();
  return (
    <button onClick={toggle} data-testid="probe">
      {theme}
    </button>
  );
}

function renderTheme() {
  return render(
    <ThemeProvider>
      <Probe />
    </ThemeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  document.documentElement.classList.remove("dark");
});

describe("first visit, no stored preference", () => {
  it("follows the OS when it prefers light", () => {
    mockOsPrefersLight(true);
    renderTheme();

    expect(screen.getByTestId("probe")).toHaveTextContent("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("follows the OS when it prefers dark", () => {
    mockOsPrefersLight(false);
    renderTheme();

    expect(screen.getByTestId("probe")).toHaveTextContent("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("does not write an override just by visiting", () => {
    // Otherwise prefers-color-scheme would only ever be honoured once.
    mockOsPrefersLight(true);
    renderTheme();

    expect(localStorage.getItem("qb_theme")).toBeNull();
  });

  it("falls back to dark when matchMedia is unavailable", () => {
    const original = window.matchMedia;
    delete window.matchMedia;
    try {
      renderTheme();
      expect(screen.getByTestId("probe")).toHaveTextContent("dark");
    } finally {
      window.matchMedia = original;
    }
  });
});

describe("stored preference wins over the OS", () => {
  it("uses stored light even when the OS prefers dark", () => {
    localStorage.setItem("qb_theme", "light");
    mockOsPrefersLight(false);
    renderTheme();

    expect(screen.getByTestId("probe")).toHaveTextContent("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("uses stored dark even when the OS prefers light", () => {
    localStorage.setItem("qb_theme", "dark");
    mockOsPrefersLight(true);
    renderTheme();

    expect(screen.getByTestId("probe")).toHaveTextContent("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("ignores a garbage stored value and falls back to the OS", () => {
    localStorage.setItem("qb_theme", "chartreuse");
    mockOsPrefersLight(true);
    renderTheme();

    expect(screen.getByTestId("probe")).toHaveTextContent("light");
  });
});

describe("toggling", () => {
  it("persists the choice and applies the class", () => {
    mockOsPrefersLight(true);
    renderTheme();
    expect(screen.getByTestId("probe")).toHaveTextContent("light");

    act(() => screen.getByTestId("probe").click());

    expect(screen.getByTestId("probe")).toHaveTextContent("dark");
    expect(localStorage.getItem("qb_theme")).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("the persisted choice survives a remount, beating the OS", () => {
    mockOsPrefersLight(true);
    const { unmount } = renderTheme();
    act(() => screen.getByTestId("probe").click()); // -> dark, stored
    unmount();

    renderTheme();
    expect(screen.getByTestId("probe")).toHaveTextContent("dark");
  });
});
