// The two npm audit gates (#1674): scripts/check_npm_audit.mjs (the daily
// sweep) and webapp/frontend/scripts/audit-allowlist.mjs (the merge gate).
// A stub `npm` stands in for the registry.
//
//   node --test "scripts/tests/*.test.mjs"
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";

const DAILY = fileURLToPath(new URL("../check_npm_audit.mjs", import.meta.url));
const MERGE = fileURLToPath(
  new URL("../../webapp/frontend/scripts/audit-allowlist.mjs", import.meta.url),
);

const dir = mkdtempSync(join(tmpdir(), "npm-audit-"));
after(() => rmSync(dir, { recursive: true, force: true }));

const CLEAN = { auditReportVersion: 2, vulnerabilities: {}, metadata: { vulnerabilities: {} } };
const FOUND = {
  ...CLEAN,
  vulnerabilities: {
    leftpad: {
      name: "leftpad",
      severity: "high",
      via: [
        {
          name: "leftpad",
          severity: "high",
          title: "Pads too far",
          url: "https://github.com/advisories/GHSA-aaaa-bbbb-cccc",
        },
      ],
    },
  },
};
// What npm 11 prints when the registry does not answer (exit 1).
const OFFLINE = {
  message: "request to https://registry.npmjs.org/-/npm/v1/security/audits/quick failed",
  error: { summary: "audit endpoint returned an error", detail: "" },
};

function daily(report, exit) {
  writeFileSync(join(dir, "out.json"), JSON.stringify(report));
  writeFileSync(join(dir, "npm"), `#!/bin/sh\ncat "${join(dir, "out.json")}"\nexit ${exit}\n`, {
    mode: 0o755,
  });
  const env = { ...process.env, PATH: `${dir}${delimiter}${process.env.PATH}` };
  return spawnSync(process.execPath, [DAILY], { cwd: dir, env, encoding: "utf8" });
}

function merge(report) {
  writeFileSync(join(dir, "audit.json"), JSON.stringify(report));
  return spawnSync(process.execPath, [MERGE], { cwd: dir, encoding: "utf8" });
}

test("a clean report passes both gates", () => {
  assert.equal(daily(CLEAN, 0).status, 0);
  assert.equal(merge(CLEAN).status, 0);
});

test("a high advisory fails both gates", () => {
  const swept = daily(FOUND, 1);
  assert.equal(swept.status, 1);
  assert.match(swept.stderr, /GHSA-aaaa-bbbb-cccc/);
  const gated = merge(FOUND);
  assert.equal(gated.status, 1);
  assert.match(gated.stderr, /GHSA-aaaa-bbbb-cccc/);
});

test("an audit npm could not run is not a clean one", () => {
  const swept = daily(OFFLINE, 1);
  assert.equal(swept.status, 2);
  assert.match(swept.stderr, /did not run: audit endpoint returned an error/);
  const gated = merge(OFFLINE);
  assert.equal(gated.status, 1);
  assert.match(gated.stderr, /did not run: audit endpoint returned an error/);
});

test("JSON that is not an audit report is not a clean one", () => {
  for (const odd of [{}, null, { vulnerabilities: {} }]) {
    assert.equal(daily(odd, 0).status, 2);
    assert.equal(merge(odd).status, 1);
  }
});
