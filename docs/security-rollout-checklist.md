# Security Remediation Rollout Checklist

## Scope
This checklist covers rollout of the completed security remediation work for:
- verified Discord platform linking
- audio path validation and invalid-path quarantine
- backup path hardening and safer `pg_dump` invocation
- bot/webapp outbound URL validation and reduced secret exposure
- proxy-aware rate limiting
- `/metrics` protection for public peers

## Pre-Deployment
1. Review [security-remediation-plan.md](/c:/Users/Ryan/coding/Quest-Board/docs/security-remediation-plan.md) and confirm the rollout window.
2. Confirm production secrets and environment values are current.
3. Decide whether Prometheus or any external scraper needs public access to `/metrics`.
4. Prepare a database backup before applying the migration.

## Required Environment Checks
1. Verify `BOT_API_KEY` is set to a strong shared secret.
2. Verify `QUESTBOARD_BOT_URL` points to the expected co-hosted bot service.
3. Set `METRICS_TOKEN` only if `/metrics` will be scraped from outside the private Docker network.
4. Confirm backend port `8000` is not directly exposed to the public internet unless intentionally protected.
5. Confirm bot HTTP port is internal-only unless there is a specific reverse-proxy rule for it.

## Database and Config Migration
1. Inspect `platform_links` for duplicate `(platform, platform_user_id)` values before running Alembic.
2. Resolve duplicates before applying the uniqueness migration.
3. Run `alembic upgrade head`.
4. Verify admin bot/AI settings still contain only allowed URLs after validation/normalization.
5. Review any legacy sessions with invalid `audio_file_path` values and expect them to be quarantined rather than deleted.

## Deployment
1. Rebuild and deploy updated backend, worker, beat, frontend, and bot images.
2. Ensure the backend and worker containers have the `/app/backups` volume mounted.
3. Confirm `pg_dump` is available in the backend/worker image.
4. Restart the stack and wait for health checks to pass.

## Verification
1. Verify users can no longer manually link Discord IDs in the profile UI.
2. Verify the bot linking flow creates verified Discord links and bot actions reject unverified links.
3. Verify admin backup configuration rejects absolute paths and traversal attempts.
4. Verify admin bot/LLM/Whisper test endpoints reject disallowed URLs.
5. Verify `/metrics` is reachable from private-network peers and returns `403` to public peers without a valid bearer token.
6. Verify rate limiting triggers on public analytics and the admin connectivity-test endpoints.

## Post-Deployment Monitoring
1. Watch backend logs for rejected URL-validation attempts and invalid audio-path quarantine events.
2. Watch backup jobs for configuration failures or `pg_dump` errors.
3. Watch for rate-limit spikes on public analytics, bot write endpoints, and admin test endpoints.
4. Review any user reports related to Discord relinking and resolve them through the verified bot flow or an explicit admin recovery path.

## Rollback Notes
1. If the platform-link uniqueness migration fails, stop rollout and resolve duplicate link rows before retrying.
2. If bot callbacks fail after URL-policy enforcement, verify the configured hostnames match the allowed internal service names or explicitly approved endpoints.
3. If external metrics scraping breaks, either route scraping through the private network or set `METRICS_TOKEN` and update the scraper with a bearer token.
