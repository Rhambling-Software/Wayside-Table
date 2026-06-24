// Flat ESLint config (ESLint 10).
//
// Intentionally dependency-free: only `eslint` itself is installed, so this
// avoids pulling @eslint/js or eslint-plugin-react (which would require
// regenerating package-lock.json). Espree — ESLint's default parser — handles
// JSX via ecmaFeatures.jsx, so no extra parser is needed either.
//
// The rule set is deliberately lean. The "error" rules are all AST-based checks
// that cannot false-positive on valid code, so they make a safe merge gate.
// `no-undef`/`no-unused-vars` are "warn" so an incomplete globals list (below)
// never fails CI; tighten them once @eslint/js + the React plugins are added.

const browserGlobals = {
  window: "readonly",
  document: "readonly",
  navigator: "readonly",
  console: "readonly",
  fetch: "readonly",
  localStorage: "readonly",
  sessionStorage: "readonly",
  location: "readonly",
  history: "readonly",
  URL: "readonly",
  URLSearchParams: "readonly",
  FormData: "readonly",
  Headers: "readonly",
  Request: "readonly",
  Response: "readonly",
  AbortController: "readonly",
  Event: "readonly",
  CustomEvent: "readonly",
  setTimeout: "readonly",
  clearTimeout: "readonly",
  setInterval: "readonly",
  clearInterval: "readonly",
  requestAnimationFrame: "readonly",
  cancelAnimationFrame: "readonly",
  alert: "readonly",
  confirm: "readonly",
  structuredClone: "readonly",
};

// The source carries `// eslint-disable-next-line react-hooks/exhaustive-deps`
// directives. Without eslint-plugin-react-hooks installed, ESLint errors on the
// unknown rule reference ("Definition for rule ... was not found"). Registering
// a no-op stub plugin makes those directives resolve so they don't fail the
// build. Swap this for the real plugin once it's added to package.json.
const reactHooksStub = {
  rules: {
    "exhaustive-deps": { create: () => ({}) },
    "rules-of-hooks": { create: () => ({}) },
  },
};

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

const errorRules = {
  "constructor-super": "error",
  "for-direction": "error",
  "no-class-assign": "error",
  "no-cond-assign": "error",
  "no-const-assign": "error",
  "no-debugger": "error",
  "no-dupe-args": "error",
  "no-dupe-class-members": "error",
  "no-dupe-keys": "error",
  "no-duplicate-case": "error",
  "no-func-assign": "error",
  "no-import-assign": "error",
  "no-invalid-regexp": "error",
  "no-self-assign": "error",
  "no-unreachable": "error",
  "no-unsafe-negation": "error",
  "use-isnan": "error",
  "valid-typeof": "error",
};

export default [
  {
    files: ["src/**/*.{js,jsx}"],
    plugins: { "react-hooks": reactHooksStub },
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: browserGlobals,
    },
    rules: {
      ...errorRules,
      "no-undef": "warn",
      "no-unused-vars": "warn",
    },
  },
  {
    files: ["src/**/*.test.{js,jsx}", "src/test/**/*.{js,jsx}"],
    languageOptions: {
      globals: { ...browserGlobals, ...vitestGlobals },
    },
  },
];
