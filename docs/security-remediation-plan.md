# Quest Board Security Remediation Plan

## Summary

This document turns the security audit into an implementation plan. It assumes
the webapp and Discord bot are deployed as one overall application, but it does
not treat that co-deployment as a reason to collapse internal trust boundaries.
A compromise in the bot should not automatically expose all campaign data,
filesystem operations, or downstream AI service credentials.

Target posture: **balanced migration**.

That means:

- fix the current high-risk issues first
- preserve compatibility where it is low-risk to do so
- use explicit transitional steps where an immediate cutover would be too disruptive

Recommended implementation order:

1. Platform-link hardening and schema migration
2. Audio and backup path validation
3. Outbound URL validation and bot secret scoping
4. Rate limiting and operational tightening

---

## 1. Platform Link Trust Model

### Goal

Remove the current ability for any authenticated user to claim an arbitrary
Discord account ID and have the bot trust that claim for actions such as voting,
attendance, notes, and transcript feedback.

### Current Risk

Today the normal user profile flow accepts arbitrary Discord IDs. Bot-facing
routes then resolve users by `platform_user_id` and proceed without requiring a
verified link. This creates an impersonation path inside the application even if
the bot and webapp are co-hosted.

### Target Behavior

- Discord linking becomes token-verified only for normal users.
- Normal users can no longer manually enter a Discord ID in the profile UI.
- Bot actions that depend on Discord identity require a verified Discord link.
- Each external platform account can belong to only one Quest Board user.
- Manual recovery remains possible only through an explicit admin-only path.

### Backend Changes

#### Schema and migration

- Add a uniqueness constraint on `(platform, platform_user_id)` in `platform_links`.
- Keep the existing uniqueness constraint on `(user_id, platform)`.
- Treat `verified_at IS NOT NULL` as the marker that a Discord link is usable for
  bot-driven actions.

#### Duplicate-resolution migration

Before adding the new `(platform, platform_user_id)` uniqueness constraint:

1. Scan for duplicates grouped by `(platform, platform_user_id)`.
2. For each duplicate group:
   - if exactly one row has `verified_at IS NOT NULL`, keep that row
   - else if multiple rows are verified, fail the migration and report the duplicate set
   - else if no rows are verified, fail the migration and report the duplicate set
3. Emit a deterministic report listing:
   - duplicate platform
   - duplicate platform user ID
   - affected user IDs
   - verified timestamps
4. Require operator cleanup before rerunning the migration if any unresolved
   duplicate group remains.

Default: do **not** silently guess among multiple unverified links.

#### Route behavior

- `POST /api/me/platform-links`
  - reject manual Discord linking for non-admin users
  - continue allowing manual Matrix linking for now
  - if a manual Discord recovery route is added, make it admin-only and audit logged
- `GET /api/me/platform-links`
  - continue returning the user’s existing links
  - ensure the response exposes verification status clearly enough for the UI
- Bot-facing routes that resolve Discord users must require a verified link:
  - vote submission
  - attendance updates
  - note creation
  - transcript feedback upsert/delete
  - unlink by Discord ID

Default policy: if a Discord link exists but is unverified, treat it the same as
"not linked" for bot authorization purposes.

#### Recovery path

If operational recovery for a broken link is needed, add a separate admin-only
endpoint rather than preserving the current user-facing manual entry flow.

That recovery path must:

- require site admin
- write an audit log entry with actor, target user, platform, and linked ID
- set `verified_at` only if the action is explicitly intended to override normal verification
- be documented as break-glass behavior, not a normal workflow

### Frontend Changes

Update the profile page so Discord linking no longer accepts raw user ID input.

Target UX:

- if Discord is not linked:
  - show instructions to use the Discord bot’s linking command/flow
  - show a status message like "Link your Discord account from the bot to enable voting and attendance"
- if Discord is linked but unverified:
  - show a warning state
  - explain that bot features remain disabled until verification completes
- if Discord is verified:
  - show linked account and verified status
- keep Matrix manual linking available for now unless later security review changes that decision

### Public API Changes

- `POST /api/me/platform-links` no longer accepts normal-user Discord ID claims.
- Bot-facing Discord identity resolution requires verified links.

### Tests

Add or update tests to prove:

- a user cannot create a Discord link by manually posting an arbitrary ID
- duplicate `(platform, platform_user_id)` rows are rejected
- verified Discord links continue to work
- unverified Discord links are rejected by bot-driven actions
- Matrix manual linking still works
- admin recovery flow is logged and permission-gated if implemented

---

## 2. Audio Path Safety

### Goal

Make every audio-path operation use the same safe filesystem boundary checks and
ensure persisted paths cannot later be reused for arbitrary file deletion or
processing.

### Current Risk

The intake route uses `Path.resolve().relative_to(...)`, but later processing
and cleanup do not consistently apply the same check. Cleanup currently trusts
persisted `audio_file_path` values too much.

### Target Behavior

- All path validation uses `Path.resolve().relative_to(allowed_root)`.
- Every filesystem action revalidates the resolved path before use.
- Legacy invalid rows are quarantined, not deleted.
- Compatibility is preserved in the first pass by keeping absolute persisted
  paths, but only if they resolve under `settings.audio_temp_dir`.

### Backend Changes

#### Shared validation helper

Add a single helper for audio path validation that:

- resolves the candidate path
- resolves the configured audio root
- uses `candidate.relative_to(root)` to verify containment
- returns the resolved path if valid
- raises a controlled application error if invalid

Use this helper in:

- bot audio upload intake
- audio processing task
- admin retry audio flow
- cleanup of trashed audio

#### Persisted path policy

Phase 1 compatibility policy:

- continue storing absolute audio paths already generated by the current bot flow
- before any later read, retry, or delete action, require those paths to resolve
  under `settings.audio_temp_dir`

Phase 2 optional improvement:

- migrate to storing relative paths or a session-controlled directory identifier
  instead of raw absolute paths

#### Invalid legacy rows

If cleanup encounters an invalid persisted path:

- do not delete anything
- do not mark the audio as approved
- set a clear error state for the session
- log the validation failure
- leave the row available for admin review

Default: quarantine by status/error field, not silent skip.

#### Admin listing behavior

The recordings list may continue to show the stored path for troubleshooting, but
the path must never be treated as trusted input in later actions. Retry and
cleanup must always revalidate independently.

### Tests

Add tests for:

- valid path under the configured audio root
- traversal attempts
- sibling-prefix bypasses such as `/tmp/questboard-audio-evil`
- retry against invalid persisted paths
- cleanup against invalid persisted paths
- legacy rows outside the allowed root remaining quarantined and undeleted

---

## 3. Backup Path and Command Hardening

### Goal

Constrain backup writes and retention deletion to an application-owned area and
stop exposing full DB credentials through the `pg_dump` command line.

### Current Risk

Admin-configurable backup paths are too open-ended, and `pg_dump` currently
receives the full database URL as a positional argument.

### Target Behavior

- Backup configuration is limited to an application-owned root.
- Config input is validated before persistence and before execution.
- Retention cleanup only touches validated backup files inside that root.
- `pg_dump` receives sanitized connection parameters and credentials via environment.

### Backend Changes

#### Backup location model

Default backup root: `/app/backups`

Change the config model so the admin does **not** store an unrestricted absolute
`destination_path`.

Default API shape:

- replace `destination_path` with `destination_subpath`
- allow empty string to mean the root backup directory
- reject:
  - absolute paths
  - `..` path components
  - paths that resolve outside `/app/backups`

If keeping `destination_path` temporarily for compatibility:

- validate it into an internal resolved path under `/app/backups`
- normalize what is returned to the client
- stop accepting arbitrary filesystem locations

#### Execution hardening

Before running a backup:

1. resolve the final destination directory under the allowed backup root
2. ensure it exists
3. build the final dump filename in that validated directory
4. pass DB connection details to `pg_dump` without embedding the full DB URL in process args

Default implementation:

- derive host, port, db name, and username from settings
- pass password via `PGPASSWORD`
- invoke `pg_dump` with explicit flags such as:
  - `--host`
  - `--port`
  - `--username`
  - `--dbname`
  - `--format=custom`
  - `--file=...`

#### Retention deletion

- enumerate only validated backup files within the validated destination directory
- delete only files matching the Quest Board backup naming pattern
- never unlink files outside the allowed root even if config or DB state is malformed

#### Failure reporting

If the config is invalid:

- fail the backup before any filesystem or subprocess action
- store a clear backup log error message
- do not create partial directories outside the allowed root

### Public API Changes

Preferred change:

- `GET /api/admin/backup/config` returns `destination_subpath`
- `PUT /api/admin/backup/config` accepts `destination_subpath`

If compatibility requires one release of dual support:

- accept `destination_path` in the request temporarily
- validate and normalize it into the internal subpath model
- return only the normalized field in the response for new clients

### Tests

Add tests for:

- valid subpath under the backup root
- empty subpath
- absolute path rejection
- traversal rejection
- retention cleanup scoped to the validated directory
- `pg_dump` invocation without the full DB URL in process args
- clear log/error behavior for invalid config

---

## 4. Bot/Webapp Trust Boundary and Outbound Request Policy

### Goal

Keep the co-deployed bot/webapp model, but reduce the blast radius of a bot
compromise or unsafe admin-configured endpoint.

### Current Risk

Co-deployment reduces exposure to the public internet, but it does not remove:

- SSRF risk from server-side test/ping flows
- over-broad bot privileges
- exposure of third-party AI credentials to the bot

### Target Behavior

- Keep the bot API key model initially for compatibility.
- Narrow the data and secret exposure behind that key.
- Validate all admin-configured outbound URLs.
- Keep connectivity tests admin-only, audited, and tightly bounded.

### Backend Changes

#### `/api/bot/settings`

Default policy:

- do **not** expose raw Whisper or LLM API keys to the bot
- return only:
  - normalized endpoint URL if needed
  - model name if needed
  - configured/present flags

Preferred architecture:

- AI-service calls remain server-side in the backend/worker wherever possible
- the bot receives status/results, not third-party credentials

If the bot still truly requires a secret for a transitional period:

- split that secret by purpose
- scope it to the minimum required service
- document the reason and an exit plan in code comments and release notes

#### Admin-configured URL validation

Apply the same validation policy to:

- bot URL
- Whisper endpoint URL
- LLM endpoint URL

Default policy:

- allow only `http` and `https`
- normalize host casing and strip trailing slashes
- reject:
  - `localhost`
  - loopback addresses
  - link-local addresses
  - unspecified addresses
  - private-network targets by default

Optional compatibility flag:

- allow private/trusted-network targets only when an explicit trusted-internal-network
  setting is enabled for self-hosted deployments

Given this project’s deployment model, the plan should include that flag rather
than permanently banning internal service URLs.

#### Ping and test endpoints

For bot ping, bot test notify, LLM test, and Whisper test:

- keep them admin-only
- validate the target URL before making the request
- enforce strict timeouts
- do not follow redirects unless there is a clear operational reason
- record audit events for test actions that contact configured endpoints

### Bot permissions

Keep the bot API key, but reduce what it can read or trigger where practical.

Short-term plan:

- keep existing bot routes needed for production behavior
- restrict sensitive settings exposure first

Longer-term optional improvement:

- split bot credentials by function, such as:
  - notify-only
  - recording-control
  - campaign-read

That split is not required for the first remediation pass, but the document
should note it as the next hardening step if the single shared key remains too broad.

### Operational Notes

This co-deployed architecture is acceptable only if:

- the backend port is not exposed publicly
- the bot HTTP port is internal-only
- reverse proxy rules restrict public access to intended routes only
- internal callback hosts are known and validated

### Tests

Add tests for:

- allowed normalized URLs
- rejected localhost/private/link-local URLs under default policy
- compatibility behavior when trusted-internal-network mode is enabled
- `/api/bot/settings` no longer returning raw third-party API secrets
- admin connectivity test endpoints refusing invalid targets

---

## 5. Rate Limiting and Operational Hardening

### Goal

Make throttling reflect the real client identity behind the reverse proxy and
expand coverage to the routes most likely to be abused.

### Current Risk

Rate limiting is sparse, and the current keying strategy is not proxy-aware.

### Target Behavior

- Rate limiting trusts forwarded client IPs only from the known reverse proxy.
- Sensitive unauthenticated, admin, and bot write paths receive explicit limits.
- Metrics exposure is reviewed against actual deployment topology.

### Backend Changes

#### Proxy-aware limiter

Replace the current remote-address strategy with one that:

- trusts `X-Forwarded-For` or equivalent only if the immediate source is the known reverse proxy
- otherwise falls back to the direct client address

The implementation should document the expected proxy chain clearly enough that
misconfiguration is visible.

#### Route coverage

Add explicit rate limits to at least:

- public analytics route
- auth login/callback/logout/link flows
- bot-authenticated write routes
- admin ping/test-notify/LLM test/Whisper test routes

Use conservative defaults that prevent abuse without breaking normal bot or admin use.

#### Metrics

Review whether `/metrics` is guaranteed private.

Default policy:

- if backend port remains internal-only, current unauthenticated metrics are acceptable
- if that guarantee is not strong enough, restrict `/metrics` at the reverse proxy or add backend protection

### Operational Documentation

Document these production assumptions in this remediation plan and, later, in deployment docs:

- backend service port is not publicly published
- bot HTTP port is internal-only
- nginx or the external reverse proxy is the only public entrypoint
- forwarded IP headers are trusted only from that proxy

### Tests

Add tests for:

- limiter key derivation through the trusted proxy path
- direct-client fallback when not behind the trusted proxy
- new per-route throttling on public/admin/bot endpoints

---

## API and Interface Summary

### Changed interfaces

- `POST /api/me/platform-links`
  - Discord manual linking removed for normal users
  - Matrix manual linking preserved for now
- Bot-facing Discord actions
  - require a verified Discord link
- Backup config endpoints
  - move from unrestricted destination path to validated application-scoped location
- Admin bot/AI settings
  - return normalized endpoints and presence flags
  - do not return raw third-party AI secrets by default

### Schema changes

- `platform_links`
  - enforce uniqueness on `(platform, platform_user_id)`
- optional future schema improvement
  - move audio references away from raw absolute paths if a second hardening pass is scheduled

---

## Test Plan

Implementation is not complete until the following are covered:

- backend tests proving Discord ID impersonation is blocked
- migration tests or migration-check tooling for duplicate platform links
- bot-route tests requiring verified links
- audio upload, retry, and cleanup path-safety tests
- backup config validation and safe subprocess invocation tests
- admin outbound URL validation tests
- rate-limit tests for the new proxy-aware limiter behavior
- regression tests proving `/api/bot/settings` no longer exposes raw AI secrets by default

Preferred test split:

- unit tests for validation helpers
- route tests for API behavior
- migration tests or migration preflight scripts for data cleanup rules

---

## Rollout Notes

### Phase 1

- ship the platform-link migration preflight
- resolve duplicates
- enforce verified-link requirements
- update the profile UI to remove Discord manual entry

### Phase 2

- ship audio path helper and revalidation
- harden cleanup and retry behavior
- deploy backup path validation and safer `pg_dump` execution

### Phase 3

- remove raw AI secrets from bot settings responses
- enforce outbound URL validation
- audit and tighten admin test endpoints

### Phase 4

- deploy proxy-aware rate limiting
- widen route coverage
- confirm metrics exposure matches deployment assumptions

### Success Criteria

This remediation plan is complete when:

- Discord impersonation through manual link entry is no longer possible
- invalid persisted audio paths cannot trigger delete or processing operations
- backup execution and retention cannot escape the application backup root
- bot-facing settings no longer expose unnecessary third-party secrets
- outbound test/ping flows reject unsafe targets by default
- rate limiting reflects real client identity behind the reverse proxy

