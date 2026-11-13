#!/usr/bin/env python3
"""Write ``webapp/backend/app/fill/fill_data.json`` from the feedback site's
``fill-data.js`` (#1328, docs/design/fill-it-in.md "The port").

``fill-data.js`` is the source of truth until Fill it in leaves the feedback
site. Nothing is retyped: node loads the file and prints ``window.QB_FILL`` as
JSON, and that is what is committed, with the SHA-256 of the source (line
endings normalised) so a test can tell, without node, that the two have not
drifted.

    python scripts/port_fill_data.py          # rewrite the JSON
    python scripts/port_fill_data.py --check  # exit 1 if it would change
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools" / "feedback-site" / "static" / "fill-data.js"
TARGET = ROOT / "webapp" / "backend" / "app" / "fill" / "fill_data.json"

#: The JSON key that holds the source's hash.
HASH_KEY = "_source_sha256"

_NODE_PROGRAM = """
const vm = require('vm'), fs = require('fs');
const sandbox = {};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox, {filename: 'fill-data.js'});
process.stdout.write(JSON.stringify(sandbox.QB_FILL));
"""


def source_hash(path: Path = SOURCE) -> str:
    """SHA-256 of the source with CRLF read as LF, so a Windows checkout agrees."""
    text = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(text).hexdigest()


def export_data(path: Path = SOURCE) -> dict:
    """What node makes of the source: ``window.QB_FILL`` as a dict."""
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("node is needed to export fill-data.js")
    out = subprocess.run(
        [node, "-e", _NODE_PROGRAM, str(path)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    return json.loads(out)


def render(data: dict, digest: str) -> str:
    return json.dumps({HASH_KEY: digest, **data}, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str]) -> int:
    text = render(export_data(), source_hash())
    if "--check" in argv:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            print(f"{TARGET} is out of date: run python scripts/port_fill_data.py")
            return 1
        return 0
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
