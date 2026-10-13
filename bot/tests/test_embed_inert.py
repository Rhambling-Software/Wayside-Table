"""No face lets a person's text become a link in an embed (#1158 security review).

An embed's description and field values render markdown, masked links
included, so ``face()`` runs everything a builder gives it through ``inert``.
These tests feed every embed-building face a hostile value in every key a
person can type into, and read back what the embed would show.
"""

import inspect

import pytest

from questboard_bot import faces

HOSTILE = (
    "[click](http://evil.example.org) https://evil.example.org/x www.evil.example.org "
    "discord.gg/abc [a]  (http://evil2.example.org)"
)
GOOD_URL = "https://questboard.example.com/sessions/aaaa"

TYPED_KEYS = (
    "title",
    "campaign_name",
    "reason",
    "cancelled_by",
    "added_by",
    "summary",
    "player_text",
    "recap_excerpt",
    "quote",
    "note",
    "created_by",
    "started_by",
    "gm_name",
    "guild_name",
    "message",
)


def _extra() -> dict:
    extra = {k: HOSTILE for k in TYPED_KEYS}
    extra.update(
        {
            "number": 14,
            "session_url": GOOD_URL,
            "confirmed_time": "2026-09-22T19:00:00+00:00",
            "open_threads": [HOSTILE, HOSTILE],
            "unlinked_names": [HOSTILE],
            "discord_user_ids": ["101"],
            "attended": [HOSTILE],
            "absent": [HOSTILE],
            "rsvp": {"yes": [HOSTILE], "maybe": [HOSTILE], "no": [HOSTILE]},
            "voice_channel_id": "123456789012345678",
            "hours_until": 24,
            "likely_attendance": 2,
            "quorum": 3,
        }
    )
    return extra


def _faces_that_build_embeds():
    for name, fn in inspect.getmembers(faces, inspect.isfunction):
        if name.startswith("_") or fn.__module__ != faces.__name__:
            continue
        returns = str(inspect.signature(fn).return_annotation)
        if "Embed" in returns:
            yield name, fn


SPECIAL = {
    "time_added": lambda fn: fn(_extra(), "🇨", "2026-09-22T19:00:00+00:00"),
    "vote_counts": lambda fn: fn(_extra(), []),
    "not_sent_again": lambda fn: fn(HOSTILE, GOOD_URL),
    "nudge_card": lambda fn: fn(_extra(), what="answered"),
}


def _build(name, fn):
    if name in SPECIAL:
        return SPECIAL[name](fn)
    params = [
        p
        for p in inspect.signature(fn).parameters.values()
        if p.default is inspect.Parameter.empty
    ]
    if len(params) != 1:
        pytest.skip(f"{name} takes more than the event")
    try:
        return fn(_extra())
    except (KeyError, TypeError, AttributeError):
        pytest.skip(f"{name} takes something other than the event")


def test_every_embed_face_was_found():
    names = {n for n, _ in _faces_that_build_embeds()}
    assert {"confirmed", "reminder", "cancelled", "approved", "handout", "nudge_card"} <= names


@pytest.mark.parametrize("name, fn", list(_faces_that_build_embeds()))
def test_text_a_person_typed_is_never_a_live_link_in_an_embed(name, fn):
    embed = _build(name, fn)
    shown = [embed.description or ""]
    for field in embed.fields:
        if field.name == faces.LINK_FIELD_NAME:
            # The one link a face makes itself, to the backend's own address.
            assert field.value == f"[{faces.LINK_TEXT}]({GOOD_URL})"
            continue
        shown.append(field.value)
    for text in shown:
        assert "](" not in text.replace("]​(", ""), (name, text)
        assert "://" not in text, (name, text)
        assert "www." not in text and "discord.gg/" not in text, (name, text)


def test_a_link_address_cannot_close_its_own_markup():
    embed = faces.face("accent", "T", url="https://questboard.example.com/a b)c(d>e")
    value = next(f.value for f in embed.fields if f.name == faces.LINK_FIELD_NAME)
    address = value.split("](", 1)[1]
    assert address.count(")") == 1 and " " not in address and ">" not in address


def test_a_caller_written_link_field_keeps_working_without_the_helper_touching_it():
    embed = faces.face("accent", "T", url=GOOD_URL)
    assert GOOD_URL in faces.link_in(embed)


def test_the_card_holds_a_title_and_names_as_one_capped_line_of_plain_text():
    extra = _extra()
    extra["title"] = "first\n# second " + "x" * 500
    extra["unlinked_names"] = ["a\nb" + "n" * 200]
    card = faces.nudge_card(extra, what="answered")
    assert "\n" not in card.description and len(card.description) <= 140
    assert "\n" not in card.fields[0].value.split(". `/link`")[0]
    assert len(card.fields[0].value) <= 200
    assert card.description.startswith("first # second")
    assert card.footer.text == HOSTILE  # plain text: not rendered as markdown


def test_inert_leaves_what_a_builder_wrote_alone():
    text = "**bold** <t:123:F> <#456> `code` line one\n\nline two"
    assert faces.inert(text) == text


def test_the_one_shape_itself_defuses_whatever_it_is_handed():
    embed = faces.face(
        "accent",
        "T",
        description=HOSTILE,
        fields=[("Name", HOSTILE), ("Wide", HOSTILE, True)],
    )
    for text in [embed.description] + [f.value for f in embed.fields]:
        assert "](" not in text.replace("]\u200b(", "") and "://" not in text
