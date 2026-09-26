"""An anonymous submission is anonymous (#121, T3): the proof.

#121's acceptance is "a flag reaches the GM without identity in any log line",
and the drawing promises "Not even Dana can see who sent it". Each test below
closes one way the sender could be found:

* **the schema** — no column of ``safety_submissions`` refers to a user, and
  none holds a moment rather than a day;
* **every row in the database** — sending leaves the sender's id, name and
  email in no row that did not already have them;
* **the notification** — only GMs are told, about the campaign, and ``notify``
  is never given an ``actor_id``;
* **the application's logs** — the log context's ``user_id`` is cleared for the
  whole request (with a control proving the capture would have seen it);
* **the access logs** — uvicorn's line and slowapi's rate-limit warning for the
  path are dropped, and nginx's config turns both of its logs off for it.
"""

import inspect
import json
import logging
import re
import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import Text, cast, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base
from app.logging_config import (
    UNLOGGED_PATHS,
    _ContextInjectingFormatter,
    install_unlogged_filters,
    user_id_ctx,
)
from app.models.campaign import Campaign
from app.models.notification import Notification, NotificationKind
from app.models.safety import SafetySubmission
from app.models.user import User
from app.services import notification_service, safety_service

BACKEND_ROOT = Path(__file__).resolve().parent.parent
MIGRATION = (
    BACKEND_ROOT / "alembic" / "versions" / "7e5afe7a1b2c_table_rules_and_safety.py"
)
NGINX_CONF = BACKEND_ROOT.parent / "frontend" / "nginx.conf"

#: A name and address nothing else in the suite uses, so a trace of them is
#: unmistakable.
SENDER_NAME = "Ottoline Brackwater-Sedge"
SENDER_EMAIL = "ottoline.brackwater@sender.example"


def _submissions(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/safety/submissions"


@pytest.fixture
async def sender(db: AsyncSession, player_user: User) -> User:
    player_user.display_name = SENDER_NAME
    player_user.email = SENDER_EMAIL
    await db.flush()
    return player_user


# ── The schema ───────────────────────────────────────────────────────────────


def test_a_submission_has_no_column_that_could_name_anyone():
    table = SafetySubmission.__table__
    assert set(table.columns.keys()) == {
        "id",
        "campaign_id",
        "kind",
        "text",
        "session_id",
        "submitted_on",
    }
    for column in table.columns:
        assert not any(
            fk.column.table.name == "users" for fk in column.foreign_keys
        ), column.name
        # A day, never a moment (T3).
        assert column.type.__class__.__name__ not in {"DateTime", "TIMESTAMP", "Time"}


async def test_the_live_table_agrees(db: AsyncSession):
    """``create_all``'s table, read back from Postgres: no timestamp or time
    column, and no foreign key to ``users``."""
    types = await db.execute(
        text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name = 'safety_submissions' "
            "AND table_schema = current_schema()"
        )
    )
    found = dict(types.all())
    assert found["submitted_on"] == "date"
    assert not [t for t in found.values() if "time" in t]
    to_users = await db.scalar(
        text(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conrelid = 'safety_submissions'::regclass AND contype = 'f' "
            "AND confrelid = 'users'::regclass"
        )
    )
    assert to_users == 0


def test_the_migration_agrees():
    """The table production gets is made by the migration, not ``create_all``."""
    source = MIGRATION.read_text(encoding="utf-8")
    block = source.split("CREATE TABLE IF NOT EXISTS safety_submissions", 1)[1]
    block = block.split('"""', 1)[0]
    assert "users" not in block
    assert "TIMESTAMP" not in block.upper()
    assert "submitted_on  DATE NOT NULL" in block


def test_the_service_is_never_given_the_sender():
    """The function that writes the row has no parameter a sender could
    arrive by, so no later change can store one without changing this."""
    params = set(inspect.signature(safety_service.submit).parameters)
    assert params == {"db", "campaign", "kind", "text", "session_id"}


# ── Every row in the database ────────────────────────────────────────────────


async def _traces(db: AsyncSession, user: User) -> dict[str, int]:
    """Every column of every table, cast to text, searched for the user's id,
    name or email. What comes back is where they appear, and how often."""
    needles = [str(user.id), SENDER_NAME, SENDER_EMAIL]
    found: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            as_text = cast(column, Text)
            count = await db.scalar(
                select(func.count())
                .select_from(table)
                .where(or_(*(as_text.contains(n) for n in needles)))
            )
            if count:
                found[f"{table.name}.{column.name}"] = count
    return found


async def test_sending_leaves_the_sender_in_no_row(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    sender: User,
):
    before = await _traces(db, sender)
    # The scan does see them — as a member and a user — or it proves nothing.
    assert "users.id" in before
    assert "campaign_members.user_id" in before

    for kind in ("line", "veil", "unsure", "concern"):
        resp = await player_client.post(
            _submissions(campaign_with_player),
            json={"kind": kind, "text": "The drowning scene"},
        )
        assert resp.status_code == 201

    assert await _traces(db, sender) == before
    assert await safety_service.waiting_count(db, campaign_with_player.id) == 4


# ── The notification ─────────────────────────────────────────────────────────


async def test_the_bell_row_goes_to_gms_about_the_campaign(
    db: AsyncSession,
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    sender: User,
):
    await player_client.post(
        _submissions(campaign_with_player), json={"kind": "veil", "text": "Drowning"}
    )
    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.campaign_id == campaign_with_player.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert [(r.user_id, r.kind, r.subject_type, r.subject_id) for r in rows] == [
        (
            gm_user.id,
            NotificationKind.safety_waiting.value,
            "campaign",
            campaign_with_player.id,
        )
    ]


@pytest.fixture
def notify_calls(monkeypatch) -> list[dict]:
    calls: list[dict] = []
    real = notification_service.notify

    async def spy(db, **kwargs):
        calls.append(kwargs)
        return await real(db, **kwargs)

    monkeypatch.setattr(notification_service, "notify", spy)
    return calls


async def test_notify_is_never_given_an_actor_when_a_player_sends(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    notify_calls: list[dict],
):
    """``notify`` drops the actor from the recipients, so passing the sender as
    one would be the leak: see the GM case below."""
    resp = await player_client.post(
        _submissions(campaign_with_player),
        json={"kind": "concern", "text": "It went too far"},
    )
    assert resp.status_code == 201
    (call,) = notify_calls
    assert call["kind"] == NotificationKind.safety_waiting
    assert call.get("actor_id") is None
    assert player_user.id not in set(call["recipients"])


async def test_notify_is_never_given_an_actor_when_a_gm_sends(
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    notify_calls: list[dict],
):
    """A GM who flags is told like every other GM. Were they passed as the
    actor, they would be the one GM not told — which would name them."""
    resp = await gm_client.post(
        _submissions(campaign), json={"kind": "concern", "text": "It went too far"}
    )
    assert resp.status_code == 201
    (call,) = notify_calls
    assert call.get("actor_id") is None
    assert gm_user.id in set(call["recipients"])


# ── The application's logs ───────────────────────────────────────────────────


class _Capture(logging.Handler):
    """Every record, formatted exactly as production formats it.

    ``server`` is the ones written while the app was handling a request: those
    carry ``RequestIDMiddleware``'s request id. The rest were written by the
    test itself (httpx's client, say), in the test's own log context.
    """

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.setFormatter(
            _ContextInjectingFormatter(
                fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
                rename_fields={"levelname": "level", "name": "logger"},
            )
        )
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(self.format(record))

    @property
    def server(self) -> list[dict]:
        records = [json.loads(line) for line in self.lines]
        return [r for r in records if r.get("request_id", "-") != "-"]


@pytest.fixture
def captured():
    root = logging.getLogger()
    handler = _Capture()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


@pytest.fixture
def signed_in_as(sender: User):
    """What ``get_current_user`` does in production, which the suite's auth
    override skips: put the user's id into the log context."""
    token = user_id_ctx.set(str(sender.id))
    try:
        yield sender
    finally:
        user_id_ctx.reset(token)


async def test_the_capture_would_see_the_user_on_any_other_request(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    signed_in_as: User,
    captured: _Capture,
    monkeypatch,
):
    """The control. Without it, the test below could pass because the log
    context never reached the app at all."""
    real = safety_service.list_entries

    async def noisy(db, campaign_id):
        logging.getLogger("app.test").warning("reading the lists")
        return await real(db, campaign_id)

    monkeypatch.setattr(safety_service, "list_entries", noisy)
    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/safety")
    assert resp.status_code == 200
    mine = [r for r in captured.server if r["message"] == "reading the lists"]
    assert mine and all(r["user_id"] == str(signed_in_as.id) for r in mine)


async def test_no_log_line_written_while_sending_names_the_sender(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    signed_in_as: User,
    captured: _Capture,
    monkeypatch,
):
    # Make the request log something from inside: the broker refusing the
    # delivery is logged by ``_queue_delivery`` as a warning.
    from app.tasks.notifications import deliver_notification

    def refuse(*args, **kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr(deliver_notification, "delay", refuse)

    resp = await player_client.post(
        _submissions(campaign_with_player),
        json={"kind": "concern", "text": "The drowning scene"},
    )
    assert resp.status_code == 201
    server = captured.server
    inside = [r for r in server if "Could not queue delivery" in r["message"]]
    assert inside, "the request logged nothing, so this proves nothing"
    for record in server:
        assert record["user_id"] == "-"
        line = json.dumps(record)
        assert str(signed_in_as.id) not in line
        assert SENDER_NAME not in line
        assert SENDER_EMAIL not in line


# ── The access logs ──────────────────────────────────────────────────────────


def _access_record(path: str) -> logging.LogRecord:
    """A record as uvicorn writes it: ``(client, method, path, version,
    status)``, pinned by ``test_uvicorn_still_logs_the_way_the_filter_reads``."""
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("203.0.113.7:51234", "POST", path, "1.1", 201),
        None,
    )


def test_uvicorn_drops_the_submission_path_and_only_it():
    install_unlogged_filters()
    access = logging.getLogger("uvicorn.access")
    cid = uuid.uuid4()
    for path in (
        f"/api/campaigns/{cid}/safety/submissions",
        f"/api/campaigns/{cid}/safety/submissions/",
        f"/api/campaigns/{cid}/safety/submissions?x=1",
    ):
        assert access.filter(_access_record(path)) is False, path
    # The GMs' side of the queue, and everything else, is still logged.
    for path in (
        f"/api/campaigns/{cid}/safety",
        f"/api/campaigns/{cid}/safety/entries",
        f"/api/campaigns/{cid}/safety/submissions/{uuid.uuid4()}",
        f"/api/campaigns/{cid}/safety/submissions/{uuid.uuid4()}/accept",
        f"/api/campaigns/{cid}/sessions",
    ):
        assert access.filter(_access_record(path)), path


def test_installing_twice_adds_one_filter():
    install_unlogged_filters()
    install_unlogged_filters()
    access = logging.getLogger("uvicorn.access")
    assert len([f for f in access.filters if type(f).__name__.startswith("_Drop")]) == 1


def test_uvicorn_still_logs_the_way_the_filter_reads():
    """The filter reads the path as the third argument. If an upgrade of
    uvicorn changes that, this fails rather than the filter going quiet."""
    from uvicorn.protocols.http import h11_impl, httptools_impl

    for module in (h11_impl, httptools_impl):
        source = inspect.getsource(module)
        assert "'%s - \"%s %s HTTP/%s\" %d'" in source, module.__name__
        assert re.search(
            r"get_client_addr\(self\.scope\),\s*self\.scope\[\"method\"\],\s*"
            r"get_path_with_query_string\(self\.scope\)",
            source,
        ), module.__name__


async def test_a_rate_limited_submission_is_not_logged_either(
    player_client: AsyncClient, campaign_with_player: Campaign, captured: _Capture
):
    """slowapi's warning names the client's address and the path. It is
    dropped for this path — and the control shows it would be written."""
    install_unlogged_filters()
    url = _submissions(campaign_with_player)
    body = {"kind": "unsure", "text": "Hm"}
    for _ in range(30):
        assert (await player_client.post(url, json=body)).status_code == 201
    assert (await player_client.post(url, json=body)).status_code == 429
    assert not [line for line in captured.lines if "ratelimit" in line]

    slowapi = logging.getLogger("slowapi")
    ours = [f for f in slowapi.filters if type(f).__name__ == "_DropUnloggedRateLimits"]
    for f in ours:
        slowapi.removeFilter(f)
    try:
        assert (await player_client.post(url, json=body)).status_code == 429
        assert [line for line in captured.lines if "ratelimit" in line]
    finally:
        for f in ours:
            slowapi.addFilter(f)


def _nginx_location() -> tuple[str, str]:
    conf = NGINX_CONF.read_text(encoding="utf-8")
    match = re.search(r"location ~ (\S+) \{(.*?)\n    \}", conf, re.DOTALL)
    assert match, "nginx.conf has no regex location for the submission path"
    return match.group(1), match.group(2)


def test_nginx_logs_nothing_for_the_submission_path():
    pattern, block = _nginx_location()
    assert "access_log off;" in block
    assert "error_log /dev/null;" in block
    assert "proxy_pass $backend;" in block
    # No add_header here: one would silently drop every security header the
    # server block sets, which nginx only inherits into a location with none.
    assert "add_header" not in block


def test_nginx_and_uvicorn_agree_on_the_path():
    pattern, _ = _nginx_location()
    nginx = re.compile(pattern)
    cid = uuid.uuid4()
    for path in (
        f"/api/campaigns/{cid}/safety/submissions",
        f"/api/campaigns/{cid}/safety/submissions/",
    ):
        assert nginx.match(path) and UNLOGGED_PATHS.match(path), path
    for path in (
        f"/api/campaigns/{cid}/safety/submissions/{uuid.uuid4()}/accept",
        f"/api/campaigns/{cid}/safety/entries",
    ):
        assert not nginx.match(path) and not UNLOGGED_PATHS.match(path), path
