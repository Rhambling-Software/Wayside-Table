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
//
// ## What has gone from this file, and when
//
// **Both `kind: "bug"` entries, and `/dashboard`** — lane 1's Home PR (#727).
// The two bugs this harness found on its first run were fixed by #745/#747:
// `Menu` no longer puts a bare `div` inside its `role="menu"` (the identity
// block sits outside it and the theme strip is a `group` of `menuitemradio`s),
// and `.menu` sets `color: var(--ink)` so the person's own name is no longer
// #eaf0fb on white at 1.14:1. `/dashboard` is Home now, built on the design
// system, and `/campaigns/new` beside it: neither has an entry, which is the
// state to keep them in. That left one entry in this file, and lane 2 took it.
//
// **`/login`, and with it the last entry** — lane 2's public pages PR (#728).
// The two guide links were indigo-500 on white at 12px, and the page they were
// on is gone: sign in is built on the design system now (PUB-1), and the front
// door (`/`) and sign-in failed (`/auth-error`) arrived beside it. The one
// guide link that is left is `--accent` on `--paper` — 6.9:1 in light, and the
// line it sits in is `--ink-faint` at 5.5:1. Scanned clean on both viewport
// shapes and in both colour schemes, on all three pages.
//
// **So this file is empty, and that is the state to keep it in.** An entry
// here is a named lane's promise to come back and delete it. A page with
// nobody to name is not debt, it is a bug, and it belongs in the tracker and
// in the code — not in a list that makes the gate quieter.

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
// The key is a URL pathname, "*" for something the shell puts on every page,
// or a **pattern** — react-router's own `:param` spelling, the one every route
// in `App.jsx` already uses (`/campaigns/:id/planning`) — for a page whose
// address carries a per-run id or UUID a literal key could never match. A
// pattern matches one path segment per `:name`; `/campaigns/:id` matches
// `/campaigns/3f2a…` but not `/campaigns/3f2a…/planning`. Looked up in this
// order for a given pathname: the exact key, then the first pattern key (in
// the order this object declares them) whose shape matches. "*" is not part
// of that fallback chain — it is layered on in addition, always, because a
// shell-wide entry is not about which page you're on.
//
// **Every entry must name the issue that clears it**, inside `owner` — e.g.
// `owner: "lane 2 (#728) rebuilds the signed-out pages"`. Enforced below: a
// commit that adds an entry with no `#<number>` in its `owner` fails every
// test file that imports this module, at import time, rather than quietly
// keeping a violation nobody is on the hook for.

// Empty since lane 2 (#728), and the machinery above is kept for the lane that
// next needs it rather than deleted with the last entry — the redesign has
// five lanes still to land on pages a journey walks.
export const A11Y_BASELINE = {};

const ISSUE_REF = /#\d+/;

// Fails the moment this module loads — before any test runs — rather than
// letting an unnamed entry sit quietly tolerated. `owner` already doubles as
// the human-readable reason (`console.warn` in fixtures.js prints it
// verbatim); this only adds the requirement that somewhere in that text is
// the issue whose lane is on the hook for the entry.
for (const [key, entries] of Object.entries(A11Y_BASELINE)) {
  for (const entry of entries) {
    if (!ISSUE_REF.test(entry.owner ?? "")) {
      throw new Error(
        `a11y-baseline: the "${key}" entry for rule "${entry.rule}" names no ` +
          `issue in its owner text. Every entry must name the issue that ` +
          `clears it, e.g. owner: "lane 2 (#728) rebuilds the signed-out pages".`,
      );
    }
  }
}

/** Whether `key` is a `:param` pattern rather than an exact pathname or "*". */
function isPattern(key) {
  return key !== "*" && key.includes(":");
}

/** Compile a `:param` pattern into a RegExp matching one path segment per param. */
function patternRegExp(pattern) {
  const body = pattern
    .split("/")
    .map((segment) =>
      segment.startsWith(":") ? "[^/]+" : segment.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"),
    )
    .join("/");
  return new RegExp(`^${body}$`);
}

/**
 * The entries specific to `pathname`: its own exact key if `A11Y_BASELINE`
 * has one, else the first pattern key (declaration order) whose shape
 * matches, else none. "*" is handled separately in `splitViolations` — it is
 * not part of this fallback.
 */
function pageEntries(pathname) {
  if (Object.prototype.hasOwnProperty.call(A11Y_BASELINE, pathname)) {
    return A11Y_BASELINE[pathname];
  }
  for (const [key, entries] of Object.entries(A11Y_BASELINE)) {
    if (isPattern(key) && patternRegExp(key).test(pathname)) return entries;
  }
  return [];
}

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

  // "*" always applies, in addition to whatever this page matched — see the
  // header note above.
  const entries = [...(A11Y_BASELINE["*"] ?? []), ...pageEntries(pathname)];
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
