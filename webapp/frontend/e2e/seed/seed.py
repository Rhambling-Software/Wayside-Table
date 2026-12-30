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

import io
import json
import math
import os
import secrets
import struct
import sys
import time
import wave
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

APP = os.environ.get("E2E_APP_ORIGIN", "http://frontend").rstrip("/")
# The bot's own door. The real bot calls the backend by service name
# (QUESTBOARD_API_URL), not through nginx, and the recording is handed over the
# way the bot hands it over.
BACKEND = os.environ.get("QUESTBOARD_API_URL", "http://backend:8000").rstrip("/")
BOT_API_KEY = os.environ.get("BOT_API_KEY", "")
# Where the `audio_temp` volume is mounted, here and in the backend and worker.
AUDIO_ROOT = Path(os.environ.get("AUDIO_TEMP_DIR", "/tmp/questboard-audio"))
OIDC = os.environ.get("E2E_OIDC_ORIGIN", "http://oidc:9000").rstrip("/")
FAKEBOT = os.environ.get("E2E_FAKEBOT_ORIGIN", "http://fakebot:8080").rstrip("/")
FAKE_AI = os.environ.get("E2E_FAKE_AI_ORIGIN", "http://fake-ai:9100").rstrip("/")
SMTP_HOST = os.environ.get("E2E_SMTP_HOST", "mailpit")
SMTP_PORT = int(os.environ.get("E2E_SMTP_PORT", "1025"))
SMTP_FROM = os.environ.get("E2E_SMTP_FROM", "quest-board@e2e.invalid")
MAILPIT = os.environ.get("E2E_MAILPIT_ORIGIN", "http://mailpit:8025").rstrip("/")
IDENTITIES_PATH = Path(os.environ.get("E2E_IDENTITIES_PATH", "/e2e/identities.json"))
# The backend's own tree. This image is built from the backend's (Dockerfile,
# `e2e-fakes`), so the mini character packs and the built-in sheet fixtures are
# read where the backend keeps them rather than copied here.
BACKEND_ROOT = Path(os.environ.get("E2E_BACKEND_ROOT", "/app"))

FICTION = json.loads(IDENTITIES_PATH.read_text(encoding="utf-8"))
CAMPAIGN = FICTION["campaign"]
RECORDING = FICTION["recording"]
TABLE = FICTION["table"]
PEOPLE = {person["key"]: person for person in FICTION["identities"]}


def log(message: str) -> None:
    print(f"[seed] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[seed] FAILED: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def sign_in(who: str) -> httpx.Client:
    """Return a client holding *who*'s Wayside Table session cookie.

    Two hops and no shortcuts: tell the fake issuer who is at the keyboard, then
    walk the product's own login. ``follow_redirects`` carries the whole chain —
    ``/auth/login`` → ``/authorize`` → ``/auth/callback`` → the dashboard — and
    the cookie jar picks up both the issuer's session cookie and Wayside Table's.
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

    # D139/A2: there is no bot token to set any more. The setup "Discord" step
    # settles on a successful identity check instead
    # (``admin_bot_identity``) — the fake bot's own ``/identity`` already
    # answers ready, so asking is what settles it here, the same as a real
    # bot signing in would.
    identity = expect(admin.get(f"{APP}/api/admin/settings/bot/identity"), 200)
    if not (identity.get("key_ok") and identity.get("discord") == "ready"):
        fail(f"the fake bot did not report itself ready: {identity}")
    log("bot identity check settled the setup 'discord' step")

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

    # And the mail catcher, the same way: the admin Test Email button sends
    # inline through smtplib to Mailpit (D147 made it answer with the outcome,
    # 200 `{sent, error}`, instead of queueing a task). `sent` proves the SMTP
    # settings work; `wait_for_mail` below proves the message really arrived.
    sent = expect(admin.post(f"{APP}/api/admin/settings/notifications/test-email"), 200)
    if not sent.get("sent"):
        fail(f"the test email was not sent: {sent}")
    wait_for_mail("[Wayside Table] Test Email")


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
        # New campaigns start without it (#1857), and these journeys record.
        "ai_enabled": True,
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
    """Sessions 1 and 2 played, Session 3 a week out — confirmed at the end.

    Sessions 1 and 2 are created in ``direct`` mode — one proposed time,
    confirmed on creation — because neither is what J2 votes on. A journey
    that needs a session with an open vote creates its own, under its own name.

    **Session 3 is pencilled in here and confirmed last** (`confirm_upcoming`,
    at the end of the seed), for J2. J2's first test reads Priya's bell for
    "Session 3 is on" among her twenty newest rows, in the third project too,
    by when the first two projects' journeys have told her of a dozen more
    things. Confirming it after everything else the seed tells her keeps the
    seed's own rows (J5's evenings, the reply in `canon.talk`) below it rather
    than above it. It is made here all the same, because it has to be
    Session 3.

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
                    "scheduling_mode": "tentative",
                    "proposed_times": [(now + timedelta(days=7)).isoformat()],
                },
            ),
            201,
        )
        log(f"pencilled in {next_title!r}; it is confirmed at the end of the seed")
        sessions["next"] = upcoming
        created_upcoming = True

    # The numbers the server gave them (#760, D86), checked against the ones
    # the specs assert. Made in this order into a fresh campaign they are 1, 2
    # and 3; anything else means the fiction and the stack have drifted apart,
    # and a spec failing on "Session 3" later would say so far less clearly.
    # (J5's recorded sessions are made after these and checked as 4, 5 and 6
    # where they are made — see `seed_recording`.)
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
                    # Lane 8's blocks (#734): one for the GMs, and one for
                    # Ossian Vale, whom Priya plays (``seed_character`` made
                    # him first, so the ``:::for`` line resolves).
                    "body": (
                        f"{wiki['body']}\n\n"
                        f":::gm\n{wiki['gm_block']}\n:::\n\n"
                        f":::for {PEOPLE['priya']['character']}\n{wiki['for_block']}\n:::"
                    ),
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


def seed_character(dana: httpx.Client, campaign_id: str, priya_user_id: str) -> dict:
    """Ossian Vale, Priya's character, active (identities.json has always said
    she plays him; the seed never made him). Lane 8 needs him: a ``:::for``
    block names him, the party is the characters in it, and a handout or a
    line carried is shown to or held by a character, not a player."""
    name = PEOPLE["priya"]["character"]
    base = f"{APP}/api/campaigns/{campaign_id}/members/{priya_user_id}/characters"
    mine = expect(dana.get(base), 200)
    found = next((c for c in mine if c.get("name") == name), None)
    if found is None:
        found = expect(dana.post(base, json={"name": name, "make_active": True}), 201)
        log(f"{name}, Priya's character, active")
    return found


def seed_wiki_scenery(
    dana: httpx.Client,
    campaign_id: str,
    sessions: dict[str, dict],
    ossian: dict,
    priya_user_id: str,
) -> None:
    """What J6's wiki act reads beside Sister Quill (lane 8, #734): see
    ``canon.wiki_scenery`` in identities.json. Written as Dana, through the
    GM's own routes; nothing here is test-only."""
    scenery = FICTION["canon"]["wiki_scenery"]
    base = f"{APP}/api/campaigns/{campaign_id}"
    have = {e.get("title") for e in expect(dana.get(f"{base}/lore"), 200)}

    def page(spec: dict, audience: str) -> None:
        if spec["title"] in have:
            return
        expect(
            dana.post(
                f"{base}/lore",
                json={
                    "entry_type": spec["entry_type"],
                    "title": spec["title"],
                    "body": spec["body"],
                    "audience": {"kind": audience},
                },
            ),
            201,
        )
        log(f"wiki page {spec['title']!r} ({audience})")

    # A page that links to Sister Quill's (her "Mentioned in"), and a
    # GM-only one that mentions her: a player's search must not find it.
    page(scenery["linking_page"], "table")
    page(scenery["gm_page"], "gm")

    # A quest the table knows, with an objective only the GM does.
    quest = scenery["quest"]
    if quest["title"] not in have:
        made = expect(
            dana.post(
                f"{base}/lore/quests",
                json={
                    "title": quest["title"],
                    "status": "active",
                    "audience_kind": "table",
                },
            ),
            201,
        )
        expect(
            dana.patch(
                f"{base}/lore/{made['id']}",
                json={"body": f"{quest['visible']}\n\n:::gm\n{quest['hidden']}\n:::"},
            ),
            200,
        )
        log(f"quest {quest['title']!r}, one objective the GM's alone")

    # A line Ossian carries (the party's What we carry).
    carry = scenery["carry"]
    lines = expect(dana.get(f"{base}/loot"), 200)
    if not any(line.get("name") == carry["name"] for line in lines):
        expect(
            dana.post(
                f"{base}/loot",
                json={
                    "name": carry["name"],
                    "notes": carry["notes"],
                    "holder": {"kind": "character", "character_id": ossian["id"]},
                },
            ),
            201,
        )
        log(f"{carry['name']!r}, carried by {ossian['name']}")

    # Two handouts: one shown to Priya alone, one the GM has not shown.
    for handout in scenery["handouts"]:
        if handout["title"] in have:
            continue
        made = expect(
            dana.post(
                f"{base}/lore",
                json={
                    "entry_type": "document",
                    "title": handout["title"],
                    "body": handout["text"],
                    "audience": {"kind": "gm"},
                },
            ),
            201,
        )
        if handout["shown_to"] == "priya":
            expect(
                dana.post(
                    f"{base}/lore/{made['id']}/reveals",
                    json={
                        "discord": False,
                        "audience": {
                            "kind": "chosen",
                            "by": "players",
                            "people": [{"user_id": priya_user_id}],
                        },
                        "session_id": sessions["past"]["id"],
                    },
                ),
                200,
                201,
            )
        log(
            f"handout {handout['title']!r}"
            + (" shown to Priya" if handout["shown_to"] else "")
        )


def confirm_upcoming(dana: httpx.Client, session: dict) -> None:
    """Confirm the pencilled Session 3 — last, so its "is on" row is the
    newest thing the seed tells Priya (see `seed_sessions`)."""
    confirmed = expect(
        dana.post(f"{APP}/api/sessions/{session['id']}/confirm", json={}), 200
    )
    log(f"confirmed {confirmed['title']!r} for {confirmed.get('confirmed_time')}")


def seed_talk(
    dana: httpx.Client,
    priya: httpx.Client,
    campaign_id: str,
    sessions: dict[str, dict],
) -> None:
    """What the table said afterwards, and what it has agreed (lane 7, #733).

    J6's "discussed" act reads it and changes nothing, so it is scenery, made
    the way the people would make it: Priya asks the table about Session 2,
    Dana answers, and Priya marks the answer — each as themselves, through the
    discussions API, so every audience check and notification runs.

    Then the two things J6 proves Priya is **not** handed: Dana's note for GMs
    only inside Priya's thread, and a GMs-only thread about the same session.
    A journey needs one excluded audience to show the filter working, and
    "GMs only" is it; the crawl test in the backend does the thorough version.

    Last, a line and a veil in Table rules & safety — the GM's to write, every
    member's to read.
    """
    talk = FICTION["canon"]["talk"]
    board = f"{APP}/api/campaigns/{campaign_id}/discussions"
    seen = {t["title"] for t in expect(dana.get(board), 200)["threads"]}

    question = talk["question"]
    if question["title"] in seen:
        log(f"thread {question['title']!r} already exists — leaving it alone")
    else:
        about = {"kind": "session", "id": sessions[question["session"]]["id"]}
        thread = expect(
            priya.post(
                board,
                json={
                    "kind": "question",
                    "title": question["title"],
                    "body": question["body"],
                    "audience": {"kind": "table"},
                    "about": about,
                },
            ),
            201,
        )
        posts = f"{APP}/api/discussions/{thread['id']}/posts"
        answer = expect(dana.post(posts, json={"body": question["answer"]}), 201)
        expect(
            priya.post(
                f"{APP}/api/discussions/{thread['id']}/answer",
                json={"post_id": answer["id"]},
            ),
            200,
        )
        # After the answer, so the thread reads question, answer, note — and
        # Priya's copy reads question, answer.
        expect(
            dana.post(
                posts, json={"body": talk["gm_note"], "audience": {"kind": "gm"}}
            ),
            201,
        )
        log(f"Priya asked {question['title']!r}; Dana answered, with a note for GMs")

    gm_thread = talk["gm_thread"]
    if gm_thread["title"] not in seen:
        expect(
            dana.post(
                board,
                json={
                    "kind": "discussion",
                    "title": gm_thread["title"],
                    "body": gm_thread["body"],
                    "audience": {"kind": "gm"},
                    "about": {
                        "kind": "session",
                        "id": sessions[gm_thread["session"]]["id"],
                    },
                },
            ),
            201,
        )
        log(f"GMs-only thread {gm_thread['title']!r}")

    rules = expect(dana.get(f"{APP}/api/campaigns/{campaign_id}/safety"), 200)
    agreed = {e["text"] for e in rules.get("lines", []) + rules.get("veils", [])}
    for kind in ("line", "veil"):
        if talk[kind] in agreed:
            continue
        expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign_id}/safety/entries",
                json={"kind": kind, "text": talk[kind]},
            ),
            201,
        )
        log(f"Table rules & safety: the {kind} {talk[kind]!r}")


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


# ── J5's recording ────────────────────────────────────────────────────────────
#
# A played session whose audio went through the real pipeline: J5 is "after
# the session: the checklist, transcript and summary review", and there is
# nothing to review unless the backend transcribed, extracted, validated and
# composed something. So the seed does what the bot does at `/record stop` —
# writes one WAV per speaker and a speakers.json into the shared `audio_temp`
# volume, then tells the backend where they are — and the worker does the rest
# against the fake AI, which scripts what it hears and writes (fakes/fake_ai.py).
#
# **No audio is committed.** The WAVs are written here, at run time, by the
# stdlib `wave` module, into a named volume that `down -v` removes. They are a
# tone where each line is spoken and silence elsewhere: the fake transcriber
# never listens, but the pipeline drops a track with no audible sample in it
# (#348), and a tone is the least that is not silence.

#: What the bot writes: 16 kHz, mono, 16-bit (repo CLAUDE.md, "Recording
#: architecture").
SAMPLE_RATE = 16_000
#: The fake transcriber's pace, so a line's tone lasts as long as its words.
WORD_SECONDS = 0.4
#: One cycle of a quiet 400 Hz tone — forty samples at 16 kHz, so it repeats
#: with no seam.
_TONE = b"".join(
    struct.pack("<h", int(3000 * math.sin(2 * math.pi * i / 40))) for i in range(40)
)


def bot_call(method: str, path: str, **kwargs) -> httpx.Response:
    """Call the backend as the bot does: by service name, with `X-Bot-Key`.

    The key is `.env.e2e`'s, which the backend accepts and the fake bot checks
    (see `configure_instance`). It is sent and never logged.
    """
    if not BOT_API_KEY:
        fail("BOT_API_KEY is not in the seed's environment; it comes from .env.e2e")
    return httpx.request(
        method,
        f"{BACKEND}{path}",
        headers={"X-Bot-Key": BOT_API_KEY},
        timeout=30.0,
        **kwargs,
    )


def link_discord(
    client: httpx.Client, who: str, discord_user_id: str, user_id: str
) -> None:
    """Give *who* a verified Discord link through the product's own flow.

    What `/link` does in Discord, step for step: the bot stores a one-time token
    for the Discord account (`POST /api/bot/linking-tokens`, which lands as
    `discord_link:<token>` in Redis DB 0), the person opens `/auth/link?token=`
    while signed in and confirms, and the backend writes a verified `platform_link` and
    records the outcome for the bot to poll. Nothing is written behind the
    product's back, so attribution below resolves the track the way it would
    for a real table.
    """
    token = secrets.token_urlsafe(24)
    expect(
        bot_call(
            "POST",
            "/api/bot/linking-tokens",
            json={"token": token, "discord_user_id": discord_user_id},
        ),
        201,
    )
    asked = client.get(f"{APP}/auth/link", params={"token": token})
    if asked.status_code != 200 or 'action="/auth/link"' not in asked.text:
        fail(f"{who} wasn't asked to confirm the link (HTTP {asked.status_code})")
    landed = client.post(f"{APP}/auth/link", data={"token": token})
    if landed.status_code != 200 or "linked=discord" not in str(landed.url):
        fail(
            f"linking {who}'s Discord ended at {landed.url} "
            f"(HTTP {landed.status_code}), not on Profile with linked=discord"
        )
    status = expect(bot_call("GET", f"/api/bot/link-status/{token}"), 200)
    if not status.get("linked") or status.get("user_id") != user_id:
        fail(f"the bot's poll says {who}'s link did not happen: {status}")
    log(f"{who}'s Discord account is linked, through the bot's link-token flow")


def write_track(path: Path, spans: list[tuple[float, float]], seconds: int) -> None:
    """One speaker's track: the tone inside *spans*, silence everywhere else.

    Session-length, like every track the bot writes — each one is padded from
    the session's start, so the tracks are aligned with each other (#320).
    """
    total = SAMPLE_RATE * seconds
    frames = bytearray(total * 2)
    for start, end in spans:
        first = int(start * SAMPLE_RATE)
        last = min(total, int(end * SAMPLE_RATE))
        count = max(0, last - first)
        tone = (_TONE * (count // 40 + 1))[: count * 2]
        frames[first * 2 : first * 2 + len(tone)] = tone
    with wave.open(str(path), "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(SAMPLE_RATE)
        track.writeframes(bytes(frames))


def write_recording(session_id: str) -> Path:
    """Write the session's directory as the bot leaves it at `/record stop`."""
    session_dir = AUDIO_ROOT / session_id
    try:
        session_dir.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        fail(
            f"cannot write to {AUDIO_ROOT}. The seed plays the bot here, so its "
            "image owns the audio directory as the bot's does (Dockerfile, "
            "`e2e-fakes`); a volume some other image created first is root's."
        )
    seconds = int(RECORDING["duration_seconds"])
    speakers: dict[str, str] = {}
    for track in RECORDING["tracks"]:
        spans = [
            (float(line["at"]), line["at"] + len(line["text"].split()) * WORD_SECONDS)
            for line in RECORDING["lines"]
            if line["who"] == track["key"]
        ]
        write_track(session_dir / f"{track['discord_user_id']}.wav", spans, seconds)
        speakers[track["discord_user_id"]] = track["speaker_name"]
    (session_dir / "speakers.json").write_text(json.dumps(speakers), encoding="utf-8")
    log(
        f"wrote {len(speakers)} track(s) of {seconds}s and speakers.json to "
        f"{session_dir}"
    )
    return session_dir


def expected_audio_status(dana: httpx.Client, campaign_id: str) -> str:
    """What the recording's status should be right after it is processed (#834).

    Always `ready`, under every mode. Binning no longer happens the moment a
    transcript is saved — the default (`trash_after_approval`) waits for the
    GM to approve the summary, `retain_days` counts from transcription
    regardless of approval but only the nightly sweep acts on that, and
    `retain_indefinitely` never bins on its own. So J5 always gets a `ready`
    recording to review, with no campaign override needed to arrange it —
    unlike before #834, when the instance default bound this the instant
    `process_audio` finished and the campaign had to be given its own
    `retain_days` window (`RECORDING["audio_retention"]`, since removed) just
    to get a `ready` session to test approval against.
    """
    del dana, campaign_id  # kept for call-site stability; nothing to check live
    return "ready"


def wait_for_processing(
    dana: httpx.Client, session_id: str, timeout_seconds: float = 120.0
) -> dict:
    """Block until the worker has finished with the recording, either way."""
    deadline = time.monotonic() + timeout_seconds
    status = None
    while time.monotonic() < deadline:
        session = expect(dana.get(f"{APP}/api/sessions/{session_id}"), 200)
        status = session.get("audio_processing_status")
        if status == "failed":
            fail(
                "the pipeline failed on the seeded recording: "
                f"{session.get('audio_processing_error')!r}"
            )
        if status not in (None, "processing"):
            return session
        time.sleep(1.0)
    fail(
        f"the recording was still {status!r} after {timeout_seconds}s — the worker "
        "is not running, or it is waiting for a transcription slot that never frees"
    )
    raise AssertionError  # unreachable


def wait_for_checklist(
    dana: httpx.Client, session_id: str, timeout_seconds: float = 90.0
) -> dict:
    """Block until every post-session task has an outcome (#380).

    The summary fans out to the storyline, the journal entry, the title
    suggestions and the recap email; each records how it went on the session.
    J5 reads that checklist, so the seed waits for it to settle rather than
    handing J5 a row that is still running.
    """
    deadline = time.monotonic() + timeout_seconds
    tasks: dict = {}
    while time.monotonic() < deadline:
        session = expect(dana.get(f"{APP}/api/sessions/{session_id}"), 200)
        tasks = session.get("post_session_tasks") or {}
        if tasks and all(
            (entry or {}).get("status") in ("succeeded", "failed", "skipped")
            for entry in tasks.values()
        ):
            failed = {k: v for k, v in tasks.items() if v.get("status") == "failed"}
            if failed:
                fail(f"a post-session task failed on the seeded recording: {failed}")
            log(
                "post-session checklist: "
                + ", ".join(f"{k} {v.get('status')}" for k, v in sorted(tasks.items()))
            )
            return session
        time.sleep(1.0)
    fail(f"the post-session tasks never settled within {timeout_seconds}s: {tasks}")
    raise AssertionError  # unreachable


def check_review_material(dana: httpx.Client, session: dict) -> None:
    """Assert the pipeline produced what J5 reads, from the scripted fakes.

    Each of these is one line and each names its own failure: a fake that has
    drifted from a wire shape, or a pipeline change that altered what a GM is
    handed, is found here rather than as a J5 step failing for a reason nobody
    can see.
    """
    session_id = session["id"]
    transcript = session.get("transcript") or ""
    for line in RECORDING["lines"]:
        if line["text"] not in transcript:
            fail(f"the transcript is missing a scripted line: {line['text']!r}")

    summary = session.get("summary") or ""
    for beat in RECORDING["beats"]:
        if beat.get("cite") and beat.get("recap") and beat["recap"] not in summary:
            fail(
                f"the recap is missing a verified event's paragraph: {beat['recap']!r}"
            )
    if not summary.rstrip().endswith(RECORDING["whats_next"]):
        fail(f"the recap does not end on What's next: {summary[-200:]!r}")

    run = expect(
        dana.get(f"{APP}/api/sessions/{session_id}/summarisation-runs/latest"), 200
    )
    if not run.get("used_beats"):
        fail(f"the summary did not come from beats — it fell back to prose: {run}")
    beats = run.get("beats") or []
    want_ok = sum(1 for beat in RECORDING["beats"] if beat.get("cite"))
    verified = [beat for beat in beats if beat.get("verified")]
    failed = [beat for beat in beats if not beat.get("verified")]
    admin = [beat for beat in verified if beat.get("kind") == "table_admin"]
    if len(verified) != want_ok or len(failed) != 1 or len(admin) != 1:
        fail(
            f"expected {want_ok} verified beats (one table_admin) and 1 that fails "
            f"verification; the run has {len(verified)} verified, {len(admin)} "
            f"table_admin and {len(failed)} failed: "
            f"{[(b.get('kind'), b.get('verified'), b.get('problems')) for b in beats]}"
        )
    log(
        f"run: {len(verified)} beat(s) verified ({len(admin)} table_admin), "
        f"{len(failed)} failed — {failed[0].get('problems')}"
    )

    proposals = expect(
        dana.get(f"{APP}/api/sessions/{session_id}/attendance-proposals"), 200
    )
    proposed = {
        p.get("display_name"): p.get("source") for p in proposals.get("proposals", [])
    }
    unmatched = proposals.get("unmatched_speakers") or []
    for track in RECORDING["tracks"]:
        person = PEOPLE[track["key"]]
        if track["linked"] and proposed.get(person["name"]) != "spoke":
            fail(f"{person['name']} was not proposed as having spoken: {proposals}")
        if not track["linked"] and track["speaker_name"] not in unmatched:
            fail(
                f"{track['speaker_name']!r} should be an unmatched speaker: {proposals}"
            )
    log(f"attendance: proposed {proposed}, unmatched {unmatched}")


def seed_recording(
    clients: dict[str, httpx.Client], ids: dict[str, str], campaign_id: str
) -> list[dict]:
    """Sessions 4, 5 and 6 — one per project — recorded, transcribed, summarised.

    J5 approves, strikes, rewords and rewrites; the three Playwright projects
    share this database and run one after another. So each project reviews an
    evening of its own (`recording.sessions`, keyed by project), and nothing
    one of them does — or fails to undo — reaches the next.

    Returns the sessions as the GM reads them once the pipeline is done.
    """
    dana = clients["dana"]
    existing = {
        item.get("title"): item
        for item in expect(dana.get(f"{APP}/api/campaigns/{campaign_id}/sessions"), 200)
    }
    wanted = RECORDING["sessions"]
    if all(evening["title"] in existing for evening in wanted):
        sessions = []
        for evening in wanted:
            title = evening["title"]
            session = expect(
                dana.get(f"{APP}/api/sessions/{existing[title]['id']}"), 200
            )
            if not session.get("transcript"):
                fail(
                    f"{title!r} exists but was never transcribed. The seed does "
                    "not repair a half-seeded stack; `make journeys` starts from "
                    "`down -v`."
                )
            sessions.append(session)
        log("the recorded sessions are already there — leaving them alone")
        return sessions
    if any(evening["title"] in existing for evening in wanted):
        fail(
            "some of the recorded sessions exist and some do not. The seed does "
            "not repair a half-seeded stack; `make journeys` starts from `down -v`."
        )

    # Whose Discord accounts are linked, the product's way — once, for all
    # three evenings.
    for track in RECORDING["tracks"]:
        if track["linked"]:
            key = track["key"]
            link_discord(clients[key], key, track["discord_user_id"], ids[key])

    # Left `ready` by every mode now (#834) — no campaign override needed to
    # arrange it. Still checked, so a regression that reintroduces binning on
    # transcription fails here with a clear reason rather than as a mystery in
    # J5, which needs `ready` audio to review before it approves anything.
    expected = expected_audio_status(dana, campaign_id)
    if expected != "ready":
        fail(
            "the recordings would be binned on transcription, so J5 would have no "
            "audio waiting on its GM"
        )

    # The evenings themselves, all made before any is recorded: made after
    # the other three, in this order, they take the next numbers (#760, D86).
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    made = []
    for evening in wanted:
        session = expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign_id}/sessions",
                json={
                    "title": evening["title"],
                    "description": (
                        "Back to the customs house at low tide, for the pages "
                        "the ledger is missing."
                    ),
                    "scheduling_mode": "direct",
                    "proposed_times": [
                        (now - timedelta(days=int(evening["days_ago"]))).isoformat()
                    ],
                },
            ),
            201,
        )
        if session.get("number") != evening["number"]:
            fail(
                f"{evening['title']!r} is numbered {session.get('number')!r}; "
                f"identities.json says {evening['number']}"
            )
        expect(dana.post(f"{APP}/api/sessions/{session['id']}/complete"), 200)
        log(
            f"created and completed {evening['title']!r} (Session "
            f"{session['number']}, {evening['project']}'s to review)"
        )
        made.append(session)

    # Recorded one at a time: each fans out to the storyline, which rebuilds
    # the whole body, and three at once would only race to the same answer.
    return [record_one(dana, session, expected) for session in made]


def record_one(dana: httpx.Client, session: dict, expected: str) -> dict:
    """Play the bot at `/record stop` for one evening, and wait for the result."""
    session_dir = write_recording(session["id"])

    # The hand-off, exactly as the bot's recording cog makes it at stop.
    expect(
        bot_call(
            "POST",
            f"/api/bot/sessions/{session['id']}/audio",
            json={
                "session_dir": str(session_dir),
                "guild_id": CAMPAIGN["guild_id"],
                "channel_id": CAMPAIGN["notification_channel_id"],
                "duration_seconds": int(RECORDING["duration_seconds"]),
            },
        ),
        202,
    )
    log(f"handed {session['title']!r} to the backend, as the bot does")

    processed = wait_for_processing(dana, session["id"])
    status = processed.get("audio_processing_status")
    if status != expected:
        fail(f"the recording ended {status!r}; the retention policy says {expected!r}")
    log(f"the recording was transcribed and summarised, and is {status}")

    check_review_material(dana, processed)
    return wait_for_checklist(dana, session["id"])


# ── Entry point ───────────────────────────────────────────────────────────────


def seed_person(client: httpx.Client, who: str) -> None:
    """Whatever `identities.json` says about somebody that the sign-in cannot.

    Pronouns, today (#653). An OIDC token carries a name and an email and not
    much else, so a person who has them in the fiction only has them in Wayside
    Table once they have been set — and they are drawn wherever a person is
    named, which is several surfaces' business rather than Profile's alone.
    Seeding them makes the fiction true from the first screen instead of from
    whichever journey happened to set them, which is an ordering between specs
    nobody should have to know about.
    """
    person = PEOPLE.get(who, {})
    # A zone only where the fiction gives one (J2's own player): everybody
    # else reads times in the campaign's, which is what a real table's players
    # mostly do.
    changes = {
        field: person[field] for field in ("pronouns", "timezone") if person.get(field)
    }
    if not changes:
        return
    expect(client.patch(f"{APP}/api/me", json=changes), 200)
    log(f"{who}: {changes}")


# ── J2's own player (lane 10, #736) ───────────────────────────────────────────

#: Who J2's Discord-DM and email legs happen to. Her own because both change
#: her notification grid — Sessions by DM on, Sessions email stopped — and
#: Priya's grid is what every other journey's notifications are delivered by.
J2_PLAYER = "ines"


def seed_notified(who: str) -> None:
    """Sign *who* in for the first time and link her Discord, the bot's way.

    She is in no seeded campaign: J2 adds her to the ones it makes, so its
    sessions' notices are hers and no other journey's. The link is what puts
    the Discord DM column on her grid (D36) and gives the DM somewhere to go.
    """
    person = PEOPLE[who]
    client = sign_in(who)
    seed_person(client, who)
    user_id = expect(client.get(f"{APP}/api/me"), 200)["id"]
    link_discord(client, who, person["discord_user_id"], user_id)


# ── J4's campaign: the table on the night (#731) ──────────────────────────────


def seed_table(dana: httpx.Client) -> dict:
    """The Lanterns of Cortal: what J4 runs a session of, and what it keeps.

    A campaign of its own for the reason ``identities.json``'s ``table``
    block gives: running an evening moves the calendar, and The Amberwake
    Accord's calendar is every other journey's scenery. The evenings are J4's
    to make, one per project, at run time. Its player is Joaquín, signed in
    here for the first time and given a verified Discord link the way Priya's
    is, because the evenings' bell rows would otherwise be Priya's (the
    ``table`` block says why that matters).

    What is here is what a GM has before the night: a wiki entry, a rules pack
    imported through the GM's own import (``POST
    /campaigns/{id}/content-packs``, with the affirmation a GM gives in the
    dialog), and two scenes — one for the night's cards and one still empty.
    It ends by asking Find's own search for both halves, so a campaign whose
    rules the search cannot see stops here rather than inside J4.
    """
    table = TABLE["campaign"]
    existing = find_campaign(dana, table["name"])
    if existing:
        log(f"campaign {table['name']!r} already exists — leaving it alone")
        return existing

    systems = expect(dana.get(f"{APP}/api/game-systems"), 200)
    system = next(
        (s for s in systems if s.get("key") == table["game_system_key"]), None
    )
    if system is None:
        fail(
            f"no {table['game_system_key']!r} game system in the registry, and "
            "the rules search needs one"
        )
    campaign = expect(
        dana.post(
            f"{APP}/api/campaigns",
            json={
                "name": table["name"],
                "description": table["description"],
                "timezone": table["timezone"],
                "ai_enabled": True,
                "reminder_offsets_minutes": [1440, 60],
                "game_system_id": system["id"],
                "game_system": system["name"],
            },
        ),
        201,
    )
    # The create drops the Discord fields (see `seed_campaign`), so they are
    # patched on.
    campaign = expect(
        dana.patch(
            f"{APP}/api/campaigns/{campaign['id']}",
            json={
                "guild_id": table["guild_id"],
                "notification_channel_id": table["notification_channel_id"],
            },
        ),
        200,
    )
    who = TABLE["player"]
    player = sign_in(who)
    seed_person(player, who)
    player_id = expect(player.get(f"{APP}/api/me"), 200)["id"]
    link_discord(player, who, TABLE["player_discord_user_id"], player_id)
    expect(
        dana.post(
            f"{APP}/api/campaigns/{campaign['id']}/members",
            json={"user_id": player_id},
        ),
        201,
    )
    log(
        f"created campaign {table['name']!r} ({system['short_name']}, guild "
        f"{table['guild_id']}), {PEOPLE[who]['name']} playing"
    )

    wiki = TABLE["wiki"]
    expect(
        dana.post(
            f"{APP}/api/campaigns/{campaign['id']}/lore",
            json={
                "entry_type": wiki["entry_type"],
                "title": wiki["title"],
                "pronouns": wiki["pronouns"],
                "body": wiki["body"],
            },
        ),
        201,
    )

    rules = TABLE["rules"]
    affirmation = expect(dana.get(f"{APP}/api/content-packs/affirmation"), 200)
    imported = expect(
        dana.post(
            f"{APP}/api/campaigns/{campaign['id']}/content-packs",
            files={
                "file": (
                    rules["file"],
                    json.dumps(rules["records"]).encode("utf-8"),
                    "application/json",
                )
            },
            data={
                "system_key": table["game_system_key"],
                "affirmed": "true",
                "affirmation_version": affirmation["version"],
                "default_visibility": "members",
            },
        ),
        201,
    )
    got = (imported.get("pack") or {}).get("counts", {}).get("records")
    if got != len(rules["records"]):
        fail(f"the rules pack imported {got} record(s), not {len(rules['records'])}")

    for key in ("filled", "empty"):
        expect(
            dana.post(
                f"{APP}/api/campaigns/{campaign['id']}/scenes",
                json={"name": TABLE["scenes"][key]},
            ),
            201,
        )
    log(
        f"wiki entry {wiki['title']!r}, {got} rules, scenes "
        f"{TABLE['scenes']['filled']!r} and {TABLE['scenes']['empty']!r}"
    )

    # Find's own question, as the GM asks it: the wiki entry and a rule both
    # mention the curfew.
    found = expect(
        dana.get(
            f"{APP}/api/campaigns/{campaign['id']}/search-all",
            params={"q": "curfew", "kinds": "wiki,rule"},
        ),
        200,
    )
    kinds = {item.get("kind") for item in found.get("items", [])}
    if kinds != {"wiki", "rule"}:
        fail(
            f"Find's search for 'curfew' found {sorted(kinds)}, not the wiki and a rule"
        )
    return campaign


# ── J3's campaign: a GM prepping the next session (#732) ──────────────────────


def seed_prep(dana: httpx.Client) -> dict:
    """The Saltglass Survey: what J3 preps a session of.

    A campaign of its own, with no players and no Discord, for the reason
    ``identities.json``'s ``prep`` block gives: J3 makes the sessions it preps,
    and every session made tells its players — J2 reads Priya's bell and J4
    Joaquín's. Here nobody is told anything.

    What is here is what a GM has between sessions: one played session with a
    recap (the sheet's "Where we left it"), two open quests (the Quests
    drawer; one the players can see), and a rules pack with a creature and a
    rule (Rules & bestiary, which groups them as Bestiary and Rules). It ends
    by asking the rules search for the creature, so a pack the search cannot
    see stops here rather than inside J3.
    """
    prep = FICTION["prep"]
    info = prep["campaign"]
    existing = find_campaign(dana, info["name"])
    if existing:
        log(f"campaign {info['name']!r} already exists — leaving it alone")
        return existing

    systems = expect(dana.get(f"{APP}/api/game-systems"), 200)
    system = next((s for s in systems if s.get("key") == info["game_system_key"]), None)
    if system is None:
        fail(
            f"no {info['game_system_key']!r} game system in the registry, and "
            "the rules search needs one"
        )
    campaign = expect(
        dana.post(
            f"{APP}/api/campaigns",
            json={
                "name": info["name"],
                "description": info["description"],
                "timezone": info["timezone"],
                "ai_enabled": True,
                "reminder_offsets_minutes": [1440],
                "game_system_id": system["id"],
                "game_system": system["name"],
            },
        ),
        201,
    )
    cid = campaign["id"]

    # One evening played, a fortnight ago, and its recap: the last lines of it
    # are "Where we left it" on every sheet J3 opens.
    played = prep["played"]
    when = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    session = expect(
        dana.post(
            f"{APP}/api/campaigns/{cid}/sessions",
            json={
                "title": played["title"],
                "scheduling_mode": "direct",
                "proposed_times": [(when - timedelta(days=14)).isoformat()],
            },
        ),
        201,
    )
    expect(dana.post(f"{APP}/api/sessions/{session['id']}/complete"), 200)
    expect(
        dana.patch(
            f"{APP}/api/sessions/{session['id']}", json={"summary": played["recap"]}
        ),
        200,
    )

    # Quests are wiki pages now (lane 8 PR 4): "player_visible" became the
    # page's own audience — table for a quest the players can see, else GM-only.
    for quest in prep["quests"]:
        expect(
            dana.post(
                f"{APP}/api/campaigns/{cid}/lore/quests",
                json={
                    "title": quest["title"],
                    "status": quest["status"],
                    "audience_kind": "table" if quest["player_visible"] else "gm",
                },
            ),
            201,
        )

    rules = prep["rules"]
    affirmation = expect(dana.get(f"{APP}/api/content-packs/affirmation"), 200)
    imported = expect(
        dana.post(
            f"{APP}/api/campaigns/{cid}/content-packs",
            files={
                "file": (
                    rules["file"],
                    json.dumps(rules["records"]).encode("utf-8"),
                    "application/json",
                )
            },
            data={
                "system_key": info["game_system_key"],
                "affirmed": "true",
                "affirmation_version": affirmation["version"],
                "default_visibility": "members",
            },
        ),
        201,
    )
    got = (imported.get("pack") or {}).get("counts", {}).get("records")
    if got != len(rules["records"]):
        fail(
            f"the prep rules pack imported {got} record(s), not {len(rules['records'])}"
        )

    creature = next(r for r in rules["records"] if r["kind"] == "creature")
    found = expect(
        dana.get(
            f"{APP}/api/campaigns/{cid}/search-all",
            params={"q": creature["name"], "kinds": "rule"},
        ),
        200,
    )
    if creature["name"] not in {item.get("title") for item in found.get("items", [])}:
        fail(f"the rules search cannot find {creature['name']!r} in {info['name']!r}")
    log(
        f"created campaign {info['name']!r} ({system['short_name']}): "
        f"{played['title']!r} played and recapped, {len(prep['quests'])} open "
        f"quests, {got} rules"
    )
    return campaign


# ── J7's campaign: a character, from the first step to level 2 (#737) ─────────


def mini_pack(name: str) -> tuple[bytes, str, int]:
    """A mini character pack as the ``.qbpack`` a GM would upload.

    Read from the backend's own tree (``tests/fixtures/packs/<name>/``,
    which this image carries: it is built from the backend's), zipped here.
    One source for the backend's tests, the demo seed and this — a copy under
    ``e2e/`` would be a second set of rules to keep in step.
    """
    folder = BACKEND_ROOT / "tests" / "fixtures" / "packs" / name
    if not (folder / "manifest.json").is_file():
        fail(
            f"no mini character pack at {folder}. The seed's image is built from "
            "the backend's (Dockerfile, `e2e-fakes`), which carries tests/."
        )
    records = (folder / "records.jsonl").read_text(encoding="utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for member in ("manifest.json", "records.jsonl"):
            archive.writestr(member, (folder / member).read_bytes())
    count = sum(1 for line in records.splitlines() if line.strip())
    return buffer.getvalue(), f"{name}.qbpack", count


def seed_sheets(dana: httpx.Client, priya: httpx.Client, priya_user_id: str) -> dict:
    """The Blackfen Warrant: where J7 starts a character and levels it up.

    A campaign of its own for the reasons ``identities.json``'s ``sheets``
    block gives. What is here is what a table has before anyone starts a
    character: Pathfinder 2e from the registry (a sheet's definition is its
    system's), a Discord server of its own (an evening is started by starting
    its recording), the mini character pack imported through the GM's own
    import with the affirmation, and Odile Marsh's page with her block —
    made through the sheet's own route, from the built-in definition's
    fixture, with nothing shown.

    It ends by reading what J7 depends on: the rules search finds the class
    J7 chooses, and Priya is handed Odile's page with no block on it.
    """
    spec = FICTION["sheets"]
    info = spec["campaign"]
    existing = find_campaign(dana, info["name"])
    if existing:
        log(f"campaign {info['name']!r} already exists — leaving it alone")
        return existing

    systems = expect(dana.get(f"{APP}/api/game-systems"), 200)
    system = next((s for s in systems if s.get("key") == info["game_system_key"]), None)
    if system is None:
        fail(
            f"no {info['game_system_key']!r} game system in the registry, and a "
            "character's sheet is its system's"
        )
    campaign = expect(
        dana.post(
            f"{APP}/api/campaigns",
            json={
                "name": info["name"],
                "description": info["description"],
                "timezone": info["timezone"],
                "ai_enabled": True,
                "reminder_offsets_minutes": [1440, 60],
                "game_system_id": system["id"],
                "game_system": system["name"],
            },
        ),
        201,
    )
    cid = campaign["id"]
    # The create drops the Discord fields (see `seed_campaign`).
    campaign = expect(
        dana.patch(
            f"{APP}/api/campaigns/{cid}",
            json={
                "guild_id": info["guild_id"],
                "notification_channel_id": info["notification_channel_id"],
            },
        ),
        200,
    )
    expect(
        dana.post(
            f"{APP}/api/campaigns/{cid}/members", json={"user_id": priya_user_id}
        ),
        201,
    )

    # The character content, through the GM's own import.
    data, filename, count = mini_pack(spec["pack"])
    affirmation = expect(dana.get(f"{APP}/api/content-packs/affirmation"), 200)
    imported = expect(
        dana.post(
            f"{APP}/api/campaigns/{cid}/content-packs",
            files={"file": (filename, data, "application/zip")},
            data={
                "system_key": info["game_system_key"],
                "affirmed": "true",
                "affirmation_version": affirmation["version"],
                "default_visibility": "members",
            },
        ),
        201,
    )
    got = (imported.get("pack") or {}).get("counts", {}).get("records")
    if got != count:
        fail(f"the character pack imported {got} record(s), not {count}")

    # Odile Marsh: a page the table reads, and her block, which it does not.
    block = spec["block"]
    page = expect(
        dana.post(
            f"{APP}/api/campaigns/{cid}/lore",
            json={
                "entry_type": block["entry_type"],
                "title": block["title"],
                "pronouns": block["pronouns"],
                "body": block["body"],
                "audience": {"kind": "table"},
            },
        ),
        201,
    )
    fixture = json.loads(
        (BACKEND_ROOT / "app" / "sheets" / "builtin" / block["fixture"]).read_text(
            encoding="utf-8"
        )
    )
    sheet = expect(
        dana.post(
            f"{APP}/api/campaigns/{cid}/lore/{page['id']}/sheet",
            json={"data": fixture["data"]},
        ),
        201,
    )
    if sheet.get("entity_kind") != "creature":
        fail(f"{block['title']}'s sheet is a {sheet.get('entity_kind')!r}, not a block")
    groups = expect(
        dana.get(f"{APP}/api/campaigns/{cid}/sheets/{sheet['id']}/reveal"), 200
    )
    labels = {g["label"] for g in groups.get("groups", [])}
    offered = (*block["show"], *block["keep"], block["never"])
    missing = [g for g in offered if g not in labels]
    if missing or any(g.get("shown") for g in groups.get("groups", [])):
        fail(
            f"{block['title']}'s block should offer {missing} to show, with "
            f"nothing shown yet: {groups}"
        )

    # What J7 depends on, read the way J7 will meet it.
    wanted = spec["character"]["class"]
    found = expect(
        dana.get(
            f"{APP}/api/campaigns/{cid}/search-all",
            params={"q": wanted, "kinds": "rule"},
        ),
        200,
    )
    if wanted not in {item.get("title") for item in found.get("items", [])}:
        fail(f"the rules search cannot find the class {wanted!r} in {info['name']!r}")
    theirs = expect(priya.get(f"{APP}/api/campaigns/{cid}/lore/{page['id']}"), 200)
    seen = json.dumps(theirs)
    secret = (*block["shown"], *block["hidden"], block["gm_note"])
    leaked = [phrase for phrase in secret if phrase in seen]
    if leaked:
        fail(f"Priya is handed {leaked} of a block nobody has shown her")
    log(
        f"created campaign {info['name']!r} ({system['short_name']}, guild "
        f"{info['guild_id']}), Priya playing: {got} character records, and "
        f"{block['title']!r} with a block the table has not been shown"
    )
    return campaign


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
    ossian = seed_character(dana, campaign["id"], priya_id)
    sessions, created_upcoming = seed_sessions(dana, campaign["id"])
    seed_canon(dana, campaign["id"], sessions)
    seed_wiki_scenery(dana, campaign["id"], sessions, ossian, priya_id)
    seed_talk(dana, priya, campaign["id"], sessions)

    # J5's: after the three, so they are Sessions 4, 5 and 6.
    dana_id = expect(dana.get(f"{APP}/api/me"), 200)["id"]
    seed_recording(
        {"dana": dana, "priya": priya},
        {"dana": dana_id, "priya": priya_id},
        campaign["id"],
    )
    # Their recaps are chapters of the story too, written by the same fan-out
    # the other two were. J6 counts the chapters, so the seed waits for them.
    wait_for_storyline(
        dana,
        campaign["id"],
        [
            CAMPAIGN["earlier_session_title"],
            *(evening["title"] for evening in RECORDING["sessions"]),
            CAMPAIGN["past_session_title"],
        ],
    )

    if created_upcoming:
        confirm_upcoming(dana, sessions["next"])
        # Confirming Session 3 published a `session_confirmed` event, and the
        # campaign has a guild, so it went down the durable Redis stream rather
        # than to email. Asserting it arrived is what proves the whole path —
        # Celery, the broker, the stream, and the fake bot's consumer group —
        # before any journey depends on it.
        wait_for_bot_event("session_confirmed")

    # J4's. Last, so The Amberwake Accord's Sessions 1 to 6 are numbered as
    # they always were; this campaign numbers its own.
    seed_table(dana)
    # J3's, which numbers its own sessions too.
    seed_prep(dana)
    # J7's: the character content, and a block nobody has been shown.
    seed_sheets(dana, priya, priya_id)
    # J2's own player, for the Discord DM and the email she stops.
    seed_notified(J2_PLAYER)

    # Read the world back as the player, which is the assertion that matters:
    # the seed is only done when the person the journeys sign in as can see it.
    theirs = find_campaign(priya, CAMPAIGN["name"])
    if theirs is None:
        fail("Priya cannot see the campaign she was added to")
    log(f"Priya sees {theirs['name']} as {theirs.get('my_role')}")

    log("done")


if __name__ == "__main__":
    main()
