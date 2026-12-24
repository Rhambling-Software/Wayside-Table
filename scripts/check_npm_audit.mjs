#!/usr/bin/env node
/**
 * npm audit with an explicit, reviewable allowlist.
 *
 * `npm audit` has no native ignore mechanism, and the alternatives are both
 * bad: `--audit-level=critical` hides every high finding including real ones,
 * and pulling in audit-ci/better-npm-audit adds a dependency to the thing whose
 * job is auditing dependencies. So this reads `npm audit --json`, drops
 * advisories listed in scripts/npm-audit-allowlist.json, and fails on anything
 * left.
 *
 * The point is that the audit job stays a meaningful signal. A permanently-red
 * scheduled job is worse than no job — it teaches you to ignore the thing that
 * would tell you about the next real vulnerability (#282).
 *
 * Usage:  node scripts/check_npm_audit.mjs [--omit=dev]
 * Run from the directory containing package.json (webapp/frontend).
 *
 * Exit codes: 0 = clean or fully allowlisted, 1 = un-allowlisted advisory
 * found, 2 = the audit itself could not be run or parsed (never treated as a
 * pass — a broken audit must not look like a clean one).
 */

import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ALLOWLIST_PATH = join(
  dirname(fileURLToPath(import.meta.url)),
  "npm-audit-allowlist.json",
);

function loadAllowlist() {
  try {
    const raw = JSON.parse(readFileSync(ALLOWLIST_PATH, "utf8"));
    return new Map((raw.allow ?? []).map((e) => [e.id, e]));
  } catch (err) {
    console.error(`Could not read ${ALLOWLIST_PATH}: ${err.message}`);
    process.exit(2);
  }
}

function runAudit(extraArgs) {
  const args = ["audit", "--json", ...extraArgs];
  try {
    // npm audit exits non-zero when it finds anything, so a throw here is the
    // normal case — the JSON we want is still on stdout.
    return execFileSync("npm", args, { encoding: "utf8", shell: process.platform === "win32" });
  } catch (err) {
    if (typeof err.stdout === "string" && err.stdout.trim()) return err.stdout;
    console.error(`npm ${args.join(" ")} produced no parseable output.`);
    console.error(err.stderr || err.message);
    process.exit(2);
  }
}

/** Collect {id, name, severity, title} for every advisory in the report. */
function collectAdvisories(report) {
  const found = new Map();
  for (const [name, vuln] of Object.entries(report.vulnerabilities)) {
    for (const via of vuln.via ?? []) {
      // A string `via` is an indirection to another vulnerable package; the
      // advisory object it points at is reported under that package's own
      // entry, so skipping here doesn't lose anything.
      if (typeof via !== "object" || !via.url) continue;
      const id = via.url.split("/").pop();
      if (!found.has(id)) {
        found.set(id, {
          id,
          name: via.name ?? name,
          severity: via.severity ?? vuln.severity,
          title: via.title ?? "(no title)",
        });
      }
    }
  }
  return [...found.values()];
}

const extraArgs = process.argv.slice(2);
const label = extraArgs.length ? `npm audit ${extraArgs.join(" ")}` : "npm audit";
const allowlist = loadAllowlist();

let report;
try {
  report = JSON.parse(runAudit(extraArgs));
} catch (err) {
  console.error(`Could not parse npm audit JSON: ${err.message}`);
  process.exit(2);
}

// When npm cannot reach the registry it still prints JSON: an `error`, and no
// `vulnerabilities`. Read as a report that is a clean one (#1674).
if (report?.error || !report?.vulnerabilities || !report?.metadata) {
  const why = report?.error?.summary || report?.message || "it holds no report";
  console.error(`${label} did not run: ${why}`);
  process.exit(2);
}

const advisories = collectAdvisories(report);
const blocking = advisories.filter((a) => !allowlist.has(a.id));
const allowed = advisories.filter((a) => allowlist.has(a.id));

console.log(`── ${label} ──`);

for (const a of allowed) {
  const entry = allowlist.get(a.id);
  console.log(`  ALLOWED  ${a.id}  ${a.name}  (${a.severity})`);
  console.log(`           reviewed ${entry.added}, re-check by ${entry.review_by}`);
}

if (blocking.length === 0) {
  console.log(
    allowed.length
      ? `\n✅ No un-allowlisted advisories (${allowed.length} allowlisted).`
      : "\n✅ No advisories.",
  );
  process.exit(0);
}

console.error(`\n❌ ${blocking.length} un-allowlisted advisor${blocking.length === 1 ? "y" : "ies"}:\n`);
for (const a of blocking) {
  console.error(`  ${a.severity.toUpperCase().padEnd(8)} ${a.id}  ${a.name}`);
  console.error(`           ${a.title}`);
  console.error(`           https://github.com/advisories/${a.id}`);
}
console.error(
  "\nFix the dependency, or — only if the vulnerable code path genuinely cannot be\n" +
    "reached here — add an entry to scripts/npm-audit-allowlist.json explaining why.",
);
process.exit(1);
