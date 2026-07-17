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
// On react-hooks: `rules-of-hooks` and `exhaustive-deps` are enabled explicitly
// rather than by spreading the plugin's `recommended` preset. As of
// eslint-plugin-react-hooks v7 that preset also turns on the React Compiler
// rule set (static-components, use-memo, immutability, purity,
// set-state-in-effect, ...), mostly at "error". Adopting those is a separate,
// much larger piece of work and is deliberately out of scope here.

import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";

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
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
    },
  },
  {
    // Tests run under vitest on Node, so they also get Node globals on top of
    // the browser/jsdom ones.
    files: ["src/**/*.test.{js,jsx}", "src/test/**/*.{js,jsx}"],
    languageOptions: {
      globals: { ...globals.browser, ...globals.node, ...vitestGlobals },
    },
  },
];
