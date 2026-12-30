import React from "react";
import { configure } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

globalThis.React = React;

// `virtual:pwa-register/react` is injected by the VitePWA plugin at build and
// dev-server time; it does not exist under `npm test`'s plain jsdom
// environment (`src/pwaUpdate.js`'s module docstring, lane 10 PR 7b, #736).
// Every test that mounts AppFrame renders `StatusBanners`, which calls
// `useAppUpdate`, so the stub lives here rather than in each page's test —
// "never needs a refresh" is the one answer every test but
// `StatusBanners.test.jsx` itself wants.
vi.mock("virtual:pwa-register/react", () => ({
  useRegisterSW: () => ({
    needRefresh: [false, () => {}],
    offlineReady: [false, () => {}],
    updateServiceWorker: () => {},
  }),
}));

// A test's campaign uses AI, and nothing is in the way of it, unless the test
// says otherwise (#1857). `useCampaignAi.test.jsx` tests the hook itself.
vi.mock("../hooks/useCampaignAi.js", async (importOriginal) => ({
  ...(await importOriginal()),
  useCampaignAi: vi.fn(() => ({ on: true, known: true, writing: null, recording: null })),
}));

/**
 * `findBy*` and `waitFor` get the same headroom the test timeout already has.
 *
 * `vite.config.js` raises `testTimeout` to 15s for heavy page renders, but that
 * is not the clock these fail on: Testing Library keeps its **own** 1000ms
 * `asyncUtilTimeout`, and a `findByRole` that expires inside a 15s test fails
 * with a DOM dump rather than a timeout, which reads like a wrong assertion.
 *
 * Home's first render measures ~570ms on one core in isolation, so a CI runner
 * with ten jobs on it was losing that race intermittently while the same tree
 * passed locally. Raising it does not hide a hang — a page that never resolves
 * still fails, on the test timeout, and says so.
 */
configure({ asyncUtilTimeout: 5000 });

if (!window.matchMedia) {
  window.matchMedia = () => ({
    matches: false,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  });
}

// jsdom does not implement <dialog>'s methods; the Modal component needs them.
if (typeof HTMLDialogElement !== "undefined" && !HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function showModal() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.show = function show() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
}
