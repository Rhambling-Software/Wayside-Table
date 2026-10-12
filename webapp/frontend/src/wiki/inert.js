// Test helper (#1135, D296): text any member can type is drawn by `RecapText`,
// and only a wiki link the server resolved may become an anchor. This is what
// every surface using it is held to.

import { expect } from "vitest";

export const HOSTILE =
  "![x](https://evil.example/p.png) ![x](/api/auth/logout) [click](https://evil.example) " +
  "<img src=x onerror=alert(1)> and [[The sea wall|the wall]]";

const WIKI_HREF = /^\/campaigns\/[0-9a-f-]{36}\/wiki\/[0-9a-f-]{36}$/;

/** Nothing under `root` fetches or follows anything a member typed. */
export function expectInert(root) {
  expect(root.querySelectorAll("img")).toHaveLength(0);
  expect(root.querySelector("[onerror]")).toBeNull();
  for (const el of root.querySelectorAll("[href], [src]")) {
    const where = el.getAttribute("href") ?? el.getAttribute("src");
    expect(where).not.toMatch(/evil\.example|logout/);
  }
  // The only anchors the renderer makes are the wiki links it was given.
  for (const a of root.querySelectorAll("a.wtx-link")) {
    expect(a.getAttribute("href")).toMatch(WIKI_HREF);
  }
  // …and the typed characters are still there, as text.
  const text = root.textContent;
  expect(text).toContain("![x](https://evil.example/p.png)");
  expect(text).toContain("![x](/api/auth/logout)");
  expect(text).toContain("[click](https://evil.example)");
  expect(text).toContain("<img src=x onerror=alert(1)>");
  expect(text).not.toContain("[[");
}
