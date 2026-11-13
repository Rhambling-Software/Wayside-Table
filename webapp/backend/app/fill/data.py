"""The recipes, as data (#1328, docs/design/fill-it-in.md "The port").

``fill_data.json`` is generated from the feedback site's ``fill-data.js`` by
``scripts/port_fill_data.py``, word for word, and committed. Nothing here is
retyped; ``tests/fill/test_data.py`` fails if the two drift.
"""

from __future__ import annotations

import json
from pathlib import Path

DATA_FILE = Path(__file__).with_name("fill_data.json")

_raw: dict = json.loads(DATA_FILE.read_text(encoding="utf-8"))
#: The hash of the source this was exported from (the test reads it).
SOURCE_SHA256: str = _raw.pop("_source_sha256")

SIZES: list[str] = _raw["SIZES"]
SYSTEMS: list[str] = _raw["SYSTEMS"]
NEEDS: dict[str, str] = _raw["NEEDS"]
RELATIONS: list[dict] = _raw["RELATIONS"]
TRADES: list[dict] = _raw["TRADES"]
JOBS: list[dict] = _raw["JOBS"]
GENERAL_TRAITS: list[str] = _raw["GENERAL_TRAITS"]
SECRETS: list[str] = _raw["SECRETS"]
WANTS: list[str] = _raw["WANTS"]
FEARS: list[str] = _raw["FEARS"]
RUMOURS: list[dict] = _raw["RUMOURS"]
FACT_VALUES: dict[str, dict[str, dict]] = _raw["FACT_VALUES"]
FACT_NOT_TABLES: dict[str, list[str]] = _raw["FACT_NOT_TABLES"]

TRADES_BY_ID: dict[str, dict] = {t["id"]: t for t in TRADES}
JOBS_BY_ID: dict[str, dict] = {j["id"]: j for j in JOBS}
