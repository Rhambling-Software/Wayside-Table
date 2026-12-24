// CI production-dependency audit gate with a targeted advisory allowlist.
//
// `npm audit` has no native way to exclude a single advisory, so this reads
// `npm audit --json` and fails ONLY on high/critical advisories that are not
// allowlisted below. A genuinely new high/critical vuln still fails the build.
//
// Allowlist — remove an entry the moment a fix ships (Renovate will bump it):
//   GHSA-qwww-vcr4-c8h2  react-router "RSC Mode CSRF Bypass" (react-router
//     7.12.0–8.2.0). This is a client-side SPA and does not use React Server
//     Components / RSC mode, so the advisory does not apply; no patched
//     react-router release exists yet (latest is still in-range).
//
// Usage (from webapp/frontend):
//   npm audit --omit=dev --json > audit.json || true
//   node scripts/audit-allowlist.mjs
import { readFileSync } from "node:fs";

const ALLOWLIST = new Set(["GHSA-qwww-vcr4-c8h2"]);
const BLOCKING = new Set(["high", "critical"]);

let audit;
try {
  audit = JSON.parse(readFileSync("audit.json", "utf8"));
} catch (err) {
  console.error(`Could not read/parse audit.json: ${err.message}`);
  process.exit(1);
}

// When npm cannot reach the registry it still prints JSON: an `error`, and no
// `vulnerabilities`. Read as a report that is a clean one, so a broken audit
// would pass (#1674).
if (audit?.error || !audit?.vulnerabilities || !audit?.metadata) {
  const why = audit?.error?.summary || audit?.message || "it holds no report";
  console.error(`npm audit did not run: ${why}`);
  process.exit(1);
}

const offending = [];
for (const vuln of Object.values(audit.vulnerabilities)) {
  for (const via of vuln.via || []) {
    if (typeof via !== "object" || !BLOCKING.has(via.severity)) continue;
    const id = (via.url || "").match(/GHSA-[a-z0-9-]+/i)?.[0] || via.title || "unknown";
    if (!ALLOWLIST.has(id)) {
      offending.push(`${via.name || vuln.name}: ${id} (${via.severity})`);
    }
  }
}

if (offending.length) {
  console.error("High/critical advisories not on the allowlist:");
  for (const line of [...new Set(offending)]) console.error(`  - ${line}`);
  process.exit(1);
}
console.log("Audit clean (no unallowlisted high/critical advisories).");
