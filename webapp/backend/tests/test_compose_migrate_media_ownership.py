"""`migrate` repairs a root-owned `media` volume before the app starts (#1064).

The image creates /app/media owned by appuser (#914), but Docker copies that
ownership into a named volume only when the volume is first created, so an
older install keeps it 0:0 and the backend cannot write uploads. `migrate`
already runs as root before the app, so it mounts the volume and fixes the
owner -- with a cheap check first, so a tree of map tiles is not walked on
every start.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _migrate_block(path: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    m = re.search(r"^  migrate:\n(.*?)(?=^  \S)", text, re.S | re.M)
    assert m, f"no migrate service in {path}"
    return m.group(1)


def test_migrate_mounts_media_and_checks_owner_before_chown():
    block = _migrate_block("docker-compose.yml")
    assert "- media:/app/media\n" in block
    assert "user: root" in block
    stat = block.index("stat -c %u /app/media")
    chown = block.index("chown -R appuser:appuser /app/media")
    upgrade = block.index("alembic upgrade head")
    assert stat < chown < upgrade
    # The existing backup preparation is kept.
    assert "chown -R appuser:appuser /app/backups" in block


def test_e2e_overlay_keeps_media_on_migrate():
    # The overlay replaces migrate's volumes wholesale (`!override`), which
    # would otherwise drop the media mount and leave the repair a no-op.
    assert "- media:/app/media" in _migrate_block("docker-compose.e2e.yml")
