# ruff: noqa: F811
"""Time zone names are checked where they arrive (#1637)."""

import io
import json
import uuid
import zipfile
import zoneinfo

import pytest
from httpx import AsyncClient

from app.models.campaign import Campaign
from app.time_zones import UNKNOWN_ZONE, known_zone_or_none, zone_named
from tests.discussions.world import api, world  # noqa: F401
from tests.import_answer import import_answer

#: Older names browsers still report, which the base image's own zone files
#: leave out.
OLDER_NAMES = [
    "Asia/Calcutta",
    "Asia/Saigon",
    "Europe/Kiev",
    "America/Buenos_Aires",
    "US/Eastern",
]


@pytest.fixture
def only_the_package():
    """No operating system zone files, as in the slim base image."""
    before = zoneinfo.TZPATH
    zoneinfo.reset_tzpath(to=[])
    zoneinfo.ZoneInfo.clear_cache()
    yield
    zoneinfo.reset_tzpath(to=before)
    zoneinfo.ZoneInfo.clear_cache()


@pytest.mark.parametrize("name", OLDER_NAMES)
def test_an_older_name_is_known_from_the_package_alone(only_the_package, name):
    assert zone_named(name) is not None


@pytest.mark.parametrize("name", [None, "", "Not/AZone", "../x", "/etc/passwd", 5])
def test_a_name_that_is_no_zone_is_none(name):
    assert zone_named(name) is None


def test_a_region_on_its_own_is_no_zone():
    # A directory of zone files, not a zone.
    assert zone_named("America") is None


def test_no_zone_is_allowed_and_an_unknown_one_is_not():
    assert known_zone_or_none(None) is None
    assert known_zone_or_none("  ") is None
    assert known_zone_or_none("Europe/Kiev") == "Europe/Kiev"
    with pytest.raises(ValueError, match="doesn't know that time zone"):
        known_zone_or_none("Not/AZone")


async def test_a_campaign_refuses_a_zone_nobody_can_look_up(
    gm_client: AsyncClient, campaign: Campaign
):
    before = campaign.timezone
    made = await gm_client.post(
        "/api/campaigns", json={"name": "Saltmarsh", "timezone": "Not/AZone"}
    )
    assert made.status_code == 422
    assert UNKNOWN_ZONE in made.text

    saved = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"timezone": "Not/AZone"}
    )
    assert saved.status_code == 422
    assert campaign.timezone == before

    saved = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"timezone": "Asia/Calcutta"}
    )
    assert saved.status_code == 200
    assert saved.json()["timezone"] == "Asia/Calcutta"


async def test_a_person_refuses_a_zone_nobody_can_look_up(gm_client: AsyncClient):
    saved = await gm_client.patch("/api/me", json={"timezone": "Not/AZone"})
    assert saved.status_code == 422
    assert UNKNOWN_ZONE in saved.text


@pytest.mark.parametrize(
    ("name", "kept"), [("Not/AZone", None), ("Europe/Kiev", "Europe/Kiev")]
)
async def test_an_import_leaves_out_a_zone_nobody_can_look_up(
    api, world, db, name, kept
):
    res = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        data = json.loads(zf.read("data.json"))
    data["campaign"]["timezone"] = name
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    done = import_answer(
        await api(
            "kit",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", buf.getvalue(), "application/zip")},
        )
    )
    assert done.status_code == 201, done.text
    campaign = await db.get(Campaign, uuid.UUID(done.json()["id"]))
    assert campaign.timezone == kept
