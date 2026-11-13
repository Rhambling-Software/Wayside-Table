"""The generic fallback adapter (#10, D357)."""

from app.foundry.adapters import NpcSource
from app.foundry.adapters.generic import GenericAdapter

adapter = GenericAdapter()


def actor(**kw):
    doc = adapter.npc_actor(NpcSource(name="Aldous Pellow", **kw))
    assert doc is not None
    return doc


def test_shape_has_no_system():
    doc = actor(summary_md="A ferryman.", img="https://example.com/a.png")
    assert doc["type"] == "@npc"
    assert "system" not in doc
    assert doc["name"] == "Aldous Pellow"
    assert doc["img"] == "https://example.com/a.png"
    assert doc["journal"]["title"] == "Aldous Pellow"
    assert "A ferryman." in doc["journal"]["html"]
    assert set(doc) == {"name", "type", "img", "journal", "prototypeToken"}
    assert doc["prototypeToken"] == {"texture": {"src": "https://example.com/a.png"}}


def test_unsafe_image_is_left_out_and_name_capped():
    doc = adapter.npc_actor(NpcSource(name="x" * 300, img="javascript:alert(1)"))
    assert "img" not in doc and len(doc["name"]) == 200
    assert len(doc["journal"]["title"]) == 200
    assert adapter.npc_actor(NpcSource(name=""))["name"] == "Unnamed"


def test_everything_is_escaped():
    doc = actor(
        occupation="<script>alert(1)</script>",
        body_md="<img src=x onerror=alert(1)> & more",
        sidebar=[{"label": "<b>L</b>", "value": "<i>v</i>", "visibility": "public"}],
    )
    html = doc["journal"]["html"]
    assert "<script" not in html and "onerror" not in html
    assert "<img" not in html and "<i>v" not in html


def test_gm_text_is_under_gm_notes_and_never_in_the_description():
    doc = actor(
        summary_md="Public summary.",
        secret="Sells maps",
        gm_notes_md="Meets at the docks",
        sidebar=[{"label": "Debt", "value": "Owes the guild", "visibility": "gm"}],
    )
    html = doc["journal"]["html"]
    assert "<h2>GM notes</h2>" in html
    head, _, tail = html.partition("<h2>GM notes</h2>")
    assert "Public summary." in head
    assert "Sells maps" in tail and "docks" in tail
    assert "Sells maps" not in head and "docks" not in head
    assert "Owes the guild" in html


def test_facts_become_label_value_lines():
    html = actor(
        values={"armor_class": 14},
        sidebar=[{"label": "Home", "value": "Port Vell", "visibility": "public"}],
    )["journal"]["html"]
    assert "<strong>Home:</strong> Port Vell" in html
    assert "14" in html


def test_empty_source_still_has_a_journal():
    assert "Aldous Pellow" in actor()["journal"]["html"]


def test_no_gm_heading_without_gm_text():
    assert "GM notes" not in actor(summary_md="Just this.")["journal"]["html"]


def test_no_member_sync_and_no_compendium():
    assert not hasattr(adapter, "member_fields")
    assert adapter.compendium_ref({"format": "foundry"}, {}) is None
