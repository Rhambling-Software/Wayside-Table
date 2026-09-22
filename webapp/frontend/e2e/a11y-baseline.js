// What is already wrong, page by page, and who is going to fix it (#726).
//
// The rule from #726 is that an axe scan on every page a journey visits fails
// the run on a WCAG 2.2 AA violation. The harness lands *before* the lanes that
// rebuild those pages, and the pages it lands on are the pre-redesign ones —
// which do have violations, all of them contrast, all of them in the old
// palette that lane 0's design system replaces.
//
// Two bad answers were available. Turning the scan advisory would make the gate
// decorative on the day it was introduced. Re-colouring the old pages by hand
// would be churn on markup lanes 1 to 3 delete outright, decided by eye, with
// no way to check the pages a journey does not yet visit.
//
// So: a baseline that is a **list with owners**, not a switch. Every entry names
// the page, the exact nodes, and the lane whose rebuild removes it. Anything not
// on the list fails, including a new violation of the same rule on the same page
// — a tolerated entry has to match its recorded nodes exactly, so markup that
// moves is re-examined rather than silently covered.
//
// Removing an entry is the deliverable. Set QB_E2E_STRICT_A11Y=1 to run with the
// baseline ignored, which is how a lane checks whether its page is clean yet:
//
//   make journeys ARGS="--grep J0"                  # the gate
//   QB_E2E_STRICT_A11Y=1 make journeys ARGS="--grep J0"   # the target
//
// Keys are URL pathnames. A path with no entry tolerates nothing, which is what
// every page built on the design system should stay at.

export const A11Y_BASELINE = {
  // Pre-redesign login page (src/pages/Login.jsx). The two guide links are
  // indigo-500 on white at 12px — 3.7:1 against a 4.5:1 requirement.
  // Removed by: lane 2 (setup and sign in, #728).
  "/login": [
    {
      rule: "color-contrast",
      nodes: ['a[href$="player"]', 'a[href="/help/gm"]'],
      owner: "lane 2 (#728) rebuilds the signed-out pages",
    },
  ],

  // Pre-redesign dashboard (src/pages/Dashboard.jsx) and the nav bar above it.
  //   .bg-indigo-600            the "New Campaign" button, white on indigo-600
  //   .rounded-full.px-2\.5…    the GM/player role pills on each campaign card
  //   .mt-0\.5                  the "Next session in …" link, indigo-400
  // Removed by: lane 1 (the shell and Home, #727), which replaces this page
  // with the design system's own surfaces.
  "/dashboard": [
    {
      rule: "color-contrast",
      nodes: [
        ".bg-indigo-600",
        ".min-w-0.gap-2 > .rounded-full.px-2\\.5.py-0\\.5",
        ".justify-between.gap-3.items-center > .rounded-full.px-2\\.5.py-0\\.5",
        ".mt-0\\.5",
      ],
      owner: "lane 1 (#727) rebuilds Home and the shell",
    },
  ],
};

/**
 * Split *violations* into the ones this page is allowed to still have and the
 * ones that fail the run.
 *
 * A violation is tolerated only when an entry for this path names the same rule
 * **and** every node it reports is one the entry recorded. A violation that has
 * grown a node is therefore a failure, which is the property that stops a
 * baseline turning into a blanket.
 */
export function splitViolations(pathname, violations, { strict = false } = {}) {
  if (strict) return { failing: violations, tolerated: [] };

  const entries = A11Y_BASELINE[pathname] ?? [];
  const failing = [];
  const tolerated = [];

  for (const violation of violations) {
    const nodes = violation.nodes.map((node) => node.target.join(" "));
    const entry = entries.find(
      (candidate) =>
        candidate.rule === violation.id &&
        nodes.every((node) => candidate.nodes.includes(node)),
    );
    if (entry) {
      tolerated.push({ rule: violation.id, nodes, owner: entry.owner });
    } else {
      failing.push(violation);
    }
  }

  return { failing, tolerated };
}
