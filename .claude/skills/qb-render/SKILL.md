---
name: qb-render
description: >-
  Render Quest Board UI to screenshots and look at them: prototype lane pages
  (static HTML under tools/feedback-site/static/prototype/) via headless Edge,
  or the built React app via the seeded journeys stack and Playwright. Use
  after any prototype or frontend change, before showing the owner.
argument-hint: "<lane page or app route> [section ids] [--phone]"
context: fork
agent: qb-render-check
---

# Rendering Quest Board UI

Target: `$ARGUMENTS`

Write all output under the session scratchpad (for example
`<scratch>\render\<target>\`). Never write into the repo, except a temporary
probe or spec file that you delete before finishing.

## A. Prototype lane pages (no build step, headless Edge)

```powershell
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
$page = "file:///C:/Users/Ryan%20Brooks/coding/Quest-Board/tools/feedback-site/static/prototype/<lane>.html"
# 1. Smoke test: if the DOM has an empty <main data-lane>, the page script threw.
& $edge --headless=new --disable-gpu --virtual-time-budget=8000 --dump-dom --user-data-dir="$out\edge-dom" "$page" | Out-File "$out\dom.html"
# 2. One section at a time, full-width and tall, in both themes:
& $edge --headless=new --disable-gpu --hide-scrollbars --virtual-time-budget=12000 --window-size=1700,12000 --screenshot="$out\<sec>-dark.png"  --user-data-dir="$out\e-<sec>-d" "$page?only=<sec>"
& $edge --headless=new --disable-gpu --hide-scrollbars --virtual-time-budget=12000 --window-size=1700,12000 --screenshot="$out\<sec>-light.png" --user-data-dir="$out\e-<sec>-l" "$page?only=<sec>&theme=light"
```

- **Each run needs its own `--user-data-dir`**, or concurrent runs collide.
- Edge writes the PNG **after** it exits. List the directory again before you
  conclude a shot failed.
- Scrolling to an `#anchor` gives a blank image. Use `?only=` plus a tall
  window instead.
- Crop the empty space off the bottom at the **full 1700 px width**
  (System.Drawing). A narrower crop cuts off `grid--pair` right columns.
- Table mode is dark in both themes **on purpose**.
- Anything that ships `hidden` (sheets, menus, dialogs) isn't in the shot.
  Say so rather than reporting it missing.

## B. Built React app (real data, real CSS chunking)

The Vite dev server lies about CSS order, because production splits CSS into
chunks. Always render a **build**.

1. Bring up the seeded stack: `make journeys-up` (http://localhost:8099,
   seeded identities in `webapp/frontend/e2e/identities.json`). Tear it down
   with `make journeys-down` only if you brought it up.
2. Write a temporary spec, `webapp/frontend/e2e/_shots.spec.js`, that uses the
   `signInAs` fixture from `fixtures.js`. For each route, theme and width,
   grow the viewport to `.book__main`'s `scrollHeight` (the shell scrolls
   inside it, so `fullPage` crops), then `page.screenshot`. Save the shots in
   test output and `docker cp` them out, the way `scripts/journeys.sh` does.
   Run it with `QB_E2E_DEV=1 sh scripts/journeys.sh --grep SHOTS`. **Delete
   the spec afterwards.**
3. **Phones:** use Playwright only, at 390×844, and record
   `document.documentElement.clientWidth` and `scrollWidth` (overflow means
   `scrollWidth > clientWidth`). A headless Edge `--window-size` below about
   500 px on Windows is silently clamped and cropped, so it isn't evidence.
4. Use a fresh browser context per shot. The PWA service worker otherwise
   answers the second navigation with the app shell.

## Look at every shot

Open each PNG and compare it against another built page's title and heading
scale. Check plurals, empty states, contradictions between counts and lists,
contrast in light mode, and clipping at the right edge. Report suspicions
even when you're unsure; the orchestrator decides.
