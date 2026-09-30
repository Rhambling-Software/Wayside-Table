// Flat ESLint config (ESLint 10).
//
// This config is no longer dependency-free (#21). `@eslint/js`, `globals`, and
// `eslint-plugin-react-hooks` are real devDependencies now, which lets us drop
// two workarounds that used to live here:
//
//   1. The hand-maintained `browserGlobals` map, replaced by the `globals`
//      package. The old list was incomplete (no EventSource, FileReader, ...),
//      which is why `no-undef` could only be a warning.
//   2. The no-op `react-hooks` stub, which existed purely so the source's
//      `// eslint-disable-next-line react-hooks/exhaustive-deps` directives
//      resolved instead of erroring. Hooks rules were therefore never actually
//      enforced. The real plugin is wired up below.
//
// With accurate globals, `no-undef` and `no-unused-vars` now come from
// @eslint/js recommended at "error" — a real merge gate rather than noise.
//
// On react-hooks: the plugin's whole recommended preset is enabled (#182),
// which as of v7 means the React Compiler rule set as well — purity,
// set-state-in-effect, set-state-in-render, immutability, refs, globals,
// static-components, use-memo, preserve-manual-memoization, error-boundaries,
// and the rest — mostly at "error". These are lint rules about how components
// are written; whether to actually *run* the compiler on the build is a
// separate decision, and this config does not make it.
//
// `recommended-latest` rather than `recommended` because in v7 the two are
// flat configs with the same shape and the former is a strict superset (it
// also carries `void-use-memo`). The split dates from v5, when `recommended`
// was the eslintrc-style config; there is no legacy config left to be the
// alternative to, so the wider list is the one worth taking.
//
// `exhaustive-deps` is restated below at "warn" — the level the preset already
// picks — so the one rule here that is advisory rather than a gate says so at
// the point someone reads this file.

import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import jsxA11y from "eslint-plugin-jsx-a11y";

// The `globals` package has no vitest entry; these are the globals our suite
// relies on.
const vitestGlobals = {
  describe: "readonly",
  it: "readonly",
  test: "readonly",
  expect: "readonly",
  vi: "readonly",
  beforeAll: "readonly",
  afterAll: "readonly",
  beforeEach: "readonly",
  afterEach: "readonly",
};

export default [
  {
    // Global ignores. A failed journeys run (#726) leaves Playwright's HTML
    // report and its traces under e2e/, and the report bundles a minified copy
    // of Playwright's own trace viewer — thousands of `no-undef`s in a file
    // nobody wrote. Both directories are gitignored, but flat config does not
    // read .gitignore, so it has to be said here or `npm run lint` fails on the
    // machine of whoever just had a red run.
    ignores: ["e2e/playwright-report/**", "e2e/test-results/**"],
  },
  {
    files: ["src/**/*.{js,jsx}"],
    plugins: { "react-hooks": reactHooks },
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: globals.browser,
    },
    rules: {
      ...js.configs.recommended.rules,
      ...reactHooks.configs["recommended-latest"].rules,
      "react-hooks/exhaustive-deps": "warn",
    },
  },
  {
    // Accessibility (#367, WCAG 2.2 AA): the design system and what is built on
    // it are held to jsx-a11y's recommended set at "error". The pages not yet
    // rebuilt get the same rules at "warn", so a lane that replaces one starts
    // from a list rather than a surprise; the warnings go with the pages.
    files: ["src/**/*.{js,jsx}"],
    plugins: { "jsx-a11y": jsxA11y },
    rules: Object.fromEntries(
      Object.entries(jsxA11y.flatConfigs.recommended.rules).map(([k, v]) => [
        k,
        Array.isArray(v) ? ["warn", ...v.slice(1)] : "warn",
      ]),
    ),
  },
  {
    // `src/shell/` is the frame built out of the library (lane 1) and is held
    // to the library's own bar, not the old pages'. A page moves into this
    // block the day its lane rebuilds it, so the list is the redesign's
    // progress bar.
    files: [
      "src/ui/**/*.{js,jsx}",
      "src/shell/**/*.{js,jsx}",
      "src/pages/DesignReference.jsx",
      "src/pages/Front.jsx",
      "src/pages/AuthError.jsx",
      "src/pages/Login.jsx",
      "src/pages/JoinCampaign.jsx",
      "src/pages/PublicAnalytics.jsx",
      "src/pages/HelpPage.jsx",
      "src/pages/Accessibility.jsx",
      "src/pages/Privacy.jsx",
      "src/pages/Licences.jsx",
      "src/pages/NotFound.jsx",
      "src/pages/Crashed.jsx",
      // The two screens that are not routes but are rebuilt with the rest of
      // PUB-7: the crash boundary and the wait.
      "src/components/ErrorBoundary.jsx",
      "src/components/LoadingScreen.jsx",
      "src/pages/Home.jsx",
      "src/pages/NewCampaign.jsx",
      "src/pages/Profile.jsx",
      "src/pages/Notifications.jsx",
      "src/pages/Plan.jsx",
      "src/pages/ThisWeek.jsx",
      "src/pages/Sessions.jsx",
      // Lane 4 (#730): the session page as it is rebuilt, and the pieces it
      // shares with This week.
      "src/pages/session/**/*.{js,jsx}",
      "src/components/session/**/*.{js,jsx}",
      // Lane 11 (#737): the sheet page, held to the library's bar from its first
      // line.
      "src/pages/sheet/**/*.{js,jsx}",
    ],
    rules: jsxA11y.flatConfigs.recommended.rules,
  },
  {
    // Tests run under vitest on Node, so they also get Node globals on top of
    // the browser/jsdom ones.
    files: ["src/**/*.test.{js,jsx}", "src/test/**/*.{js,jsx}"],
    languageOptions: {
      globals: { ...globals.browser, ...globals.node, ...vitestGlobals },
    },
  },
  {
    // The end-to-end journeys suite (#726). It is Node, not the browser: the
    // specs run in the Playwright *runner* and drive a browser over a protocol,
    // so `document` and `window` are not in scope and `process` is.
    //
    // No Playwright globals to declare — `test` and `expect` are imported from
    // ./fixtures.js rather than injected, which is Playwright's own convention
    // and what lets `no-undef` stay an error here. The only thing this block
    // adds over the browser blocks above is Node's globals and the recommended
    // rules, so a typo in a spec is caught by the same lint job as a typo in a
    // component.
    files: ["e2e/**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: globals.node,
    },
    rules: js.configs.recommended.rules,
  },
];
