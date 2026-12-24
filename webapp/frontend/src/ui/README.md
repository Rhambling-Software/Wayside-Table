# The design system (`src/ui/`)

The component library the redesign is built on: lane 0 of the v4.5.0 build (#364; the plan is
`docs/design/v4.5.0-build-plan.md` §3). Everything here is a port of the prototype's kit
(`tools/feedback-site/static/prototype/shared/`), so a component draws what the mockups draw.

## Rules

- **Tokens only.** Colours, faces, sizes and radii come from `tokens.css`; no component names a
  colour or a pixel size of its own. Tailwind reads the same tokens (`@theme inline` in
  `src/index.css`), so `bg-paper-raised` and `.card` agree.
- **The kit's class names.** A component's CSS is the prototype's CSS, with the prototype's
  class names (`.btn`, `.btn--primary`, `.banner`, `.menu__list` …), so the drawing and the
  build can be read side by side. Layout inside a page is Tailwind's job; a component's own
  shape is its stylesheet's.
- **Dark mode is `data-mode="dark"` on `<html>`**, applied by `theme.js`. Never `dark:` inside
  a component; the tokens change, the component does not.
- **Base type is scoped to `.qb`** (`base.css`), the class the new shell and the `/design` page
  put on their root, so the pages not yet rebuilt keep their own look until their lane replaces
  them.
- **Phone and desktop are one markup.** `AppShell` is a container (`container-name: app`), and
  the kit's `@container app (max-width: 640px)` decides what the bar, the Book and the Contents
  look like — never a `phone` prop or a `matchMedia` branch. A component that must differ on a
  phone renders both pieces and lets the query show one. `/design` draws the phone form by
  putting a state in a 390 px `.app` box.
- **Big screens are tokens too (D110).** The root size is fluid (`--type-root`: 16px to a
  1440px window, 20px at 2560), so anything in rems grows with the window and nothing under
  1440 moves; write widths in rems, not pixels. The frame, rail, aside and side-column
  widths, the measure (`--measure`, 78ch; `--measure-long`, 98ch) and the form column are
  tokens. The side-column breakpoint (1800px) is written once, in `tokens.css`, and sets
  switch tokens (`--cols`, `--side-shown`, `--side-flow`, `--two-up` …) that components
  read — so a page that needs a side column uses `Columns`, and never writes the media
  query itself.
- **The Book owns the `<main>`.** `Book` renders its children inside `<main class="book__main">`,
  so a page never adds a second one.
- **Accessibility is a rule, not a pass** (#367, WCAG 2.2 AA): roles and names on everything;
  a disabled control says why (`Button why`); busy and finished work is announced (`Busy`, `SaveState`, `Saved`);
  a control that leaves the page when pressed hands its focus on (`focusSoon`), or does not
  leave (`CopyButton`);
  status is never colour alone; focus is visible; touch targets are `--touch` (44 px) at
  minimum; no toasts.
- **The rules as code**: D12's tiers live in `Modal` (`tier="confirm" | "typed"`; tier one is a
  `Banner` with Undo), D22's leave guard is `useLeaveGuard`, D36's "a target only when it can
  work" is `Target`, D65's full-page stop is `Stop`, an error never destroys rendered content
  because sections sit in `SectionBoundary`, and every async call site goes through `useAsync`
  and draws `Busy` or a `Banner` with a next action.

## One folder per component

```
src/ui/Button/
  index.jsx        the component (named export)
  Button.css       its rules, the kit's class names
  states.jsx       every state, for the /design page
  Button.test.jsx  what it promises
```

`states.jsx` is the contract with the reference page, which collects every `src/ui/*/states.jsx`
with `import.meta.glob`:

```js
export default {
  title: "Button",
  blurb: "One line on what it is for.",
  states: [{ name: "Primary", note: "optional", render: () => <Button variant="primary">Save</Button> }],
};
```

A state is a still, like the prototype's: show the thing in that state, not a playground.

## The frame

`src/shell/` is the one thing in the app built entirely out of this library: `AppFrame` is the
layout route every signed-in page renders inside (lane 1, #727). It is where a component's props
are met with real data — the Contents' entries and which one is current (`useContents.js`), the
bell's count, the search box, the live bar — and it is the file to open when a lane adds a
chapter to the Contents. Two things about it are this library's business:

- **`.qb` is on each chrome piece, never on the frame's root.** The base type is scoped to `.qb`
  (above) so the pages not yet rebuilt keep their own look, and they all render inside `AppShell`
  now — which is why `AppShell` does not carry the class. It goes back on the day the last old
  page goes.
- **Nothing here knows about the router.** Every component draws a real `<a href>`, so `/design`
  can render the whole library with no router at all; the frame listens for the click on the
  chrome and hands it to react-router (`useChromeLinks.js`).

## The reference page

`/design`, open to anyone in the dev build and to server administrators only in production
(`DesignAccess` guards the route; anyone else gets the not-found page), renders every
component in every state in both themes and in Table mode. It is what the prototype's `look`
and `icons` pages are, inside the app. Run the dev server and open it; there is no Storybook.

## Adding an icon

Icons are data: `Icon/paths.js` is generated from the prototype's `icons.js`. Add the icon
there first (the review site's catalogue is the record), then re-run the extraction script
noted at the top of `paths.js`.
