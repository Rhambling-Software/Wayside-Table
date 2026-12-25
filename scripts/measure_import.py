"""Measure one campaign import at given row counts (#1105).

How the figures in ``docs/design/import-and-picture-limits.md``,
"How much one import takes", were taken: peak growth of the reading process, and wall time, for a file with so
many rows of each kind. One case per process, in the backend image against a
throwaway PostgreSQL (never a database with anything in it: the campaigns and
import jobs tables are emptied first):

    docker run --rm -m 1g --network <net> -v <repo>:/repo \
      -w /repo/webapp/backend -e PYTHONPATH=/repo/webapp/backend \
      -e DATABASE_URL=postgresql+asyncpg://questboard:questboard@<pg>:5432/<db> \
      qb-backend-test:local python /repo/scripts/measure_import.py \
      sessions=5000 pages=50000 members=500 lines=500000 linewidth=40

It runs the worker's own task body (``_read_import_async``) with the real
``task_session``, so the stop on the process's growth (SIGUSR2) is armed
exactly as it is in a worker. "Growth" is counted from where that stop
counts from. Prints one JSON line.

The counts it takes, each a number: ``sessions``, ``pages``, ``members``,
``lines`` (transcript lines, of ``linewidth`` characters), ``summaries`` and
``notes`` (1 for one on every session), ``links``, ``appearances``,
``aliases``, ``owners``, ``relationships``, ``quests`` with ``objectives``,
``sheets``, ``attachments``, ``nametargets``, ``templates``, ``arcs``,
``milestones``, ``npcs`` with ``npcappearances``, ``loot``, ``xp``, ``gold``,
``rules``, ``threads`` with ``posts``, ``cards``, ``pins``, ``reveals``,
``scenes``, ``prepsheets``, ``prepitems``, ``attendance``, ``sessionnotes``,
``parties`` with ``partymembers``, ``atlases``, ``maps``, ``markers``,
``maplinks``, ``trail``; and, for what a parse costs beside the rows,
``junk`` (objects nothing reads) and ``emoji`` (characters of one string).
"""

import asyncio
import io
import json
import os
import sys
import threading
import time
import uuid
import zipfile

# It empties the campaigns table. Only ever in a database made for it.
_database = os.environ.get("DATABASE_URL", "").rsplit("/", 1)[-1].split("?")[0]
if not _database.endswith("_measure"):
    sys.exit(
        "Refusing to run: this empties the campaigns table, so DATABASE_URL "
        "must name a throwaway database whose name ends with '_measure'."
    )

os.environ.setdefault("SECRET_KEY", "measure-secret-key-0000000000000000000000")
os.environ.setdefault("DATABASE_MIGRATE_URL", os.environ["DATABASE_URL"])
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("OIDC_DISCOVERY_URL", "http://localhost/x")
os.environ.setdefault("OIDC_CLIENT_ID", "x")
os.environ.setdefault("OIDC_CLIENT_SECRET", "x")
os.environ.setdefault("OIDC_REDIRECT_URI", "http://localhost:8000/auth/callback")
os.environ.setdefault("MEDIA_ROOT", "/tmp/qb-measure-media")
os.environ.setdefault("AUDIO_TEMP_DIR", "/tmp/qb-measure-audio")
os.environ.setdefault("BACKUP_ROOT", "/tmp/qb-measure-backups")
if not os.environ.get("QB_REAL_BROKER"):
    os.environ["CELERY_BROKER_URL"] = "memory://"
    os.environ["CELERY_RESULT_BACKEND"] = "cache+memory://"

import app.models  # noqa: E402,F401
import app.main  # noqa: E402,F401  (a warm process, as a worker is)
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app import database  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.models.import_job import ImportJob  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import archive_zip, import_jobs  # noqa: E402
from app.tasks import import_jobs as tasks  # noqa: E402


def build(n: dict) -> dict:
    sessions = n.get("sessions", 0)
    lines = n.get("lines", 0)
    per = lines // sessions if sessions else 0
    extra = lines - per * sessions if sessions else 0
    width = n.get("linewidth", 0)
    line = "x" * width

    def transcript(i):
        k = per + (extra if i == 0 else 0)
        return "\n".join([line] * k) if k else None

    data = {
        "schema_version": "20",
        "campaign": {"name": "At the bounds"},
        "members": [
            {"key": f"m{i}", "display_name": f"Member {i}"}
            for i in range(n.get("members", 0))
        ],
        "sessions": [],
        "lore_entries": [
            {"key": f"p{i}", "title": f"Page {i}", "entry_type": "npc"}
            for i in range(n.get("pages", 0))
        ],
    }
    for i in range(sessions):
        s = {"key": f"s{i}"}
        t = transcript(i)
        if t is not None:
            s["transcript"] = t
        if n.get("summaries"):
            s["summary"] = "A summary."
        if n.get("notes"):
            s["notes"] = [{"visibility": "table", "content": "n"}]
        data["sessions"].append(s)
    if n.get("links"):
        # wiki links spread over the pages
        per_page = n["links"] // max(1, n.get("pages", 1))
        for p in data["lore_entries"]:
            p["body"] = " ".join(["[[Page 1]]"] * per_page)
    for kind, key in (
        ("milestones", "milestones"),
        ("npcs", "npcs"),
        ("loot", "loot_entries"),
        ("xp", "xp_awards"),
        ("gold", "gold_entries"),
        ("rules", "table_rules"),
        ("relationships", "lore_relationships"),
    ):
        c = n.get(kind, 0)
        if not c:
            continue
        if kind == "milestones":
            data[key] = [{"key": f"ms{i}", "title": "M"} for i in range(c)]
        elif kind == "npcs":
            data[key] = [{"key": f"n{i}", "name": "N"} for i in range(c)]
        elif kind == "loot":
            data[key] = [{"name": "L"} for i in range(c)]
        elif kind == "xp":
            data[key] = [{"amount": 1} for i in range(c)]
        elif kind == "gold":
            data[key] = [{"amount": "1"} for i in range(c)]
        elif kind == "rules":
            data[key] = [{"kind": "line", "text": f"t{i}"} for i in range(c)]
        elif kind == "relationships":
            pages = max(1, n.get("pages", 1))
            data[key] = [
                {
                    "from_key": f"p{i % pages}",
                    "to_key": f"p{(i + 1) % pages}",
                    "relation_label": "knows",
                }
                for i in range(c)
            ]
    if n.get("appearances"):
        # each page appears in sessions
        c = n["appearances"] // max(1, n.get("pages", 1))
        for p in data["lore_entries"]:
            p["session_appearances"] = [f"s{j}" for j in range(c)]
    if n.get("aliases"):
        c = n["aliases"] // max(1, n.get("pages", 1))
        for p in data["lore_entries"]:
            p["aliases"] = [{"alias": f"a{j}"} for j in range(c)]
    if n.get("posts") or n.get("threads"):
        t = n.get("threads", 1)
        per_t = max(1, n.get("posts", t) // t)
        data["discussions"] = [
            {
                "kind": "question",
                "title": f"T{i}",
                "posts": [{"body": "b"} for _ in range(per_t)],
            }
            for i in range(t)
        ]
    if n.get("markers"):
        data["atlas"] = {
            "atlases": [{"key": "a", "name": "A"}],
            "maps": [{"key": "m", "atlas_key": "a", "name": "M"}],
            "markers": [
                {
                    "key": f"k{i}",
                    "map_key": "m",
                    "x": 0.5,
                    "y": 0.5,
                    "kind": "place",
                    "label": "L",
                }
                for i in range(n["markers"])
            ],
        }
    if n.get("cards"):
        data["shelf"] = {
            "cards": [
                {
                    "key": f"c{i}",
                    "session_key": f"s{i % max(1, sessions)}",
                    "card_kind": "note",
                    "snapshot": {"text": "t"},
                }
                for i in range(n["cards"])
            ]
        }
    more(data, n)
    if n.get("junk"):
        # Values the import reads nothing from: what the parse costs, alone.
        data["nothing_reads_this"] = [
            {f"k{i}": {f"j{i}": "x" * 40}} for i in range(n["junk"])
        ]
    if n.get("emoji"):
        data["nor_this"] = "\U0001f600" * n["emoji"]
    return data


SHEET = {
    "definition": {
        "system": "generic",
        "entity_kind": "creature",
        "version": 1,
        "key": "generic-creature",
        "source": "builtin",
        "digest": None,
    },
    "data": {"name": "A creature", "concept": "Measured."},
}


def more(data: dict, n: dict) -> None:
    """The kinds added for the full series: each row one its builder keeps."""
    sessions = max(1, n.get("sessions", 0))
    pages = data["lore_entries"]
    if n.get("sheets"):
        data["campaign"]["game_system_key"] = "generic"
        for p in pages[: n["sheets"]]:
            p["sheet"] = SHEET
    if n.get("quests"):
        per = n.get("objectives", 0) // n["quests"]
        for p in pages[: n["quests"]]:
            p["entry_type"] = "quest"
            p["quest"] = {
                "status": "active",
                "objectives": [{"text": "Do it"} for _ in range(per)],
            }
    if n.get("owners"):
        per = n["owners"] // max(1, len(pages))
        for p in pages:
            p["owners"] = [
                {"member_key": f"m{j}", "owner_role": "primary"} for j in range(per)
            ]
    if n.get("attendance"):
        per = n["attendance"] // sessions
        for s_ in data["sessions"]:
            s_["attendance"] = [{"attended": True} for _ in range(per)]
    if n.get("sessionnotes"):
        per = n["sessionnotes"] // sessions
        for s_ in data["sessions"]:
            s_["notes"] = [
                {"visibility": "public", "content": "A note."} for _ in range(per)
            ]
    if n.get("npcappearances"):
        per = n["npcappearances"] // max(1, n.get("npcs", 1))
        for npc in data.get("npcs", []):
            npc["session_appearances"] = [f"s{j}" for j in range(per)]
    if n.get("nametargets"):
        data.setdefault("wiki", {})["name_targets"] = [
            {"entry_key": f"p{i % max(1, len(pages))}", "name": f"Name {i}"}
            for i in range(n["nametargets"])
        ]
    if n.get("templates"):
        data.setdefault("wiki", {})["templates"] = [
            {"entry_type": "npc", "text": f"## T{i}"} for i in range(n["templates"])
        ]
    if n.get("arcs"):
        data["story_arcs"] = {
            "arcs": [{"key": f"arc{i}", "title": f"Arc {i}"} for i in range(n["arcs"])]
        }
    shelf = data.setdefault("shelf", {})
    if n.get("scenes"):
        shelf["scenes"] = [
            {"key": f"sc{i}", "name": f"Scene {i}"} for i in range(n["scenes"])
        ]
    if n.get("pins"):
        shelf["pins"] = [
            {
                "key": f"pin{i}",
                "start_session_key": f"s{i % sessions}",
                "card_kind": "note",
                "snapshot": {"text": "t"},
            }
            for i in range(n["pins"])
        ]
    if n.get("reveals"):
        shelf["reveals"] = [
            {
                "session_key": f"s{i % sessions}",
                "audience": {"kind": "table"},
                "title": "A handout",
                "player_text": "Read this.",
            }
            for i in range(n["reveals"])
        ]
    prep = data.setdefault("prep", {})
    if n.get("prepsheets"):
        prep["sheets"] = [
            {"session_key": f"s{i}", "want": "A good night"}
            for i in range(n["prepsheets"])
        ]
    if n.get("prepitems"):
        prep["items"] = [
            {"kind": "note", "section": "generated", "snapshot": {"text": "t"}}
            for i in range(n["prepitems"])
        ]
    if n.get("parties") or n.get("partymembers"):
        count = max(1, n.get("parties", 1))
        per = n.get("partymembers", 0) // count
        data["parties"] = [
            {
                "key": f"y{i}",
                "name": f"Party {i}",
                "is_main": i == 0,
                "members": [
                    {"lore_key": f"p{j % max(1, len(pages))}", "left_at": "2020-01-01"}
                    for j in range(per)
                ],
            }
            for i in range(count)
        ]
    if n.get("maps") or n.get("atlases") or n.get("maplinks") or n.get("trail"):
        atlas = data.setdefault("atlas", {})
        atlases = max(1, n.get("atlases", 1))
        maps = max(1, n.get("maps", 1))
        atlas["atlases"] = [
            {"key": f"a{i}", "name": f"Atlas {i}"} for i in range(atlases)
        ]
        atlas["maps"] = [
            {
                "key": f"m{i}" if i else "m",
                "atlas_key": f"a{i % atlases}",
                "name": f"Map {i}",
            }
            for i in range(maps)
        ]
        atlas["atlases"][0]["key"] = "a"
        for m in atlas["maps"]:
            if m["atlas_key"] == "a0":
                m["atlas_key"] = "a"
        if n.get("maplinks"):
            atlas.setdefault(
                "markers",
                [
                    {
                        "key": f"k{i}",
                        "map_key": "m",
                        "x": 0.5,
                        "y": 0.5,
                        "kind": "place",
                        "label": "L",
                    }
                    for i in range(2)
                ],
            )
            atlas["links"] = [
                {"from_marker_key": "k0", "to_marker_key": "k1"}
                for _ in range(n["maplinks"])
            ]
        if n.get("trail"):
            data.setdefault(
                "parties", [{"key": "y0", "name": "The party", "is_main": True}]
            )
            atlas["trail"] = [
                {"party_key": "y0", "map_key": "m", "x": 0.1, "y": 0.1}
                for _ in range(n["trail"])
            ]
    if n.get("attachments"):
        per = n["attachments"] // max(1, len(pages))
        for p in pages:
            p["attachments"] = [{"left_out": True} for _ in range(per)]


async def prepare(raw: bytes) -> str:
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE campaigns, import_jobs CASCADE"))
    user_id = uuid.uuid4()
    job_id = uuid.uuid4()
    async with database.task_session() as db:
        db.add(
            User(
                id=user_id,
                oidc_sub=str(user_id),
                oidc_issuer="measure",
                email=f"{user_id}@example.invalid",
                display_name="Measure",
            )
        )
        await db.flush()
        db.add(
            ImportJob(
                id=job_id,
                user_id=user_id,
                status="waiting",
                limit_bytes=1024 * 1024 * 1024,
            )
        )
        await db.commit()
    await engine.dispose()
    import_jobs.pending_dir().mkdir(parents=True, exist_ok=True)
    with open(import_jobs.pending_path(job_id), "wb") as out:
        out.write(raw)
    return str(job_id)


async def after(job_id: str) -> dict:
    async with database.task_session() as db:
        job = await import_jobs.get_job(db, uuid.UUID(job_id))
        out = {"status": job.status, "detail": job.detail}
        if job.campaign_id:
            for table in (
                "sessions",
                "lore_entries",
                "unlinked_members",
                "lore_links",
            ):
                out[table] = await db.scalar(
                    text(f"SELECT count(*) FROM {table} WHERE campaign_id = :c"),
                    {"c": job.campaign_id},
                )
            # Everything else the series builds, so a row that was skipped
            # shows: the count of each table that has any rows at all.
            names = (
                (
                    await db.execute(
                        text(
                            "SELECT relname FROM pg_class WHERE relkind = 'r' AND "
                            "relnamespace = 'public'::regnamespace"
                        )
                    )
                )
                .scalars()
                .all()
            )
            rows = {}
            for name in names:
                if name in out or name in ("users", "campaigns", "import_jobs"):
                    continue
                count = await db.scalar(text(f'SELECT count(*) FROM "{name}"'))
                if count and count > 30:
                    rows[name] = count
            out["rows"] = rows
        return out


def main() -> None:
    n = {}
    for arg in sys.argv[1:]:
        k, _, v = arg.partition("=")
        n[k] = int(v)
    data = build(n)
    text_ = json.dumps(data, ensure_ascii=False)
    values = archive_zip.count_json_values(text_.encode())
    spool = io.BytesIO()
    with zipfile.ZipFile(spool, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data.json", text_)
    size = len(text_.encode())
    del data, text_
    raw = spool.getvalue()
    del spool
    job_id = asyncio.run(prepare(raw))
    del raw
    import gc

    gc.collect()

    base = tasks._resident_bytes()
    peak = [base]
    armed = []
    real_enter = tasks._MemoryBound.__enter__

    def enter(self):
        armed.append(tasks._resident_bytes())
        return real_enter(self)

    tasks._MemoryBound.__enter__ = enter
    done = threading.Event()

    def watch():
        while not done.wait(0.02):
            peak[0] = max(peak[0], tasks._resident_bytes())

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    began = time.monotonic()
    answer = asyncio.run(tasks._read_import_async(job_id))
    archive_zip.wait_for_reads()
    took = time.monotonic() - began
    done.set()
    t.join()
    end = tasks._resident_bytes()
    result = asyncio.run(after(job_id))
    mb = 1024 * 1024
    start = armed[0] if armed else base
    print(
        json.dumps(
            {
                "case": n,
                "data_json_mb": round(size / mb, 2),
                "values": values,
                "start_mb": round(start / mb),
                "peak_growth_mb": round((peak[0] - start) / mb),
                "end_mb": round(end / mb),
                "seconds": round(took, 1),
                "answer": answer.get("status"),
                **result,
            }
        )
    )


if __name__ == "__main__":
    main()
