// scripts/node_tests.sh: a run that finds no tests is a failure (#1674).
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";

const SCRIPT = fileURLToPath(new URL("../node_tests.sh", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "node-tests-"));
after(() => rmSync(dir, { recursive: true, force: true }));

function run(glob) {
  // Set, it makes the inner runner report to this one instead of running alone.
  const { NODE_TEST_CONTEXT: _, ...env } = process.env;
  return spawnSync("sh", [SCRIPT, glob], { cwd: dir, env, encoding: "utf8" });
}

test("no matching test file fails", () => {
  const got = run("none/*.test.mjs");
  assert.equal(got.status, 1);
  assert.match(got.stderr, /No tests ran/);
});

test("a passing test passes and a failing one fails", () => {
  const body = (ok) => `import { test } from "node:test";\ntest("t", () => { if (!${ok}) throw 1; });\n`;
  writeFileSync(join(dir, "good.test.mjs"), body(true));
  assert.equal(run("good.test.mjs").status, 0);
  writeFileSync(join(dir, "bad.test.mjs"), body(false));
  assert.notEqual(run("bad.test.mjs").status, 0);
});
