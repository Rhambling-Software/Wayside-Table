// What is already wrong, page by page, and who is going to fix it (#726).
//
// The rule from #726 is that an axe scan on every page a journey visits fails
// the run on a WCAG 2.2 AA violation. The harness lands *before* the lanes that
// rebuild the pages it walks, and those pages do have violations — all of them
// contrast, all of them in the pre-redesign palette that lane 0's design system
// replaces.
//
// Two bad answers were available. Turning the scan advisory would make the gate
// decorative on the day it was introduced. Re-colouring the old pages by hand
// would be churn on markup lanes 1 to 3 delete outright, decided by eye, with
// no way to check the pages a journey does not yet visit.
//
// So: a baseline that is a **list with owners and a ceiling**, not a switch.
// Every entry names the page, what is wrong, how many elements it is allowed to
// be wrong on, and the lane whose rebuild removes it.
//
// ## An element list, and why not a count
//
// A tolerated violation must report **only elements this file names**. One that
// has grown an element fails, which is what stops a baseline becoming a
// blanket.
//
// A count ceiling was tried instead, because exact selectors churn: lane 1 put
// the shell around Home without touching Home, and axe's generated selectors
// moved anyway (`.justify-between.gap-3.items-center > …` became
// `.gap-3.justify-between[data-discover="true"] > …` — the same role pill,
// failing for the same reason, spelled differently because an ancestor
// changed). Counting was stable against that and it hid a real bug within one
// run: with the account menu open, the "New Campaign" button is covered and
// drops out of the scan while `.menu__name` — a genuine new contrast failure in
// the design system — takes its place. Three of at most four, green, defect
// invisible.
//
// So the list is the gate, and the churn is paid for honestly: when the markup
// around a known-bad element moves, somebody re-reads the list. That is a small
// edit with a message that names the page; the alternative is a gate that
// certifies nothing.
//
// Several spellings of the same element may be listed together — a page scanned
// twice (once plain, once with an overlay open) legitimately reports different
// selectors for it.
//
// Removing an entry is the deliverable. Set QB_E2E_STRICT_A11Y=1 to run with the
// baseline ignored — how a lane checks whether its page is clean yet:
//
//   make journeys ARGS="--grep J0"                        # the gate
//   QB_E2E_STRICT_A11Y=1 make journeys ARGS="--grep J0"   # the target
//
// Keys are URL pathnames. A path with no entry tolerates nothing, which is what
// every page built on the design system should stay at — and, as of lane 1,
// what the whole shell already is: the app bar, the Contents, the bell, the
// account menu and the footer add no violation of their own on any of the three
// projects, scanned open as well as closed.

// Two kinds of entry, and the difference is the point:
//
//   kind: "legacy"  a page the redesign has not reached yet. It is *expected*
//                   to fail and a lane will delete the markup outright.
//   kind: "bug"     a defect in code that has already been built to the bar.
//                   Not debt, not furniture: something to fix, with an issue.
//                   Printed as BUG on every run so it cannot go quiet.
//
// `nodes` is the list of elements the rule is allowed to fire on: axe's CSS
// selector as a string, or a RegExp when the selector is generated and cannot
// be written down (React's `useId` produces `#_r_e_` and friends, which move
// with the component tree).
//
// The key is a URL pathname, or "*" for something the shell puts on every page.

export const A11Y_BASELINE = {
  // ── The shell, on every signed-in page ───────────────────────────────────
  "*": [
    {
      kind: "bug",
      rule: "aria-required-children",
      // The panel's only selector is its React `useId`, so it is matched by
      // shape. Nothing else on these pages carries a bare generated id.
      nodes: [/^#_r_[a-z0-9_]*$/],
      owner:
        "BUG in src/ui/Menu/index.jsx (lane 0, #364) — found by this harness " +
        "on its first run against lane 1's shell; needs an issue",
      // `Menu` renders `role="menu"` around a plain `div.menu__scroll`, and
      // AccountMenu adds `div.menu__me` (the identity block) and
      // `div.menu__theme` (a Segmented radio group) inside it. ARIA allows a
      // `menu` only `menuitem`/`menuitemradio`/`menuitemcheckbox`, `group` and
      // `separator`; a bare div is `generic` and is not one of them, so axe
      // reports it critical. `MenuGroup`'s `role="none"` list is fine — that is
      // the accepted pass-through — so the wrapper is the whole of it for most
      // menus, and the identity/theme blocks are a second, real question for
      // AccountMenu: a radio group genuinely does not belong inside a menu.
      //
      // Affects every `Menu` consumer, not only the account one, so it is keyed
      // "*" rather than per page. Seen on the `desktop` and `keyboard` projects;
      // the phone has no menu at all, because the account rows ride in the
      // Contents sheet's `nav` there.
    },
  ],

  // Pre-redesign login page (src/pages/Login.jsx). The two guide links are
  // indigo-500 on white at 12px — 3.7:1 against a 4.5:1 requirement. Outside
  // the shell: a signed-out visitor never sees the frame.
  // Removed by: lane 2 (setup and sign in, #728).
  "/login": [
    {
      kind: "legacy",
      rule: "color-contrast",
      nodes: ['a[href$="player"]', 'a[href="/help/gm"]'],
      owner: "lane 2 (#728) rebuilds the signed-out pages",
    },
  ],

  // Home, still the pre-redesign src/pages/Dashboard.jsx inside lane 1's frame
  // (the build plan's rollout rule, §2 — the navigation was replaced, the page
  // was not). All four are the page's own:
  //   .bg-indigo-600            the "New Campaign" button — 2.74:1
  //   .rounded-full.px-2\.5…    the GM/player role pills, twice — 1.8:1, 1.86:1
  //   .mt-0\.5                  the "Next session in …" link — 2.99:1
  // Removed by: lane 1's Home PR (#727), which replaces this page.
  "/dashboard": [
    {
      kind: "legacy",
      rule: "color-contrast",
      nodes: [
        ".bg-indigo-600",
        ".min-w-0.gap-2.items-center > .rounded-full.px-2\\.5.py-0\\.5",
        '.gap-3.justify-between[data-discover="true"] > .rounded-full.px-2\\.5.py-0\\.5',
        ".mt-0\\.5",
        // …and `.menu__name`, which is *not* Home's. See the entry below; it is
        // listed here only because the two scans of this page share one rule
        // and axe reports one violation object per rule.
        ".menu__name",
      ],
      owner:
        "lane 1 (#727) rebuilds Home — except .menu__name, which is the BUG " +
        "below",
    },
  ],
};

// A second contrast failure lives in the account menu itself and is a design
// system defect, not Home's. It cannot be its own entry, because axe reports
// one violation object per rule per scan and it arrives inside the same
// `color-contrast` object as Home's three; so it is listed above and named
// here, where a reader looking for bugs will find it:
//
//   BUG  `.menu__name` — the person's own name at the top of the account menu,
//        #eaf0fb on #ffffff: **1.14:1**, which is not "low contrast", it is
//        invisible. The cause is one missing declaration: `.menu` (src/ui/Menu/
//        Menu.css) sets `background: var(--paper-raised)` and no `color`, and
//        the panel is a descendant of `.appbar`, which sets `color:
//        var(--chrome-ink)` (#eaf0fb, the ink for the *dark* chrome). The rows
//        set their own colour, so only the name and the pronouns inherit it.
//        `color: var(--ink)` on `.menu` is the whole fix. Lane 0, #364.
//        Found by this harness on its first run against lane 1's shell; needs
//        an issue, with the one above.
//
// If a lane splits these apart — by fixing `.menu__name`, which is the point —
// the list above loses a line and this note goes with it.

/**
 * Split *violations* into the ones this page is allowed to still have and the
 * ones that fail the run.
 *
 * Tolerated when an entry for this path names the same rule **and** every
 * element the violation reports is one that entry names. Everything else
 * fails, including a rule this page has no entry for at all.
 */
export function splitViolations(pathname, violations, { strict = false } = {}) {
  if (strict) return { failing: violations, tolerated: [] };

  // "*" first: the shell's entries apply wherever the journey is.
  const entries = [...(A11Y_BASELINE["*"] ?? []), ...(A11Y_BASELINE[pathname] ?? [])];
  const failing = [];
  const tolerated = [];

  const allows = (entry, node) =>
    entry.nodes.some((allowed) =>
      allowed instanceof RegExp ? allowed.test(node) : allowed === node,
    );

  for (const violation of violations) {
    const nodes = violation.nodes.map((node) => node.target.join(" "));
    const entry = entries.find(
      (candidate) =>
        candidate.rule === violation.id &&
        nodes.every((node) => allows(candidate, node)),
    );
    if (entry) {
      tolerated.push({
        kind: entry.kind ?? "legacy",
        rule: violation.id,
        nodes,
        owner: entry.owner,
      });
    } else {
      failing.push(violation);
    }
  }

  return { failing, tolerated };
}
