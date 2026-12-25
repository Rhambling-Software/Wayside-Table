"""The feedback site's people names round (#1376) is what the generator makes.

``tools/feedback-site/static/names-people.js`` is written by
``scripts/export_people_names.py`` from ``app.names``. A change to the lists or
the readings that is not re-exported would have the owner rating names Wayside
Table no longer makes.
"""

from __future__ import annotations

from importlib import util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "export_people_names.py"


def _script():
    spec = util.spec_from_file_location("export_people_names", SCRIPT)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_round_is_current():
    mod = _script()
    assert (
        mod.TARGET.read_text(encoding="utf-8") == mod.build()
    ), "names-people.js is stale: run python scripts/export_people_names.py"
