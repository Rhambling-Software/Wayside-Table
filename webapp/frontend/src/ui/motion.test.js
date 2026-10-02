import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { jumpTo, prefersReducedMotion } from "./motion.js";

/**
 * Every stylesheet in the app, as text, keyed by its path under `src/`. jsdom
 * has no layout and never scrolls, so what a scroller does is pinned where it
 * is decided: in the CSS. Read off the disk rather than imported, because the
 * test runner hands a test an empty module for a stylesheet.
 */
const SRC = resolve(process.cwd(), "src");
const sheets = Object.fromEntries(
  readdirSync(SRC, { recursive: true })
    .filter((file) => String(file).endsWith(".css"))
    .map((file) => [String(file).replaceAll("\\", "/"), readFileSync(join(SRC, String(file)), "utf8")]),
);

function reducedMotion(on) {
  window.matchMedia = vi.fn((query) => ({
    matches: on && query === "(prefers-reduced-motion: reduce)",
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

describe("the page does not glide on its own", () => {
  // J5 on the phone (the lost Strike, Reword and Accurate taps): with
  // `scroll-behavior: smooth` on the Book's scroller, the scroll to what is
  // about to be pressed was still animating when the press landed. A tap's
  // click is dispatched a moment after the finger lifts — after the page has
  // moved — so it landed on whatever had slid under it, and the button never
  // heard it. Desktop clicks arrive at once, which is why only the phone lost
  // them. A scroll the reader asked for glides through `jumpTo` instead.
  it("sets no stylesheet's scroll-behavior to smooth", () => {
    // Read, not just listed: the Book's own sheet is among them, with its rules.
    expect(sheets["ui/AppShell/AppShell.css"]).toMatch(/\.book__scroll\s*\{/);
    const smooth = Object.entries(sheets)
      .filter(([, css]) => /scroll-behavior\s*:\s*smooth/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")))
      .map(([file]) => file);
    expect(smooth).toEqual([]);
  });
});

describe("jumpTo", () => {
  const original = window.matchMedia;
  afterEach(() => {
    window.matchMedia = original;
  });

  it("glides to a place the reader asked for", () => {
    reducedMotion(false);
    const el = document.createElement("section");
    el.scrollIntoView = vi.fn();
    jumpTo(el);
    expect(el.scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
  });

  it("goes at once for a reader who asked for less motion", () => {
    reducedMotion(true);
    expect(prefersReducedMotion()).toBe(true);
    const el = document.createElement("li");
    el.scrollIntoView = vi.fn();
    jumpTo(el, { block: "center" });
    expect(el.scrollIntoView).toHaveBeenCalledWith({ block: "center", behavior: "auto" });
  });

  it("does nothing with no element, or where nothing scrolls", () => {
    reducedMotion(false);
    expect(() => jumpTo(null)).not.toThrow();
    expect(() => jumpTo(document.createElement("div"))).not.toThrow();
  });

  it("reads no preference where the browser cannot say", () => {
    window.matchMedia = undefined;
    expect(prefersReducedMotion()).toBe(false);
  });
});
