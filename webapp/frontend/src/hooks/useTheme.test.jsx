/**
 * Theme resolution tests (#108, and SH-4's third choice).
 *
 * The rules under test:
 *   - a stored qb_theme always wins;
 *   - with no stored choice, follow the OS via prefers-color-scheme (this used
 *     to be hard-coded to "dark");
 *   - only an explicit toggle writes the override, so a user who never touches
 *     it keeps following their OS on later visits;
 *   - the mode is one of three: light, dark and auto, where auto removes the
 *     stored choice and follows the OS live.
 */

import { render, screen, act } from "@testing-library/react";
import { ThemeProvider, useTheme } from "./useTheme.jsx";

/** The listeners the provider has registered on the media query. */
let osListeners = [];

/** Point matchMedia at a given OS preference. */
function mockOsPrefersLight(prefersLight) {
  osListeners = [];
  window.matchMedia = (query) => ({
    matches: query.includes("prefers-color-scheme: light") ? prefersLight : false,
    media: query,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: (_type, fn) => osListeners.push(fn),
    removeEventListener: (_type, fn) => {
      osListeners = osListeners.filter((f) => f !== fn);
    },
    dispatchEvent: () => false,
  });
}

/** The OS changes its mind while the app is open. */
function osChangesTo(next) {
  act(() => {
    for (const fn of osListeners) fn({ matches: next === "light" });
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

/** The three-way control the account menu and the Contents sheet draw. */
function ModeProbe() {
  const { theme, mode, setMode } = useTheme();
  return (
    <>
      <span data-testid="theme">{theme}</span>
      <span data-testid="mode">{mode}</span>
      {["light", "dark", "auto"].map((m) => (
        <button key={m} onClick={() => setMode(m)}>
          {m}
        </button>
      ))}
    </>
  );
}

function renderModes() {
  return render(
    <ThemeProvider>
      <ModeProbe />
    </ThemeProvider>,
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
  document.documentElement.removeAttribute("data-mode");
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

describe("three modes", () => {
  it("starts in auto when nothing is stored, and resolves to the OS", () => {
    mockOsPrefersLight(true);
    renderModes();

    expect(screen.getByTestId("mode")).toHaveTextContent("auto");
    expect(screen.getByTestId("theme")).toHaveTextContent("light");
  });

  it("starts in the stored mode when there is one", () => {
    localStorage.setItem("qb_theme", "dark");
    mockOsPrefersLight(true);
    renderModes();

    expect(screen.getByTestId("mode")).toHaveTextContent("dark");
    expect(screen.getByTestId("theme")).toHaveTextContent("dark");
  });

  it("light and dark store the choice and apply it", () => {
    mockOsPrefersLight(true);
    renderModes();

    act(() => screen.getByRole("button", { name: "dark" }).click());

    expect(screen.getByTestId("mode")).toHaveTextContent("dark");
    expect(localStorage.getItem("qb_theme")).toBe("dark");
    expect(document.documentElement.getAttribute("data-mode")).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("auto removes the stored choice and goes back to the OS", () => {
    localStorage.setItem("qb_theme", "dark");
    mockOsPrefersLight(true);
    renderModes();
    expect(screen.getByTestId("theme")).toHaveTextContent("dark");

    act(() => screen.getByRole("button", { name: "auto" }).click());

    expect(screen.getByTestId("mode")).toHaveTextContent("auto");
    expect(localStorage.getItem("qb_theme")).toBeNull();
    expect(screen.getByTestId("theme")).toHaveTextContent("light");
  });

  it("in auto, follows the OS while the app is open", () => {
    mockOsPrefersLight(true);
    renderModes();
    expect(screen.getByTestId("theme")).toHaveTextContent("light");

    osChangesTo("dark");

    expect(screen.getByTestId("theme")).toHaveTextContent("dark");
    expect(document.documentElement.getAttribute("data-mode")).toBe("dark");
  });

  it("an explicit choice does not follow the OS", () => {
    mockOsPrefersLight(true);
    renderModes();
    act(() => screen.getByRole("button", { name: "light" }).click());

    osChangesTo("dark");

    expect(screen.getByTestId("theme")).toHaveTextContent("light");
  });

  it("ignores a mode it does not know", () => {
    mockOsPrefersLight(true);
    render(
      <ThemeProvider>
        <Unknown />
      </ThemeProvider>,
    );

    act(() => screen.getByRole("button").click());

    expect(screen.getByTestId("mode")).toHaveTextContent("auto");
    expect(localStorage.getItem("qb_theme")).toBeNull();
  });
});

function Unknown() {
  const { mode, setMode } = useTheme();
  return (
    <>
      <span data-testid="mode">{mode}</span>
      <button onClick={() => setMode("chartreuse")}>set</button>
    </>
  );
}
