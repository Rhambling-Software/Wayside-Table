"""Attachment validation and storage (lane 8 PR 5, #734, §3.8, W7).

``save_attachment`` is the only place a handout's bytes ever touch disk, so
this is where PDF-vs-anything-else and the size cap are proven, not at the
route.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app.services import files_service

#: A small, real PDF (one page, "Hello World") — widely used as a minimal
#: fixture because most PDF libraries, pypdf included, parse it cleanly.
_MINIMAL_PDF = b"""%PDF-1.1
%\xc2\xa5\xc2\xb1\xc3\xab

1 0 obj
  << /Type /Catalog
     /Pages 2 0 R
  >>
endobj

2 0 obj
  << /Type /Pages
     /Kids [3 0 R]
     /Count 1
     /MediaBox [0 0 300 144]
  >>
endobj

3 0 obj
  <<  /Type /Page
      /Parent 2 0 R
      /Resources
       << /Font
           << /F1
               << /Type /Font
                  /Subtype /Type1
                  /BaseFont /Times-Roman
               >>
           >>
       >>
      /Contents 4 0 R
  >>
endobj

4 0 obj
  << /Length 55 >>
stream
  BT
    /F1 18 Tf
    0 0 Td
    (Hello World) Tj
  ET
endstream
endobj

xref
0 5
0000000000 65535 f
0000000018 00000 n
0000000077 00000 n
0000000178 00000 n
0000000457 00000 n
trailer
  <<  /Root 1 0 R
      /Size 5
  >>
startxref
565
%%EOF
"""


def test_a_pdf_is_stored_with_its_page_count(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    campaign_id = uuid.uuid4()

    kind, path, size, pages = files_service.save_attachment(_MINIMAL_PDF, campaign_id)

    assert kind == "pdf"
    assert pages == 1
    assert size == len(_MINIMAL_PDF)
    assert path.startswith(f"campaigns/{campaign_id}/files/")
    assert path.endswith(".pdf")
    # Under media_root/private — not media_root itself, which nginx's public
    # /media/ location also serves (the security hole this whole module
    # exists to close). A regression here means an attachment is reachable
    # at a public, cache-forever address the moment its random name leaks.
    assert (tmp_path / "private" / path).is_file()
    assert not (tmp_path / path).exists()
    # A random name, not a page-derived one: the address itself must carry
    # nothing about which page this belongs to (W7).
    assert str(campaign_id) not in path.rsplit("/", 1)[-1]


def test_plain_text_is_stored_as_given(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    kind, path, size, pages = files_service.save_attachment(
        b"The split-key opens the third door.", uuid.uuid4()
    )
    assert kind == "text"
    assert pages is None
    assert size == len(b"The split-key opens the third door.")


def test_an_unsupported_type_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    with pytest.raises(files_service.AttachmentError):
        files_service.save_attachment(
            b"\x89PNG\r\n\x1a\nnot really a png", uuid.uuid4()
        )


def test_an_empty_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    with pytest.raises(files_service.AttachmentError):
        files_service.save_attachment(b"", uuid.uuid4())


def test_over_the_size_cap_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    monkeypatch.setattr(files_service.settings, "media_max_upload_bytes", 10)
    with pytest.raises(files_service.AttachmentError):
        files_service.save_attachment(_MINIMAL_PDF, uuid.uuid4())


def test_never_writes_outside_media_root_private(tmp_path, monkeypatch):
    """Every attachment lands under ``media_root/private`` — never bare
    ``media_root``, which nginx's public ``/media/`` location also serves.

    This is the property a whole nginx location (``^~ /media/private/``)
    exists only to double-check; if this ever regressed, that location would
    be guarding an empty directory while the real files sat one level up,
    fully public.
    """
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    _, path, _, _ = files_service.save_attachment(_MINIMAL_PDF, uuid.uuid4())

    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(written) == 1
    relative_to_root = written[0].relative_to(tmp_path)
    assert relative_to_root.parts[0] == "private"
    assert str(relative_to_root) == str(Path("private") / path)


def test_absolute_path_and_internal_redirect_path_agree_with_save_attachment(
    tmp_path, monkeypatch
):
    """The three ways an attachment's ``relative_path`` is turned into
    somewhere real (written to, read from, or redirected to) must all mean
    the same file, or one of them is quietly reaching a different — public —
    one."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    campaign_id = uuid.uuid4()
    _, path, _, _ = files_service.save_attachment(_MINIMAL_PDF, campaign_id)

    on_disk = files_service.absolute_path(campaign_id, path)
    assert on_disk == tmp_path / "private" / path
    assert on_disk.is_file()

    assert files_service.internal_redirect_path(path) == f"/internal-files/{path}"


def _nginx_conf() -> str | None:
    nginx_path = Path(__file__).resolve().parents[3] / "frontend" / "nginx.conf"
    return nginx_path.read_text(encoding="utf-8") if nginx_path.is_file() else None


def _skip_without_nginx_conf():
    import pytest

    pytest.skip("webapp/frontend isn't checked out alongside the backend here")


def test_the_internal_redirect_path_matches_nginx_confs_location():
    """``internal_redirect_path`` and ``nginx.conf``'s ``internal`` location
    must agree on the prefix, or a live server would 404 every download while
    tests stay green.

    Skipped when ``webapp/frontend`` isn't checked out alongside the backend
    (a backend-only test image, e.g. a bind-mounted ``webapp/backend`` in a
    delegate's Docker loop) — CI runs pytest against the whole repository, so
    it always runs there.
    """
    nginx_conf = _nginx_conf()
    if nginx_conf is None:
        _skip_without_nginx_conf()
    assert "location /internal-files/ {" in nginx_conf
    block = nginx_conf.split("location /internal-files/ {", 1)[1].split("}", 1)[0]
    assert "internal;" in block
    # Aliased into the private subtree, not media_root itself (the fix for
    # the security hole this test's neighbours are about): if this ever
    # pointed at plain /app/media/ again, X-Accel-Redirect would still work
    # (it would just be redundant with the public location), which is why
    # this assertion, not a passing request, is what has to catch it.
    assert "alias /app/media/private/;" in block
    assert files_service.internal_redirect_path("campaigns/x/files/y.pdf") == (
        "/internal-files/campaigns/x/files/y.pdf"
    )


def test_the_private_subtree_is_refused_under_the_public_media_location():
    """The other half of the fix: even if ``internal_redirect_path`` or the
    ``internal`` alias above ever drifted, a direct ``GET
    /media/private/...`` must still 404 — this is what actually stops a
    leaked or forwarded attachment URL from working forever with public,
    cache-forever headers.
    """
    nginx_conf = _nginx_conf()
    if nginx_conf is None:
        _skip_without_nginx_conf()
    assert "location ^~ /media/private/ {" in nginx_conf
    block = nginx_conf.split("location ^~ /media/private/ {", 1)[1].split("}", 1)[0]
    assert "return 404;" in block
    # The public location itself is still there, and still public — this
    # fix must not have accidentally locked out ordinary page pictures.
    assert "location /media/ {" in nginx_conf
    assert 'Cache-Control "public, max-age=31536000, immutable"' in nginx_conf
