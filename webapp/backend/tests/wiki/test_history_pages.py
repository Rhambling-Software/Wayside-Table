"""The History pages (#1825, D419): the list, one version, and a comparison.

Who may have which version is ``test_page_history.py``'s. These are the answers
the three pages draw, and that none of them tells a player what the page itself
would not.
"""

from __future__ import annotations

import uuid

import pytest

GM_BLOCK = "\n\n:::gm\nShe will not fight.\n:::"
OPEN = "Odile is a surveyor.\n\nShe works alone."


def _lore(world, path=""):
    return f"/api/campaigns/{world.campaign.id}/lore/{path}"


@pytest.fixture
async def page(api, world):
    """Odile's page: written by Dana, changed twice, then a GMs' block."""
    await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/wiki/settings",
        json={"edit_mode": "everyone"},
    )
    made = await api(
        "dana",
        "POST",
        _lore(world).rstrip("/"),
        json={
            "entry_type": "npc",
            "title": "Odile Marsh",
            "body": OPEN,
            "audience": {"kind": "table"},
        },
    )
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def _save(api, world, page, who="dana", **fields):
    saved = await api(who, "PATCH", _lore(world, page), json=fields)
    assert saved.status_code == 200, saved.text


async def _get(api, world, page, path, who="dana", expect=200):
    response = await api(who, "GET", _lore(world, f"{page}/{path}"))
    assert response.status_code == expect, response.text
    return response.json()


async def test_each_row_says_who_made_that_page_and_what_they_changed(api, world, page):
    await _save(api, world, page, who="priya", body=OPEN + "\n\nShe signs with a key.")
    await _save(
        api,
        world,
        page,
        who="marcus",
        body=OPEN + "\n\nShe signs with a wren.",
        sidebar_fields=[{"label": "Attitude", "value": "Wary"}],
    )
    history = await _get(api, world, page, "history")
    assert history["total"] == 3
    now, middle, first = history["versions"]
    assert [(v["id"] == "now", v["is_now"]) for v in (now, middle, first)] == [
        (True, True),
        (False, False),
        (False, False),
    ]
    assert [v["saved_by"] for v in (now, middle, first)] == ["Marcus", "Priya", "Dana"]
    assert now["saved_at"] > middle["saved_at"] > first["saved_at"]
    assert (now["changes"]["paragraphs_changed"], now["changes"]["facts"]) == (1, 1)
    assert middle["changes"]["paragraphs_added"] == 1
    assert first["is_first"] and first["changes"] is None
    assert [v["before_id"] for v in history["versions"]] == [
        middle["id"],
        first["id"],
        None,
    ]

    assert len((await _get(api, world, page, "history?limit=1"))["versions"]) == 1


async def test_a_page_nobody_changed_has_one_version(api, world, page):
    history = await _get(api, world, page, "history")
    [only] = history["versions"]
    assert (only["is_now"], only["is_first"], only["saved_by"]) == (True, True, "Dana")


async def test_a_gms_only_change_is_marked_for_gms_and_absent_for_players(
    api, world, page
):
    await _save(api, world, page, who="priya", body=OPEN + "\n\nMore.")
    await _save(api, world, page, body=OPEN + "\n\nMore." + GM_BLOCK)
    dana = await _get(api, world, page, "history")
    assert [v["gm_only"] for v in dana["versions"]] == [True, False, False]

    priya = await _get(api, world, page, "history", who="priya")
    assert [v["saved_by"] for v in priya["versions"]] == ["Priya", "Dana"]
    assert not any(v["gm_only"] for v in priya["versions"])
    assert priya["can_restore"] is False

    # The version Dana's save kept is still found by its id, as the same page.
    before = dana["versions"][1]["id"]
    compared = await _get(
        api, world, page, f"history/compare?before={before}", who="priya"
    )
    assert compared["same"] is True
    assert "fight" not in str(compared)


async def test_a_page_only_gms_can_open_marks_no_row(api, world, page):
    await _save(api, world, page, audience={"kind": "gm"})
    await _save(api, world, page, body="Changed.")
    rows = (await _get(api, world, page, "history"))["versions"]
    assert not any(v["gm_only"] for v in rows)


async def test_an_old_version_reads_as_the_page_it_was(api, world, page):
    await _save(
        api,
        world,
        page,
        title="Odile of Lowmoor",
        body="Rewritten.",
        sidebar_fields=[{"label": "Attitude", "value": "Wary"}],
        timeline_events=[{"title": "Takes a statement"}],
    )
    await _save(api, world, page, body="Again.", timeline_events=[])
    rows = (await _get(api, world, page, "history"))["versions"]
    old = await _get(api, world, page, f"history/{rows[1]['id']}")
    assert (old["title"], old["text"]) == ("Odile of Lowmoor", "Rewritten.")
    assert old["sidebar_fields"][0]["value"] == "Wary"
    assert old["timeline_events"][0]["title"] == "Takes a statement"
    assert (old["newer_id"], old["older_id"]) == ("now", rows[2]["id"])
    first = await _get(api, world, page, f"history/{rows[2]['id']}")
    assert (first["title"], first["older_id"]) == ("Odile Marsh", None)

    renamed = rows[1]["changes"]["renamed_from"]
    assert renamed == "Odile Marsh"


async def test_a_comparison_can_run_either_way(api, world, page):
    await _save(api, world, page, body="Odile is a surveyor.\n\nShe works with Bram.")
    old = (await _get(api, world, page, "history"))["versions"][1]["id"]
    forward = await _get(api, world, page, f"history/compare?before={old}")
    back = await _get(api, world, page, f"history/compare?before=now&after={old}")
    assert [v["id"] for v in forward["versions"]] == ["now", old]
    assert forward["before"]["id"] == back["after"]["id"] == old
    words = forward["text"][1]["words"]
    assert {"op": "removed", "text": "alone."} in words
    assert {"op": "added", "text": "alone."} in back["text"][1]["words"]
    assert forward["text"][0]["paragraphs"][0]["text"] == "Odile is a surveyor."


async def test_a_players_comparison_holds_nothing_they_are_outside(api, world, page):
    secret = [{"label": "Loyalty", "value": "The Crown", "audience": {"kind": "gm"}}]
    await _save(
        api,
        world,
        page,
        title="The Spy",
        body="New." + GM_BLOCK,
        sidebar_fields=secret,
        pronouns="they/them",
    )
    await _save(api, world, page, title="Odile Marsh", body="Newer.", sidebar_fields=[])
    for row in (await _get(api, world, page, "history", who="priya"))["versions"]:
        for path in (
            "history",
            f"history/{row['id']}",
            f"history/compare?before={row['id']}",
        ):
            said = str(await _get(api, world, page, path, who="priya"))
            for hidden in ("fight", "Crown", "Loyalty", "audience"):
                assert hidden not in said


async def test_restoring_is_said_in_the_list_and_can_be_undone(api, world, page):
    await _save(api, world, page, who="priya", body="Spoiled.")
    history = await _get(api, world, page, "history")
    first = history["versions"][1]
    restored = await api(
        "dana",
        "POST",
        _lore(
            world,
            f"{page}/versions/{first['id']}/restore?if_version_id={history['version_id']}",
        ),
    )
    assert restored.status_code == 200, restored.text
    done = restored.json()
    rows = (await _get(api, world, page, "history"))["versions"]
    assert rows[0]["same_as"]["id"] == first["id"]
    assert rows[1]["same_as"] is None

    undone = await api(
        "dana",
        "POST",
        _lore(
            world,
            f"{page}/versions/{done['undo_version_id']}/restore?if_version_id={done['version_id']}",
        ),
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["text"] == "Spoiled."


async def test_the_page_a_player_was_first_shared_starts_their_list(api, world, page):
    await _save(api, world, page, audience={"kind": "gm"})
    await _save(api, world, page, body="Written.")
    await _save(api, world, page, audience={"kind": "table"})
    await _save(api, world, page, who="ade", body="Written more.")
    rows = (await _get(api, world, page, "history", who="ade"))["versions"]
    assert [(v["saved_by"], v["is_shared"], v["is_first"]) for v in rows] == [
        ("Ade", False, False),
        ("Dana", True, False),
    ]
    dana = await _get(api, world, page, "history")
    await _get(
        api,
        world,
        page,
        f"history/{dana['versions'][-1]['id']}",
        who="ade",
        expect=404,
    )


async def test_the_history_is_for_who_may_edit_the_page(api, world, page):
    await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/wiki/settings",
        json={"edit_mode": "own_pages"},
    )
    for path in ("history", "history/now", "history/compare?before=now"):
        await _get(api, world, page, path, who="priya", expect=403)
        await _get(api, world, page, path, who="kit", expect=403)
    for path in (f"history/{uuid.uuid4()}", "history/compare?before=nothing"):
        await _get(api, world, page, path, expect=404)


@pytest.mark.parametrize(
    "body",
    [
        "Odile is a surveyor.\n\n:::gm\nShe lies.\n:::\n\nShe works alone.",
        ":::gm\nShe lies.\n:::\n\n" + OPEN,
        OPEN + "\n\n:::gm\nShe lies.\n:::\n",
        "Odile is a surveyor.\n\n\n:::gm\nShe lies.\n:::\n\n\nShe works alone.",
    ],
)
async def test_a_gms_block_put_anywhere_leaves_a_player_no_row(api, world, page, body):
    await _save(api, world, page, body=body)
    rows = (await _get(api, world, page, "history", who="priya"))["versions"]
    assert [v["id"] for v in rows] == ["now"]
    assert await _get(api, world, page, "versions", who="priya") == []
    recent = await api(
        "priya", "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent"
    )
    assert "updated" not in [i["kind"] for i in recent.json()["items"]]
