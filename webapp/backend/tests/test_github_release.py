"""scripts/github_release.py: a final release on the GitHub copy (#1880)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
HERE = "https://forge.example/owner/table"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location(
        "github_release", _ROOT / "scripts" / "github_release.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_notes_read_the_same_on_github(script):
    notes = (
        "It now **waits**\nfor the server.\n\n**Fixed**\n\n"
        "- **[webapp] One thing**\n  over two lines. (#12)\n- Another, by @someone\n\n"
        "```\nkeep #34\nas it is\n```\n"
        f"[the guide](docs/OPERATIONS.md) and [all]({HERE}/src/tag/v1.2.3/CHANGELOG.md)"
    )
    assert script.convert(notes, "v1.2.3", HERE) == (
        "It now **waits** for the server.\n\n**Fixed**\n\n"
        f"- **[webapp] One thing** over two lines. ([#12]({HERE}/issues/12))\n"
        "- Another, by `@someone`\n\n"
        "```\nkeep #34\nas it is\n```\n"
        f"[the guide]({script.GITHUB}/blob/v1.2.3/docs/OPERATIONS.md) and "
        f"[all]({script.GITHUB}/blob/v1.2.3/CHANGELOG.md)\n"
    )


class _Servers:
    """This server with one release and two files, and GitHub."""

    def __init__(self, release=None):
        self.release = release
        self.calls = []

    def __call__(
        self, method, url, *, auth, data=None, kind="application/json", missing_ok=False
    ):
        self.calls.append((method, url, auth))
        if url.startswith("https://forge.example/api"):
            files = [
                {"name": n, "browser_download_url": f"{HERE}/releases/{n}"}
                for n in ("a.qbpack", "b.qbpack")
            ]
            files += [
                {"name": "x", "browser_download_url": "https://forge.example.evil/x"}
            ]
            return json.dumps({"name": "v1.2.3", "body": "Notes.", "assets": files})
        if url.startswith(f"{HERE}/releases/"):
            return b"pack"
        if "uploads" in url:
            return json.dumps({"size": len(data)})
        if method == "GET":
            return json.dumps(self.release) if self.release else None
        self.made = json.loads(data)
        return json.dumps({"id": 1, "html_url": "x", "assets": []})


def _copy(script, servers):
    return script.copy_release(
        "v1.2.3",
        api="https://forge.example/api/v1/repos/owner/table",
        repo_url=HERE,
        token="gh",
        latest=True,
        call=servers,
    )


def test_a_release_is_made_with_its_files(script, monkeypatch):
    monkeypatch.setenv("FORGEJO_TOKEN", "fj")
    servers = _Servers()
    assert _copy(script, servers) == 2
    assert servers.made["tag_name"] == "v1.2.3"
    assert servers.made["make_latest"] == "true"
    # Neither server is ever handed the other one's token.
    for _, url, auth in servers.calls:
        assert auth == ("token fj" if "forge.example/" in url else "Bearer gh")
    # A file that is only a link to another site is never asked for.
    assert not [url for _, url, _ in servers.calls if "evil" in url]


def test_a_redirect_does_not_carry_the_token(script, monkeypatch):
    sent = []

    class _Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return b""

    monkeypatch.setattr(
        script.urllib.request, "urlopen", lambda r, timeout: sent.append(r) or _Answer()
    )
    script._call("GET", f"{HERE}/x", auth="token fj")
    # ``headers`` are what urllib repeats at a redirect's target.
    assert "Authorization" not in sent[0].headers
    assert sent[0].unredirected_hdrs["Authorization"] == "token fj"


def test_running_it_again_only_adds_what_is_missing(script):
    servers = _Servers({"id": 1, "html_url": "x", "assets": [{"name": "a.qbpack"}]})
    assert _copy(script, servers) == 1
    assert not hasattr(servers, "made")


@pytest.mark.parametrize("tag", ["v1.2.3-rc1", "v1.2"])
def test_only_a_final_release_is_copied(script, monkeypatch, tag):
    monkeypatch.setenv("GITHUB_COPY_TOKEN", "gh")
    monkeypatch.setattr(script, "copy_release", lambda *a, **k: pytest.fail("copied"))
    assert script.main(["--tag", tag]) == 0


def test_a_repository_without_the_token_does_nothing(script, monkeypatch):
    monkeypatch.delenv("GITHUB_COPY_TOKEN", raising=False)
    monkeypatch.setattr(script, "copy_release", lambda *a, **k: pytest.fail("copied"))
    assert script.main(["--tag", "v1.2.3"]) == 0
