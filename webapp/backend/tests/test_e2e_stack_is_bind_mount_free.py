"""The journeys stack must not mount anything from the host (#726).

The Forgejo runner executes a job inside a container that talks to the *host's*
Docker daemon. A `./webapp/...` source in a compose file therefore names a path
the daemon cannot see — and Docker creates an **empty directory** there rather
than failing, so the symptom arrives later and somewhere else. The first CI run
of the `journeys` job died on it: postgres exited 126, because
`/docker-entrypoint-initdb.d/init.sh` was a directory.

`docker-compose.e2e.yml` fixes that by baking everything into images, and the
property is easy to lose again: one `volumes:` entry added to a service, or one
base-file mount left un-overridden, and the whole job goes back to failing in a
way whose message does not mention mounts.

So it is asserted here, in the suite that already guards the other cross-file
agreements. Text, not `docker compose config`: this must run in the backend test
job, which has no Docker, and the thing being checked is what somebody typed.

`docker-compose.e2e.dev.yml` is exempt and is *supposed* to have mounts — it is
the local edit loop, opted into with QB_E2E_DEV=1, and CI never loads it.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "docker-compose.yml"
OVERLAY = ROOT / "docker-compose.e2e.yml"


def _services_with_host_mounts(text: str) -> dict[str, list[str]]:
    """Map service name -> its `- ./…` volume lines, from a compose file.

    A deliberately small scanner rather than a YAML parse: the overlay uses
    Compose's `!override` tag, which is not YAML any stock loader will take, and
    the question here ("did somebody write a host path") is a question about the
    text.
    """
    found: dict[str, list[str]] = {}
    service = None
    in_services = False
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if re.match(r"^services:\s*$", raw):
            in_services = True
            continue
        if re.match(r"^\S", raw):  # any other top-level key ends the block
            in_services = False
            service = None
            continue
        if not in_services:
            continue
        name = re.match(r"^  ([A-Za-z0-9_.-]+):\s*$", raw)
        if name:
            service = name.group(1)
            continue
        if service and re.match(r"^\s+-\s+\.{1,2}/", raw):
            found.setdefault(service, []).append(raw.strip())
    return found


def test_the_overlay_itself_mounts_nothing_from_the_host():
    mounts = _services_with_host_mounts(OVERLAY.read_text(encoding="utf-8"))
    assert not mounts, (
        "docker-compose.e2e.yml mounts host paths: "
        + "; ".join(f"{svc}: {', '.join(lines)}" for svc, lines in mounts.items())
        + ". The e2e stack must run with no bind mount, because the CI runner's "
        "Docker daemon cannot see the checkout (#726). Bake it into an image "
        "instead — see the Dockerfile's e2e stages — or, if it is only for a "
        "local edit loop, put it in docker-compose.e2e.dev.yml."
    )


@pytest.mark.parametrize(
    "service", sorted(_services_with_host_mounts(BASE.read_text(encoding="utf-8")))
)
def test_every_base_mount_is_overridden_by_the_overlay(service):
    """A mount the *base* file declares is inherited unless the overlay drops it.

    `volumes:` merges across compose files, so replacing the list needs the
    explicit `!override` tag. Forgetting it is silent: the service keeps the
    base's host path and the stack keeps working locally.
    """
    text = OVERLAY.read_text(encoding="utf-8")
    block = re.search(
        rf"^  {re.escape(service)}:\s*$(.*?)(?=^  \S|\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert block, (
        f"docker-compose.yml bind-mounts a host path into `{service}`, but "
        "docker-compose.e2e.yml does not mention that service at all, so the "
        "mount is inherited (#726)."
    )
    assert "volumes: !override" in block.group(1), (
        f"`{service}` inherits a host bind mount from docker-compose.yml. The "
        "e2e overlay must restate its volumes with `volumes: !override` — a "
        "plain `volumes:` merges with the base's rather than replacing it "
        "(#726)."
    )
