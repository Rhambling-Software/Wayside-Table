"""Imported text draws no picture from another server (#1138, D297)."""

from app.reference.sanitize import sanitize_markdown, sanitize_summary

OWN = "/api/campaigns/c-1/files/f-1"


def test_a_markdown_picture_from_outside_becomes_a_link():
    out = sanitize_markdown("A wren ![the wren](https://tracker.example/p.png) sings.")
    assert "![" not in out
    assert "[the wren](https://tracker.example/p.png)" in out


def test_with_no_alt_text_the_link_is_named_by_its_address():
    assert sanitize_markdown("![](http://tracker.example/p.png)") == (
        "[http://tracker.example/p.png](http://tracker.example/p.png)"
    )


def test_a_title_after_the_address_is_dropped_with_the_picture():
    out = sanitize_markdown('![x](https://tracker.example/p.png "Title")')
    assert out == "[x](https://tracker.example/p.png)"


def test_a_reference_style_picture_is_a_link_too():
    out = sanitize_markdown("![x][p]\n\n[p]: https://tracker.example/p.png")
    assert out.startswith("[x][p]")
    assert "![" not in out


def test_other_addresses_are_not_pictures_or_script():
    for target in ("javascript:alert(1)", "data:image/png;base64,AAAA"):
        out = sanitize_markdown(f"![x]({target})")
        assert "![" not in out
        assert "javascript:" not in out
        assert "data:" not in out


def test_an_html_picture_is_dropped_by_the_allowlist():
    out = sanitize_markdown('<p>a <img src="https://tracker.example/p.png"> b</p>')
    assert "tracker.example" not in out
    assert "<img" not in out


def test_one_of_our_own_pictures_is_kept():
    assert sanitize_markdown(f"![a wren]({OWN})") == f"![a wren]({OWN})"


def test_one_of_our_own_pictures_keeps_its_title():
    picture = f'![a wren]({OWN} "At dawn")'
    assert sanitize_markdown(picture) == picture


def test_the_summary_follows_the_same_rule():
    out = sanitize_summary("Seen ![x](https://tracker.example/p.png) here.")
    assert "![" not in out
