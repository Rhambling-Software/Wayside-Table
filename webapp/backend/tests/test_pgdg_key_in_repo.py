"""The PGDG apt signing key is committed, not downloaded at build time (#1346).

The backend image used to ``curl`` the key from postgresql.org on every build,
so a build failed whenever that site was unreachable and trusted whatever it
served that day. The key now lives at ``docker/keys/pgdg.asc`` and is COPY'd in.

gpg is not in the backend image, so the fingerprint is computed here from the
armoured file itself: an OpenPGP v4 fingerprint is the SHA-1 of the public-key
packet, which needs only base64 and hashlib. The file's SHA-256 is checked as
well, so any edit to the file (even to a subkey or signature) is noticed.
"""

import base64
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
KEY = ROOT / "docker" / "keys" / "pgdg.asc"


def _comment(label: str) -> str:
    match = re.search(
        rf"^#\s+{label}:\s+([0-9A-Fa-f ]+?)\s*$", DOCKERFILE, re.MULTILINE
    )
    assert match, f"Dockerfile has no `{label}:` comment next to the PGDG key"
    return match.group(1).replace(" ", "").upper()


def _primary_key_fingerprint(armoured: str) -> str:
    lines = armoured.strip().splitlines()
    begin = lines.index("-----BEGIN PGP PUBLIC KEY BLOCK-----")
    end = lines.index("-----END PGP PUBLIC KEY BLOCK-----")
    body = []
    for line in lines[begin + 1 : end]:
        if not line.strip():
            if body:
                break  # headers end at the first blank line; data follows
            continue
        if ":" in line and not body and "=" not in line.split(":")[0]:
            continue  # armour header such as "Version: ..."
        if line.startswith("="):
            break  # CRC-24 line
        body.append(line.strip())
    data = base64.b64decode("".join(body))

    tag = data[0]
    assert tag & 0x80, "not an OpenPGP packet"
    if tag & 0x40:  # new-format header
        assert tag & 0x3F == 6, "first packet is not a public key"
        first = data[1]
        if first < 192:
            length, header = first, 2
        elif first < 224:
            length, header = ((first - 192) << 8) + data[2] + 192, 3
        else:
            raise AssertionError("partial-length key packet")
    else:  # old-format header
        assert (tag >> 2) & 0xF == 6, "first packet is not a public key"
        size = {0: 1, 1: 2, 2: 4}[tag & 3]
        length = int.from_bytes(data[1 : 1 + size], "big")
        header = 1 + size
    packet = data[header : header + length]
    assert packet[0] == 4, "expected a v4 key"
    digest = hashlib.sha1(b"\x99" + len(packet).to_bytes(2, "big") + packet)
    return digest.hexdigest().upper()


def test_the_dockerfile_does_not_download_the_key():
    assert not re.search(
        r"(curl|wget)[^\n]*postgresql\.org/media/keys", DOCKERFILE
    ), "the PGDG key must be COPY'd from docker/keys/, not fetched (#1346)"
    assert "gpg --dearmor" not in DOCKERFILE


def test_the_key_is_copied_in_and_apt_still_verifies_against_it():
    assert "COPY docker/keys/pgdg.asc /usr/share/keyrings/pgdg.asc" in DOCKERFILE
    assert "signed-by=/usr/share/keyrings/pgdg.asc" in DOCKERFILE


def test_the_key_file_is_committed_and_armoured():
    assert KEY.is_file()
    text = KEY.read_text(encoding="utf-8")
    assert text.lstrip().startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----")
    assert "-----END PGP PUBLIC KEY BLOCK-----" in text


def test_the_key_fingerprint_matches_the_dockerfile_comment():
    expected = _comment("fingerprint")
    assert expected == "B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8"
    assert _primary_key_fingerprint(KEY.read_text(encoding="utf-8")) == expected


def test_the_key_sha256_matches_the_dockerfile_comment():
    assert hashlib.sha256(KEY.read_bytes()).hexdigest() == _comment("sha256").lower()
