"""The RSVP nudge's lead time travels with a campaign (#1158 follow-up, D303).

``campaigns.rsvp_nudge_minutes`` is in the file's ``campaign`` object. ``null``
is "turned off" and round-trips as off; a file from before the key existed has
no key and imports with the default. Export schema version is unchanged: like
the campaign's other settings it is an optional scalar an older Wayside Table
ignores.
"""

from __future__ import annotations

import copy

from app.models.campaign import Campaign
from app.services.import_service import _nudge_setting
from tests.export.test_export_bin import _export, _import, _zip


async def _imported(db, new_id) -> Campaign:
    campaign = await db.get(Campaign, new_id)
    await db.refresh(campaign)
    return campaign


async def test_the_export_carries_the_lead_time(api, world, db):
    world.campaign.rsvp_nudge_minutes = 720
    await db.flush()
    _content, _archive, data = await _export(api, world)
    assert data["campaign"]["rsvp_nudge_minutes"] == 720


async def test_a_lead_time_comes_back_as_it_went(api, world, db):
    world.campaign.rsvp_nudge_minutes = 720
    await db.flush()
    content, _archive, _data = await _export(api, world)
    campaign = await _imported(db, await _import(api, content))
    assert campaign.rsvp_nudge_minutes == 720


async def test_a_nudge_turned_off_comes_back_off_not_as_the_default(api, world, db):
    world.campaign.rsvp_nudge_minutes = None
    await db.flush()
    content, _archive, data = await _export(api, world)
    assert "rsvp_nudge_minutes" in data["campaign"]
    assert data["campaign"]["rsvp_nudge_minutes"] is None
    campaign = await _imported(db, await _import(api, content))
    assert campaign.rsvp_nudge_minutes is None


async def test_an_older_file_without_the_key_imports_with_the_default(api, world, db):
    _content, _archive, data = await _export(api, world)
    older = copy.deepcopy(data)
    del older["campaign"]["rsvp_nudge_minutes"]
    campaign = await _imported(db, await _import(api, _zip(older)))
    assert campaign.rsvp_nudge_minutes == 2880


def test_a_value_that_is_not_a_lead_time_leaves_the_default():
    # (One import per minute is all the route allows, so this is the reader.)
    for bad in (0, -5, 99999, "soon", True, False, 1.5, [30], {"m": 30}):
        assert _nudge_setting({"rsvp_nudge_minutes": bad}) == {}, repr(bad)
    assert _nudge_setting({}) == {}
    assert _nudge_setting({"rsvp_nudge_minutes": 1}) == {"rsvp_nudge_minutes": 1}
    assert _nudge_setting({"rsvp_nudge_minutes": 43200}) == {
        "rsvp_nudge_minutes": 43200
    }
