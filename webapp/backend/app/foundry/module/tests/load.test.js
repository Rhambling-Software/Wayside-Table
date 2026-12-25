// Foundry loads scripts/main.js and nothing else: a syntax error, a missing
// file or a missing export anywhere under it leaves every GM with a dead module
// (#1774).

import { test, after } from "node:test";
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// config.js is written by the backend per server, so load a copy that has one.
const dir = mkdtempSync(join(tmpdir(), "qb-module-"));
after(() => rmSync(dir, { recursive: true, force: true }));

test("main.js loads and registers its settings and keybinding at init", async () => {
  cpSync(fileURLToPath(new URL("../scripts", import.meta.url)), dir, { recursive: true });
  writeFileSync(join(dir, "package.json"), '{"type":"module"}');
  writeFileSync(join(dir, "config.js"), 'export const QB = { server: "wss://example.test/ws", origin: "https://example.test", version: "0.0.0" };\n');

  const hooks = [];
  const settings = [];
  const keys = [];
  globalThis.Hooks = { once: (name, fn) => hooks.push([name, fn]), on: () => {} };
  globalThis.foundry = { applications: { api: { ApplicationV2: class {}, HandlebarsApplicationMixin: (Base) => class extends Base {} } } };
  globalThis.game = {
    settings: { register: (_ns, key) => settings.push(key), registerMenu: (_ns, key) => settings.push(key) },
    keybindings: { register: (_ns, key) => keys.push(key) },
    i18n: { localize: (key) => key, format: (key) => key },
  };

  await import(pathToFileURL(join(dir, "main.js")).href);
  assert.ok(hooks.some(([name]) => name === "ready"));
  for (const [name, fn] of hooks) if (name === "init") fn();

  assert.deepEqual(settings, ["token", "campaign", "connect"]);
  assert.deepEqual(keys, ["bookmark"]);
});
