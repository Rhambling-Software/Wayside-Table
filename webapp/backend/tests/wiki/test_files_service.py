"""Attachment validation and storage (lane 8 PR 5, #734, §3.8, W7).

``save_attachment`` is the only place a handout's bytes ever touch disk, so
this is where PDF-vs-anything-else and the size cap are proven, not at the
route.
"""

from __future__ import annotations

import uuid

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
    assert (tmp_path / path).is_file()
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


def test_the_internal_redirect_path_matches_nginx_confs_location():
    """``internal_redirect_path`` and ``nginx.conf``'s ``internal`` location
    must agree on the prefix, or a live server would 404 every download while
    tests stay green.

    Skipped when ``webapp/frontend`` isn't checked out alongside the backend
    (a backend-only test image, e.g. a bind-mounted ``webapp/backend`` in a
    delegate's Docker loop) — CI runs pytest against the whole repository, so
    it always runs there.
    """
    from pathlib import Path

    nginx_path = Path(__file__).resolve().parents[3] / "frontend" / "nginx.conf"
    if not nginx_path.is_file():
        import pytest

        pytest.skip("webapp/frontend isn't checked out alongside the backend here")
    nginx_conf = nginx_path.read_text(encoding="utf-8")
    assert "location /internal-files/ {" in nginx_conf
    assert (
        "internal;"
        in nginx_conf.split("location /internal-files/ {", 1)[1].split("}", 1)[0]
    )
    assert files_service.internal_redirect_path("campaigns/x/files/y.pdf") == (
        "/internal-files/campaigns/x/files/y.pdf"
    )
