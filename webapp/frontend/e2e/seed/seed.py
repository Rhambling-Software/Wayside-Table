"""Put the fiction into a fresh e2e stack, through the product's own API (#726).

**Through the API, not the CLI or the database.** ``app/cli.py`` has three
commands — ``set_admin``, ``db_preflight``, ``backup_now`` — and none of them
creates a campaign. Adding seed commands to it would put code in the product
that exists only so tests can run, which is the one thing the harness is not
allowed to do. Writing rows directly would be worse: it would skip every
validator, default and service the product applies on the way in, and the
journeys would then be running against a database shape the app cannot actually
produce.

So this signs in as the people themselves, through the fake issuer and the real
``/auth/login`` → ``/auth/callback`` flow, and then does exactly what they would
do in the UI. If a seed step starts failing, the product broke — which is the
right signal.

It talks to the **frontend** origin, not the backend's, for the same reason the
browser does: nginx is what proxies ``/auth/`` and ``/api/``, it is where the
session cookie belongs, and a seed that used a different entrance could pass
against a stack the suite cannot use.

**Idempotent-ish, deliberately not idempotent.** Run against a stack whose
volumes have been kept, it will find the campaign already there and leave it
alone; it will not repair a half-seeded one. The harness brings the stack up
with ``down -v`` before a real run, and a fast local loop is better served by
"this already exists" than by a reconciliation engine.

Run by ``docker compose run --rm seed`` (see docker-compose.e2e.yml), which is
what ``make journeys`` does before it starts Playwright.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

APP = os.environ.get("E2E_APP_ORIGIN", "http://frontend").rstrip("/")
OIDC = os.environ.get("E2E_OIDC_ORIGIN", "http://oidc:9000").rstrip("/")
FAKEBOT = os.environ.get("E2E_FAKEBOT_ORIGIN", "http://fakebot:8080").rstrip("/")
FAKE_AI = os.environ.get("E2E_FAKE_AI_ORIGIN", "http://fake-ai:9100").rstrip("/")
SMTP_HOST = os.environ.get("E2E_SMTP_HOST", "mailpit")
SMTP_PORT = int(os.environ.get("E2E_SMTP_PORT", "1025"))
SMTP_FROM = os.environ.get("E2E_SMTP_FROM", "quest-board@e2e.invalid")
MAILPIT = os.environ.get("E2E_MAILPIT_ORIGIN", "http://mailpit:8025").rstrip("/")
IDENTITIES_PATH = Path(os.environ.get("E2E_IDENTITIES_PATH", "/e2e/identities.json"))

FICTION = json.loads(IDENTITIES_PATH.read_text(encoding="utf-8"))
CAMPAIGN = FICTION["campaign"]
PEOPLE = {person["key"]: person for person in FICTION["identities"]}


def log(message: str) -> None:
    print(f"[seed] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[seed] FAILED: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def sign_in(who: str) -> httpx.Client:
    """Return a client holding *who*'s Quest Board session cookie.

    Two hops and no shortcuts: tell the fake issuer who is at the keyboard, then
    walk the product's own login. ``follow_redirects`` carries the whole chain —
    ``/auth/login`` → ``/authorize`` → ``/auth/callback`` → the dashboard — and
    the cookie jar picks up both the issuer's session cookie and Quest Board's.
    """
    client = httpx.Client(follow_redirects=True, timeout=30.0)
    picked = client.get(f"{OIDC}/pick", params={"who": who})
    if picked.status_code != 200:
        fail(f"fake issuer would not accept identity {who!r}: {picked.text[:300]}")

    landed = client.get(f"{APP}/auth/login")
    if landed.status_code != 200:
        fail(
            f"sign-in as {who!r} ended at HTTP {landed.status_code}: {landed.text[:300]}"
        )
    if "/auth-error" in str(landed.url):
        fail(f"sign-in as {who!r} landed on the error page: {landed.url}")

    me = client.get(f"{APP}/api/me")
    if me.status_code != 200:
        fail(f"signed in as {who!r} but /api/me says HTTP {me.status_code}")
    profile = me.json()
    log(f"signed in as {profile.get('display_name')} (admin={profile.get('is_admin')})")
    return client


def expect(response: httpx.Response, *ok: int) -> dict | list:
    if response.status_code not in ok:
        fail(
            f"{response.request.method} {response.request.url} -> "
            f"HTTP {response.status_code}: {response.text[:400]}"
        )
    return response.json() if response.content else {}


def wait_for_mail(subject: str, timeout_seconds: float = 30.0) -> dict:
    """Block until Mailpit holds a message with *subject*, or fail saying so."""
    deadline = time.monotonic() + timeout_seconds
    seen: list[str] = []
    while time.monotonic() < deadline:
        response = httpx.get(f"{MAILPIT}/api/v1/messages", timeout=10.0)
        if response.status_code == 200:
            seen = [m.get("Subject", "") for m in response.json().get("messages", [])]
            for message in response.json().get("messages", []):
                if subject in message.get("Subject", ""):
                    log(f"mail catcher has {message['Subject']!r}")
                    return message
        time.sleep(0.5)
    fail(
        f"no mail with subject {subject!r} arrived within {timeout_seconds}s; saw {seen}"
    )
    raise AssertionError  # unreachable; keeps the return type honest


def wait_for_bot_event(event_type: str, timeout_seconds: float = 30.0) -> dict:
    """Block until the fake bot has recorded *event_type*, or fail saying so."""
    deadline = time.monotonic() + timeout_seconds
    seen: list[str] = []
    while time.monotonic() < deadline:
        response = httpx.get(f"{FAKEBOT}/__e2e/requests", timeout=10.0)
        if response.status_code == 200:
            entries = response.json().get("requests", [])
            seen = [
                (entry.get("body") or {}).get("event_type", "")
                for entry in entries
                if isinstance(entry.get("body"), dict)
            ]
            for entry in entries:
                body = entry.get("body")
                if isinstance(body, dict) and body.get("event_type") == event_type:
                    log(f"fake bot received {event_type!r} on {entry['path']}")
                    return entry
        time.sleep(0.5)
    fail(
        f"the fake bot never received a {event_type!r} event within "
        f"{timeout_seconds}s; saw {seen}"
    )
    raise AssertionError  # unreachable


# ── Instance settings (admin) ─────────────────────────────────────────────────


def configure_instance(admin: httpx.Client) -> None:
    """Point the instance's outbound integrations at the fakes.

    Every one of these is an ordinary admin setting a self-hoster fills in, so
    nothing here is a test-only mechanism — the values are simply the fakes'
    addresses instead of a real Discord bot and a real GPU box.
    """
    expect(
        admin.put(
            f"{APP}/api/admin/settings/notifications",
            json={
                "smtp": {
                    "host": SMTP_HOST,
                    "port": SMTP_PORT,
                    "username": "",
                    "password": "",
                    "from_address": SMTP_FROM,
                    # Mailpit's SMTP listener speaks plain SMTP; STARTTLS here
                    # would fail the handshake and every send would no-op with
                    # a warning nobody reads.
                    "use_tls": False,
                }
            },
        ),
        200,
    )
    log(f"SMTP → {SMTP_HOST}:{SMTP_PORT}")

    expect(
        admin.put(
            f"{APP}/api/admin/settings/bot",
            json={
                "bot_url": FAKEBOT,
                "bot_token": "e2e-no-discord-gateway-is-used",
                "whisper_endpoint_url": FAKE_AI,
                "asr_provider": "local_whisper",
                "llm_endpoint_url": FAKE_AI,
                "llm_provider": "llamacpp",
                "llm_model": "fake-llm",
                "llm_context_tokens": 32768,
                # The fake transcriber answers instantly and the clips are
                # short, so trimming silence would only add ffmpeg spawns to
                # every run.
                "vad_trim_enabled": False,
            },
        ),
        200,
    )
    log(f"bot → {FAKEBOT}, ASR + LLM → {FAKE_AI}")

    # The bot API key is deliberately *not* set here. There is nowhere to type
    # one — the admin panel only offers "regenerate", which mints a value
    # nothing else knows — and none is needed: with no stored key,
    # ``settings_service.get_bot_api_key`` falls back to ``BOT_API_KEY`` from
    # the environment, which is the single value the backend sends, the fake bot
    # checks, and ``require_bot_auth`` accepts. Regenerating would break that
    # agreement in three places at once.
    #
    # The admin panel's own reachability check is the assertion that the whole
    # arrangement works, made here rather than discovered as a 401 inside a
    # journey.
    body = expect(admin.get(f"{APP}/api/admin/settings/bot/ping"), 200)
    if not body.get("reachable"):
        fail(f"the backend cannot reach the fake bot: {body}")
    log(f"fake bot reachable in {body.get('latency_ms')} ms")

    # The admin panel's own Test buttons, for the same reason: both make the
    # call the pipeline makes, through the real adapters
    # (``ai_probe_service.probe_asr``, ``audio_service.test_llm``). If the fake
    # AI service has drifted from either wire shape, it is discovered here — by
    # the seed, in one line — rather than as a failed summarisation inside J5.
    llm = expect(admin.post(f"{APP}/api/admin/settings/llm/test"), 200)
    if not llm.get("ok"):
        fail(f"the fake LLM did not answer the product's probe: {llm}")
    log(f"fake LLM answered as {llm.get('provider')} in {llm.get('elapsed_ms')} ms")

    asr = expect(admin.post(f"{APP}/api/admin/settings/whisper/test"), 200)
    if not asr.get("ok"):
        fail(f"the fake ASR did not answer the product's probe: {asr}")
    log(f"fake ASR answered as {asr.get('provider')}")

    # And the mail catcher, the same way: the admin Test Email button queues the
    # real Celery task, which sends through smtplib to Mailpit. It is a 202, so
    # this asserts the queueing and `wait_for_mail` below asserts the arrival —
    # which is the half that proves the worker, the broker and the SMTP settings
    # all agree.
    expect(admin.post(f"{APP}/api/admin/settings/notifications/test-email"), 202)
    wait_for_mail("[Quest Board] Test Email")


# ── The campaign ──────────────────────────────────────────────────────────────


def pick_game_system(client: httpx.Client) -> dict:
    """Return ``{"game_system_id": ...}`` or ``{"game_system": "..."}``.

    The registry is a content pack an instance may or may not have loaded, so
    the wanted system is looked up and the free-text field used when it is not
    there. Either way the campaign reads the same on screen, which is what the
    specs assert against.
    """
    wanted = CAMPAIGN["game_system"]
    systems = expect(client.get(f"{APP}/api/game-systems"), 200)
    for system in systems if isinstance(systems, list) else []:
        if str(system.get("name", "")).strip().lower() == wanted.lower():
            log(f"game system {wanted!r} found in the registry")
            return {"game_system_id": system["id"], "game_system": wanted}
    log(f"game system {wanted!r} not in the registry — using free text")
    return {"game_system": wanted}


def find_campaign(client: httpx.Client, name: str) -> dict | None:
    for campaign in expect(client.get(f"{APP}/api/campaigns"), 200):
        if campaign.get("name") == name:
            return campaign
    return None


def seed_campaign(dana: httpx.Client, priya_user_id: str) -> dict:
    name = CAMPAIGN["name"]
    existing = find_campaign(dana, name)
    if existing:
        log(f"campaign {name!r} already exists — leaving it alone")
        return existing

    payload = {
        "name": name,
        "description": (
            "A standing accord between four harbour cities and the thing that "
            "sleeps under the Amberwake. It has held for eleven years."
        ),
        "timezone": CAMPAIGN["timezone"],
        # Reminders are read from the campaign, never hardcoded (repo
        # CLAUDE.md), so the seed says what this campaign's are: a week, a day
        # and an hour out.
        "reminder_offsets_minutes": [10080, 1440, 60],
        **pick_game_system(dana),
    }
    campaign = expect(dana.post(f"{APP}/api/campaigns", json=payload), 201)
    log(f"created campaign {name!r} ({campaign['id']})")

    # A second call, and not because it reads better. **POST /api/campaigns
    # accepts these fields and silently drops them**: `CampaignCreate` declares
    # `guild_id`, `notification_channel_id`, `vote_notification_mode`,
    # `recap_email_enabled` and four more, and
    # `campaign_service.create_campaign` copies only name, game system,
    # description, webhook, timezone and reminder offsets onto the row. A create
    # that looked like it had connected Discord would leave the campaign with no
    # guild, which is exactly the silent-nothing failure a harness exists to
    # catch — it cost this seed a debugging round before the PATCH was added.
    # Worth a product issue; the API should either honour the fields or refuse
    # them.
    campaign = expect(
        dana.patch(
            f"{APP}/api/campaigns/{campaign['id']}",
            json={
                # A Discord group, like the prototype's — see identities.json.
                # This is what puts its notifications on the durable Redis
                # stream the fake bot consumes, rather than on the email
                # fallback.
                "guild_id": CAMPAIGN["guild_id"],
                "notification_channel_id": CAMPAIGN["notification_channel_id"],
                "recap_email_enabled": True,
                "vote_notification_mode": "each_vote",
            },
        ),
        200,
    )
    log(
        f"connected Discord (guild {CAMPAIGN['guild_id']}, channel "
        f"{CAMPAIGN['notification_channel_id']})"
    )

    expect(
        dana.post(
            f"{APP}/api/campaigns/{campaign['id']}/members",
            json={"user_id": priya_user_id},
        ),
        201,
    )
    log("added Priya as a player")
    return campaign


def seed_sessions(dana: httpx.Client, campaign_id: str) -> tuple[dict[str, dict], bool]:
    """Sessions 1 and 2 played, Session 3 a week out, confirmed.

    All three are created in ``direct`` mode — one proposed time, confirmed on
    creation — because none of them is what J2 votes on. A journey that needs a
    session with an open vote creates its own, under its own name.

    **Two played sessions rather than one**, which is J6's (#729). Everything
    that journey reads is a grouping or an ordering — lines gathered under the
    session they were said in, a timeline that merges three kinds — and one
    group is always correctly grouped, so a single played session cannot fail
    the page the way a real campaign would.

    Returns the three sessions by the key ``canon`` refers to them by, and
    whether the upcoming session was created on this run.
    """
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    existing = {
        item.get("title"): item
        for item in expect(dana.get(f"{APP}/api/campaigns/{campaign_id}/sessions"), 200)
    }

    def played(key: str, title: str, description: str, days_ago: int) -> dict:
        if title in existing:
            return existing[title]
        session = expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign_id}/sessions",
                json={
                    "title": title,
                    "description": description,
                    "scheduling_mode": "direct",
                    "proposed_times": [(now - timedelta(days=days_ago)).isoformat()],
                },
            ),
            201,
        )
        expect(dana.post(f"{APP}/api/sessions/{session['id']}/complete"), 200)
        log(f"created and completed {title!r} ({key})")
        return session

    sessions = {
        "earlier": played(
            "earlier",
            CAMPAIGN["earlier_session_title"],
            "A harbour officer with a ledger, a missing barge, and eleven "
            "years of quiet arithmetic.",
            14,
        ),
        "past": played(
            "past",
            CAMPAIGN["past_session_title"],
            "The party bought passage from a tidewright who wanted something "
            "other than money.",
            7,
        ),
    }

    created_upcoming = False
    next_title = CAMPAIGN["next_session_title"]
    if next_title in existing:
        sessions["next"] = existing[next_title]
    else:
        upcoming = expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign_id}/sessions",
                json={
                    "title": next_title,
                    "description": (
                        "Four cities, one table, and an accord nobody has read "
                        "aloud in a decade."
                    ),
                    "scheduling_mode": "direct",
                    "proposed_times": [(now + timedelta(days=7)).isoformat()],
                },
            ),
            201,
        )
        log(f"created {next_title!r} for {upcoming.get('confirmed_time')}")
        sessions["next"] = upcoming
        created_upcoming = True

    # The numbers the server gave them (#760, D86), checked against the ones
    # the specs assert. Made in this order into a fresh campaign they are 1, 2
    # and 3; anything else means the fiction and the stack have drifted apart,
    # and a spec failing on "Session 3" later would say so far less clearly.
    for key in ("earlier", "past", "next"):
        want = CAMPAIGN[f"{key}_session_number"]
        got = sessions[key].get("number")
        if got != want:
            fail(f"the {key} session is numbered {got!r}; identities.json says {want}")

    return sessions, created_upcoming


# ── What the campaign has kept (J6) ───────────────────────────────────────────


def seed_canon(dana: httpx.Client, campaign_id: str, sessions: dict[str, dict]) -> None:
    """The recaps, the highlights, the milestone and the wiki's own dates.

    J6 is "a player finds out what happened", and it mutates nothing: what it
    reads is scenery, so it is written here — as Dana, through the GM's own
    endpoints, in the order she would. Nothing below is a test-only route.

    Two things about it are the product's shape rather than this file's:

    * **A highlight is published by approving the session**, not by a flag on
      the highlight. ``PATCH /sessions/{id}/highlights/{id}`` has no
      ``approved`` field at all; ``POST /sessions/{id}/approve`` is the GM
      deciding the summary is trustworthy, and it publishes every highlight on
      that session in one statement (#116). So the order is: summary, then the
      lines, then approval — and a line added after approval would stay a
      draft, which is exactly what a player must not see.
    * **The story writes itself.** Setting a summary fans out to
      ``update_campaign_storyline``, which rebuilds the body from every
      summarised session — one chapter each, deterministically, with no model
      involved. So this waits for it rather than writing one: a hand-written
      storyline would set ``manually_edited_at`` and take that whole path out
      of the run.
    """
    canon = FICTION["canon"]

    for key in ("earlier", "past"):
        session = sessions[key]
        if session.get("has_summary"):
            log(f"{session['title']!r} already has its recap — leaving it alone")
            continue
        expect(
            dana.patch(
                f"{APP}/api/sessions/{session['id']}",
                json={"summary": canon["recaps"][key]},
            ),
            200,
        )
        for line in canon["highlights"]:
            if line["session"] != key:
                continue
            expect(
                dana.post(
                    f"{APP}/api/sessions/{session['id']}/highlights",
                    json={
                        "kind": "quote",
                        "speaker": line["speaker"],
                        "text": line["text"],
                    },
                ),
                201,
            )
        expect(dana.post(f"{APP}/api/sessions/{session['id']}/approve"), 200)
        kept = sum(1 for line in canon["highlights"] if line["session"] == key)
        log(f"{session['title']!r}: recap written, {kept} line(s) approved")

    # The GM's own milestone, against the session it happened in. It has no
    # date of its own, so the timeline places it on that session's evening.
    milestone = canon["milestone"]
    titles = {
        item.get("title")
        for item in expect(
            dana.get(f"{APP}/api/campaigns/{campaign_id}/milestones"), 200
        )
    }
    if milestone["title"] not in titles:
        expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign_id}/milestones",
                json={
                    "title": milestone["title"],
                    "description": milestone["line"],
                    "session_id": sessions[milestone["session"]]["id"],
                    "icon": milestone["mark"],
                },
            ),
            201,
        )
        log(f"milestone {milestone['title']!r}")

    # One wiki entry carrying four timeline events, two of which a player must
    # never be handed. The server filters them by the reader through the wiki's
    # own predicate (``lore_service.visible_timeline_events``); seeding them is
    # what lets J6 prove that, and a fixture with only public events would
    # prove nothing at all.
    wiki = canon["wiki"]
    entries = expect(dana.get(f"{APP}/api/campaigns/{campaign_id}/lore"), 200)
    if not any(entry.get("title") == wiki["title"] for entry in entries):
        expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign_id}/lore",
                json={
                    "entry_type": wiki["entry_type"],
                    "title": wiki["title"],
                    "pronouns": wiki["pronouns"],
                    "body": wiki["body"],
                    "timeline_events": [
                        {
                            "title": event["title"],
                            "details": event["details"],
                            "visibility": event["visibility"],
                            "session_id": sessions[event["session"]]["id"],
                        }
                        for event in wiki["events"]
                    ],
                },
            ),
            201,
        )
        shown = sum(1 for e in wiki["events"] if e["visibility"] == "public")
        log(
            f"wiki entry {wiki['title']!r} with {len(wiki['events'])} timeline "
            f"events ({shown} public, the rest for the GM alone)"
        )

    wait_for_storyline(
        dana,
        campaign_id,
        [CAMPAIGN["earlier_session_title"], CAMPAIGN["past_session_title"]],
    )


def wait_for_storyline(
    dana: httpx.Client,
    campaign_id: str,
    titles: list[str],
    timeout_seconds: float = 90.0,
) -> None:
    """Block until the worker has written a chapter for every played session.

    ``update_campaign_storyline`` fires once per summary and rebuilds the whole
    body each time, so the two runs converge whichever order they land in —
    what is worth waiting for is the last of them. Asserting it here turns a
    worker that never ran into a seed failure that says so, instead of into J6
    reading "No story yet" and blaming the page.
    """
    deadline = time.monotonic() + timeout_seconds
    body = ""
    while time.monotonic() < deadline:
        response = dana.get(f"{APP}/api/campaigns/{campaign_id}/storyline")
        if response.status_code == 200:
            body = response.json().get("body") or ""
            if all(title in body for title in titles):
                log(f"the story has {body.count('Chapter')} chapter(s)")
                return
        time.sleep(0.5)
    fail(
        "the storyline was never written from the recaps within "
        f"{timeout_seconds}s — the worker or the broker is not running. "
        f"Body so far: {body[:200]!r}"
    )


# ── Entry point ───────────────────────────────────────────────────────────────


def seed_person(client: httpx.Client, who: str) -> None:
    """Whatever `identities.json` says about somebody that the sign-in cannot.

    Pronouns, today (#653). An OIDC token carries a name and an email and not
    much else, so a person who has them in the fiction only has them in Quest
    Board once they have been set — and they are drawn wherever a person is
    named, which is several surfaces' business rather than Profile's alone.
    Seeding them makes the fiction true from the first screen instead of from
    whichever journey happened to set them, which is an ordering between specs
    nobody should have to know about.
    """
    pronouns = PEOPLE.get(who, {}).get("pronouns")
    if not pronouns:
        return
    expect(client.patch(f"{APP}/api/me", json={"pronouns": pronouns}), 200)
    log(f"{who}'s pronouns are {pronouns}")


def main() -> None:
    log(f"app={APP} oidc={OIDC}")

    # Dana first, and this order is load-bearing: the backend makes the first
    # non-system user it ever sees an admin, and the seed needs an admin to
    # write the instance settings above.
    dana = sign_in("dana")
    priya = sign_in("priya")
    priya_id = expect(priya.get(f"{APP}/api/me"), 200)["id"]

    seed_person(dana, "dana")
    seed_person(priya, "priya")

    configure_instance(dana)

    campaign = seed_campaign(dana, priya_id)
    sessions, created_upcoming = seed_sessions(dana, campaign["id"])
    seed_canon(dana, campaign["id"], sessions)

    if created_upcoming:
        # Confirming Session 3 published a `session_confirmed` event, and the
        # campaign has a guild, so it went down the durable Redis stream rather
        # than to email. Asserting it arrived is what proves the whole path —
        # Celery, the broker, the stream, and the fake bot's consumer group —
        # before any journey depends on it.
        wait_for_bot_event("session_confirmed")

    # Read the world back as the player, which is the assertion that matters:
    # the seed is only done when the person the journeys sign in as can see it.
    theirs = find_campaign(priya, CAMPAIGN["name"])
    if theirs is None:
        fail("Priya cannot see the campaign she was added to")
    log(f"Priya sees {theirs['name']} as {theirs.get('my_role')}")

    log("done")


if __name__ == "__main__":
    main()
