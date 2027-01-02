#!/usr/bin/env python3
"""Copy a final release to the GitHub copy of this repository (#1880).

    python3 scripts/github_release.py --tag v6.1.0

The release is read from this server, with its notes and files. It is safe to
run again: notes that are there are left alone, and only missing files are
added, so a rules pack attached later is sent by running it once more.
A prerelease gets no release there.

GitHub reads notes differently from Forgejo, so they are changed on the way:
it breaks a line wherever the text does, links ``#123`` to its own issues, and
tells anyone whose name follows an ``@``.

Needs GITHUB_COPY_TOKEN (contents: write on that one repository) and, for a private
server, FORGEJO_TOKEN.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_check  # noqa: E402

GITHUB_REPO = "Rhambling-Software/Wayside-Table"
GITHUB = f"https://github.com/{GITHUB_REPO}"
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPO}"
GITHUB_UPLOADS = f"https://uploads.github.com/repos/{GITHUB_REPO}"

_FENCE = re.compile(r"^\s*(```|~~~)")
_BLOCK = re.compile(
    r"^\s*([-*+]\s|\d+[.)]\s|#{1,6}\s|>|\||```|~~~|---+\s*$|\*\*\*+\s*$|<)"
)
_ENDS_ITSELF = re.compile(r"^\s*(#{1,6}\s|\||```|~~~|---+\s*$|<)")
#: Code, links and addresses, which are left as they are.
_KEEP = re.compile(r"(```.*?```|`[^`\n]*`|\[[^\]]*\]\([^)]*\)|https?://\S+)", re.S)


def unwrap(text: str) -> str:
    """One line for each paragraph and list item."""
    out: list[str] = []
    fenced = False
    for line in text.replace("\r\n", "\n").split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
            out.append(line)
        elif (
            fenced
            or not line.strip()
            or _BLOCK.match(line)
            or not out
            or not out[-1].strip()
            or _ENDS_ITSELF.match(out[-1])
        ):
            out.append(line)
        else:
            out[-1] = f"{out[-1].rstrip()} {line.strip()}"
    return "\n".join(out)


def _point_at_github(match: re.Match, tag: str) -> str:
    target = match[2]
    if re.match(r"(https?:|mailto:|#)", target):
        return match[0]
    return f"{match[1]}({GITHUB}/blob/{tag}/{target.lstrip('./')})"


def convert(body: str, tag: str, repo_url: str) -> str:
    """A release's notes as GitHub should show them."""
    parts = _KEEP.split(unwrap(body))
    for i, part in enumerate(parts):
        if i % 2 == 0:
            part = re.sub(
                r"(?<![\w/&#])#(\d{1,5})\b", rf"[#\1]({repo_url}/issues/\1)", part
            )
            parts[i] = re.sub(r"(?<![\w/.])@[A-Za-z][\w/-]*", r"`\g<0>`", part)
        elif part.startswith("["):
            parts[i] = re.sub(
                r"^(\[[^\]]*\])\(([^)]*)\)$",
                lambda m: _point_at_github(m, tag),
                part,
                flags=re.S,
            )
    text = "".join(parts).strip()
    return text.replace(f"{repo_url}/src/tag/", f"{GITHUB}/blob/") + "\n"


def _call(
    method: str,
    url: str,
    *,
    auth: str | None,
    data: bytes | None = None,
    kind: str = "application/json",
    missing_ok: bool = False,
):
    headers = {"User-Agent": "release-script", "Content-Type": kind}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    if auth:
        # Unredirected: a redirect to another host must not carry the token.
        request.add_unredirected_header("Authorization", auth)
    try:
        with urllib.request.urlopen(request, timeout=90) as answer:  # noqa: S310
            return answer.read()
    except urllib.error.HTTPError as error:
        if missing_ok and error.code == 404:
            return None
        said = error.read()[:300].decode(errors="replace")
        raise SystemExit(f"{method} {url}: HTTP {error.code} {said}") from None


def copy_release(
    tag: str, *, api: str, repo_url: str, token: str, latest: bool, call=_call
) -> int:
    """Make the release, or finish one. Returns how many files were sent."""
    forgejo = os.environ.get("FORGEJO_TOKEN")
    here = f"token {forgejo}" if forgejo else None
    there = f"Bearer {token}"
    name = urllib.parse.quote(tag, safe="")
    source = json.loads(call("GET", f"{api}/releases/tags/{name}", auth=here))
    found = call(
        "GET", f"{GITHUB_API}/releases/tags/{name}", auth=there, missing_ok=True
    )
    if found is None:
        found = call(
            "POST",
            f"{GITHUB_API}/releases",
            auth=there,
            data=json.dumps(
                {
                    "tag_name": tag,
                    "name": source["name"],
                    "body": convert(source["body"], tag, repo_url),
                    "make_latest": "true" if latest else "false",
                }
            ).encode(),
        )
    release = json.loads(found)
    have = {asset["name"] for asset in release["assets"]}
    sent = 0
    for asset in source["assets"]:
        if asset["name"] in have:
            continue
        # A release file can be a link to anywhere. Only this server's own
        # files are copied, and only this server is sent its token.
        url = asset["browser_download_url"]
        if not url.startswith(f"{repo_url}/"):
            print(f"{asset['name']} is a link to another place: not copied")
            continue
        data = call("GET", url, auth=here)
        answer = json.loads(
            call(
                "POST",
                f"{GITHUB_UPLOADS}/releases/{release['id']}/assets"
                f"?name={urllib.parse.quote(asset['name'])}",
                auth=there,
                data=data,
                kind="application/octet-stream",
            )
        )
        digest = f"sha256:{hashlib.sha256(data).hexdigest()}"
        if answer["size"] != len(data) or answer.get("digest") not in (None, digest):
            raise SystemExit(f"{asset['name']} did not arrive whole")
        sent += 1
    print(f"{release['html_url']}: {sent} file(s) sent")
    return sent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--tag", required=True)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"v\d+\.\d+\.\d+", args.tag):
        print(f"{args.tag} is not a final release: nothing to do")
        return 0
    token = os.environ.get("GITHUB_COPY_TOKEN", "")
    if not token:
        print("No GitHub token is set: nothing to do")
        return 0
    repo = os.environ["REPO"]
    server = os.environ["SERVER_URL"].rstrip("/")
    copy_release(
        args.tag,
        api=f"{server}/api/v1/repos/{repo}",
        repo_url=f"{server}/{repo}",
        token=token,
        latest=release_check.moves_latest(args.tag, release_check._tags()),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
