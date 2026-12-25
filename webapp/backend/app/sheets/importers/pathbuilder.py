"""Pathbuilder 2e in (#958, IS-429, D82).

Two inputs, one result:

* :func:`from_json` — Pathbuilder's build JSON (``{success, build: {...}}``),
  the richest source. The server never fetches it: pathbuilder2e.com answers a
  server with a Cloudflare challenge, so the player's browser fetches
  ``json.php?id=<code>`` and posts what it got.
* :func:`from_sheet_pdf` — the form fields of Pathbuilder's fill of the
  official fillable Pathfinder 2e character sheet, read by
  :func:`read_sheet_fields` (pypdf's AcroForm values only: nothing is
  rendered, no script runs).

Which field lands where is **data**: the pack's ``imports.pathbuilder`` map
(``app/sheets/builtin/pf2e/character.json``), passed in or, by default, the
built-in one. This module holds the readings that need a little code (a score
to a modifier, Pathbuilder's 2/4/6/8 to a rank, the shape of a feat row).
Everything outside the map is reported as not read, never dropped silently.
"""

from __future__ import annotations

import io
import json
import math
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.sheets.importers import (
    Check,
    EntryDraft,
    ImportRefused,
    ImportResult,
    Report,
)

#: The largest build JSON and PDF taken, in bytes.
MAX_JSON_BYTES = 1_000_000
MAX_PDF_BYTES = 10 * 1024 * 1024
#: A filled official sheet has about 1,100 fields on four pages.
MAX_PDF_PAGES = 12
MAX_PDF_FIELDS = 5_000
MAX_FIELD_CHARS = 20_000
MAX_ROWS = 600

NOT_THE_SHEET = "This PDF isn't a filled-in Pathfinder character sheet."
NOT_A_BUILD = "This isn't a Pathbuilder 2e build."

_BUILTIN = (
    Path(__file__).resolve().parent.parent / "builtin" / "pf2e" / "character.json"
)
_RANK_OF_BONUS = {0: 0, 2: 1, 4: 2, 6: 3, 8: 4}
_STRIKING = {"striking": 1, "greater striking": 2, "major striking": 3}
_RESILIENT = {"resilient": 1, "greater resilient": 2, "major resilient": 3}
_ABILITY_NAMES = ("str", "dex", "con", "int", "wis", "cha")
_CODE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


@lru_cache(maxsize=1)
def default_mapping() -> Mapping[str, Any]:
    """The built-in definition's ``imports.pathbuilder``."""
    doc = json.loads(_BUILTIN.read_text(encoding="utf-8"))
    return doc["imports"]["pathbuilder"]


def clean_code(code: Any) -> str | None:
    """The Pathbuilder JSON code (``484225``), when one was given."""
    if code is None or code == "":
        return None
    text = str(code).strip()
    if not _CODE.match(text):
        raise ImportRefused("That Pathbuilder code isn't a short code like 484225.")
    return text


# ── Small readers ────────────────────────────────────────────────────────────


def _text(value: Any, empty: list[str], limit: int = 200) -> str | None:
    if not isinstance(value, str):
        return None
    out = " ".join(value.split())
    if out.lower() in empty:
        return None
    return out[:limit]


def _whole(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and math.isfinite(value) and value == int(value):
        value = int(value)
    if isinstance(value, int):
        return value if abs(value) < 10**9 else None
    if isinstance(value, str) and re.fullmatch(r"\s*[+-]?[0-9]{1,9}\s*", value):
        return int(value)
    return None


def _list(value: Any) -> list:
    """*value*, or an empty list for anything a list shouldn't be (#1707)."""
    return value if isinstance(value, list) else []


def _rank_of_bonus(value: Any) -> int | None:
    n = _whole(value)
    return _RANK_OF_BONUS.get(n) if n is not None else None


def _modifier(score: int) -> int:
    return (score - 10) // 2


def _dig(doc: Mapping[str, Any], dotted: str) -> Any:
    cur: Any = doc
    for part in dotted.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _empty_value(value: Any) -> bool:
    if isinstance(value, dict):
        return all(_empty_value(v) for v in value.values())
    return value in (None, "", [], {}, 0, False) or (
        isinstance(value, str) and value.strip().lower() in ("not set", "none")
    )


# ── The build JSON ───────────────────────────────────────────────────────────


def parse_build(doc: Any) -> dict[str, Any]:
    """The ``build`` object of *doc* (a parsed document or its text), or a
    refusal that says what is wrong. Strict about shape, so a document from
    another tool is told apart from a Pathbuilder 2e build."""
    if isinstance(doc, (str, bytes)):
        if len(doc) > MAX_JSON_BYTES:
            raise ImportRefused("That JSON is larger than 1 MB.", 413)
        try:
            doc = json.loads(doc)
        except (ValueError, RecursionError):
            raise ImportRefused("That isn't JSON.") from None
    if not isinstance(doc, dict):
        raise ImportRefused(f"{NOT_A_BUILD} It should be an object.")
    if doc.get("success") is False:
        raise ImportRefused(
            "Pathbuilder answered that it has no such build. "
            "Check the code, or paste what json.php shows."
        )
    build = doc["build"] if "build" in doc else doc
    if not isinstance(build, dict):
        raise ImportRefused(f"{NOT_A_BUILD} Its build should be an object.")
    missing = [
        k
        for k in ("name", "class", "level", "ancestry", "abilities", "proficiencies")
        if k not in build
    ]
    if missing:
        raise ImportRefused(
            f"{NOT_A_BUILD} A build has a name, class, level, ancestry, abilities "
            f"and proficiencies; this has no {', '.join(missing)}."
        )
    problems = []
    if not isinstance(build["name"], str) or not build["name"].strip():
        problems.append("name should be text")
    if not isinstance(build["class"], str) or not build["class"].strip():
        problems.append("class should be text")
    level = _whole(build["level"])
    if level is None or not 1 <= level <= 20:
        problems.append("level should be a whole number from 1 to 20")
    abilities = build["abilities"]
    if not isinstance(abilities, dict) or any(
        _whole(abilities.get(k)) is None for k in _ABILITY_NAMES
    ):
        problems.append("abilities should give str, dex, con, int, wis and cha scores")
    if not isinstance(build["proficiencies"], dict):
        problems.append("proficiencies should be an object")
    for key in (
        "feats",
        "specials",
        "lores",
        "equipment",
        "weapons",
        "armor",
        "spellCasters",
    ):
        value = build.get(key)
        if value is not None and not isinstance(value, list):
            problems.append(f"{key} should be a list")
        elif isinstance(value, list) and len(value) > MAX_ROWS:
            problems.append(f"{key} has more than {MAX_ROWS} rows")
    if problems:
        raise ImportRefused(f"{NOT_A_BUILD} {'; '.join(problems)}.")
    return build


def from_json(
    doc: Any,
    mapping: Mapping[str, Any] | None = None,
    *,
    code: Any = None,
) -> ImportResult:
    """A Pathbuilder build, read through the pack's map."""
    build = parse_build(doc)
    pb = mapping or default_mapping()
    m = pb["build"]
    empty = [e.lower() for e in m.get("empty", [])]
    name = (_text(build["name"], empty) or "Unnamed")[:200]
    result = ImportResult(
        format="json",
        source_ref={
            "kind": "pathbuilder",
            "id": clean_code(code),
            "name": name,
            "format": "json",
        },
    )
    report = result.report
    consumed: set[str] = set()

    def took(key: str) -> None:
        consumed.add(key)

    for key, path in m.get("text", {}).items():
        took(key)
        value = _text(_dig(build, key), empty)
        if value is not None:
            if path == "class.key_attribute":
                value = value.lower()
            result.put(path, value, key)
    for key, path in m.get("numbers", {}).items():
        took(key)
        raw = _dig(build, key)
        if raw is None:
            continue
        n = _whole(raw)
        if n is None:
            report.skipped(key, raw, "Isn't a whole number.")
        else:
            result.put(path, n, key)
    mods = {}
    abilities = build["abilities"]
    took("abilities")
    for key, path in m.get("scores", {}).items():
        score = _whole(abilities.get(key))
        if score is None:
            continue
        mods[key] = _modifier(score)
        result.put(path, mods[key], f"abilities.{key} ({score})")
    _hp_json(build, m.get("hp", {}), result, mods, took)
    profs = build["proficiencies"]
    took("proficiencies")
    mapped_profs = set()
    for key, path in m.get("ranks", {}).items():
        mapped_profs.add(key)
        if key not in profs:
            continue
        rank = _rank_of_bonus(profs[key])
        if rank is None:
            report.skipped(f"proficiencies.{key}", profs[key], "Isn't 0, 2, 4, 6 or 8.")
        else:
            result.put(path, rank, f"proficiencies.{key}")
    caster_profs = {k for k in profs if k.startswith("casting")}
    for key, value in profs.items():
        if key in mapped_profs or key in caster_profs:
            continue
        if _empty_value(value) or value == 0:
            continue
        reason = m.get("unread", {}).get(f"proficiencies.{key}") or (
            "Quest Board has no place for this proficiency."
        )
        report.skipped(f"proficiencies.{key}", value, reason)
    money = build.get("money")
    took("money")
    if isinstance(money, Mapping):
        for key, path in m.get("money", {}).items():
            n = _whole(money.get(key))
            if n is not None and n >= 0:
                result.put(path, n, f"money.{key}")
    took("languages")
    langs = build.get("languages")
    if isinstance(langs, list):
        names = [t for x in langs if (t := _text(x, empty, 100)) is not None][:50]
        if names:
            result.put(m.get("languages", "languages"), names, "languages")
    took("lores")
    _lores_json(build.get("lores"), m.get("lores", "lores"), result, empty)
    _feats_json(build, m, result, empty, took)
    _gear_json(build, m, result, empty, took)
    _casting_json(build, m, result, took)
    # Checks: the numbers Pathbuilder itself worked out.
    took("acTotal")
    ac = _whole(_dig(build, "acTotal.acTotal"))
    if ac is not None:
        result.checks.append(Check("ac", ac, "acTotal.acTotal"))
    hp = m.get("hp", {})
    con = mods.get("con")
    level = _whole(build["level"])
    a, c = (
        _whole(_dig(build, hp.get("ancestry", ""))),
        _whole(_dig(build, hp.get("class", ""))),
    )
    if None not in (con, level, a, c):
        theirs = (
            (a or 0)
            + (_whole(_dig(build, hp.get("bonus", ""))) or 0)
            + (
                (c or 0)
                + (_whole(_dig(build, hp.get("bonus_per_level", ""))) or 0)
                + (con or 0)
            )
            * (level or 1)
        )
        result.checks.append(Check("hp.max", theirs, "attributes"))
    # Everything else in the build.
    unread = m.get("unread", {})
    for key, value in build.items():
        if key in consumed or key in (
            "feats",
            "specials",
            "equipment",
            "weapons",
            "armor",
        ):
            continue
        if key in ("spellCasters",):
            continue
        if _empty_value(value) or unread.get(key) == "":
            continue
        report.skipped(
            key,
            value,
            unread.get(key) or "Quest Board doesn't know this part of a build.",
        )
    for key, reason in unread.items():
        if "." in key and not key.startswith("proficiencies."):
            parent, _, leaf = key.partition(".")
            sub = build.get(parent)
            if isinstance(sub, Mapping) and not _empty_value(sub.get(leaf)):
                if sub.get(leaf) != 0:
                    report.skipped(key, sub.get(leaf), reason)
    return result


def _hp_json(build, hp, result, mods, took) -> None:
    took("attributes")
    ancestry = _whole(_dig(build, hp.get("ancestry", "")))
    klass = _whole(_dig(build, hp.get("class", "")))
    bonus = _whole(_dig(build, hp.get("bonus", ""))) or 0
    per = _whole(_dig(build, hp.get("bonus_per_level", ""))) or 0
    if ancestry is not None:
        result.put(
            hp["ancestry_path"],
            ancestry + bonus,
            "attributes.ancestryhp" + (" + bonushp" if bonus else ""),
        )
    if klass is not None:
        result.put(
            hp["class_path"],
            klass + per,
            "attributes.classhp" + (" + bonushpPerLevel" if per else ""),
        )
    if bonus or per:
        parts = []
        if bonus:
            parts.append(f"{bonus:+d}")
        if per:
            parts.append(f"{per:+d} per level")
        result.report.warn(
            f"Bonus hit points ({', '.join(parts)}) are added into Ancestry and "
            "Class hit points, so the sheet's total matches Pathbuilder's."
        )


def _lores_json(lores, path, result, empty) -> None:
    if not isinstance(lores, list):
        return
    rows = []
    for i, row in enumerate(lores):
        src = f"lores[{i}]"
        if not (isinstance(row, list) and len(row) >= 2):
            result.report.skipped(src, row, "Isn't a [name, rank] pair.")
            continue
        name, rank = _text(row[0], empty, 100), _rank_of_bonus(row[1])
        if name is None or rank is None:
            result.report.skipped(
                src, row, "Isn't a name and a rank of 0, 2, 4, 6 or 8."
            )
            continue
        rows.append({"name": name, "rank": rank})
    if rows:
        result.put(path, rows, "lores")


def _feats_json(build, m, result, empty, took) -> None:
    lists = m.get("lists", {})
    slots = m.get("feat_slots", {})
    skip = m.get("skip_feat_types", {})
    seen: set[str] = set()
    took("feats")
    for i, row in enumerate(_list(build.get("feats"))):
        src = f"feats[{i}]"
        if not (isinstance(row, list) and len(row) >= 3 and isinstance(row[0], str)):
            result.report.skipped(src, row, "Isn't a feat row.")
            continue
        name = _text(row[0], empty)
        if name is None:
            continue
        kind = row[2] if isinstance(row[2], str) else ""
        if kind in skip:
            continue
        seen.add(name.lower())
        choice = _text(row[1], empty, 100) if len(row) > 1 else None
        fields: dict[str, Any] = {}
        level = _whole(row[3]) if len(row) > 3 else None
        if level is not None and 1 <= level <= 20:
            fields["level"] = level
        if kind in slots:
            fields["slot"] = slots[kind]
        result.entries.append(
            EntryDraft(
                field=lists.get("feats", "feats"),
                kind="feat",
                match_name=name,
                name=f"{name} ({choice})" if choice else name,
                fields=fields,
                source=src,
            )
        )
    took("specials")
    for i, special in enumerate(_list(build.get("specials"))):
        name = _text(special, empty)
        if name is None or name.lower() in seen:
            continue
        seen.add(name.lower())
        result.entries.append(
            EntryDraft(
                field=lists.get("features", "class_features"),
                kind="feat",
                match_name=name,
                name=name,
                fields={"slot": "feature"},
                source=f"specials[{i}]",
            )
        )


def _runes(value: Any, table: Mapping[str, int]) -> int:
    return table.get(str(value or "").strip().lower(), 0)


def _gear_json(build, m, result, empty, took) -> None:
    field = m.get("lists", {}).get("inventory", "inventory")
    took("equipment")
    took("weapons")
    took("armor")
    for i, row in enumerate(_list(build.get("equipment"))):
        src = f"equipment[{i}]"
        if not (isinstance(row, list) and row and isinstance(row[0], str)):
            result.report.skipped(src, row, "Isn't an item row.")
            continue
        name = _text(row[0], empty)
        if name is None:
            continue
        qty = _whole(row[1]) if len(row) > 1 else 1
        invested = len(row) > 2 and row[2] == "Invested"
        result.entries.append(
            EntryDraft(
                field=field,
                kind="item",
                match_name=name,
                name=name,
                fields={
                    "qty": max(qty if qty is not None else 1, 0),
                    "where": "worn" if invested else "stowed",
                    "invested": invested,
                },
                source=src,
            )
        )
    for i, w in enumerate(_list(build.get("weapons"))):
        src = f"weapons[{i}]"
        if not isinstance(w, dict) or not isinstance(w.get("name"), str):
            result.report.skipped(src, w, "Isn't a weapon.")
            continue
        name = _text(w["name"], empty)
        if name is None:
            continue
        qty = _whole(w.get("qty"))
        overrides: dict[str, Any] = {}
        runes: dict[str, int] = {}
        pot = _whole(w.get("pot")) or 0
        if pot:
            runes["potency"] = pot
        striking = _runes(w.get("str"), _STRIKING)
        if striking:
            runes["striking"] = striking
        if runes:
            overrides["runes"] = runes
        notes = [
            f"Pathbuilder: {w.get('die') or '?'} {w.get('damageType') or ''}".strip(),
            f"attack {_whole(w.get('attack')):+d}"
            if _whole(w.get("attack")) is not None
            else "",
            f"damage bonus {_whole(w.get('damageBonus')):+d}"
            if _whole(w.get("damageBonus")) is not None
            else "",
        ]
        extra = [r for r in _list(w.get("runes")) if isinstance(r, str)]
        if extra:
            notes.append("runes: " + ", ".join(extra[:10]))
        if isinstance(w.get("mat"), str) and w["mat"]:
            notes.append(f"material: {w['mat']}")
        result.entries.append(
            EntryDraft(
                field=field,
                kind="item",
                match_name=name,
                name=name,
                fields={
                    "qty": max(qty if qty is not None else 1, 0),
                    "where": "held",
                    "notes": "; ".join(n for n in notes if n)[:2000],
                },
                overrides=overrides,
                source=src,
            )
        )
    for i, a in enumerate(_list(build.get("armor"))):
        src = f"armor[{i}]"
        if not isinstance(a, dict) or not isinstance(a.get("name"), str):
            result.report.skipped(src, a, "Isn't armor.")
            continue
        name = _text(a["name"], empty)
        if name is None:
            continue
        qty = _whole(a.get("qty"))
        runes = {}
        pot = _whole(a.get("pot")) or 0
        if pot:
            runes["potency"] = pot
        res = _runes(a.get("res"), _RESILIENT)
        if res:
            runes["resilient"] = res
        worn = bool(a.get("worn"))
        notes = []
        extra = [r for r in _list(a.get("runes")) if isinstance(r, str)]
        if extra:
            notes.append("runes: " + ", ".join(extra[:10]))
        if isinstance(a.get("mat"), str) and a["mat"]:
            notes.append(f"material: {a['mat']}")
        fields = {
            "qty": max(qty if qty is not None else 1, 0),
            "where": "worn" if worn else "stowed",
            "invested": worn,
        }
        if notes:
            fields["notes"] = "; ".join(notes)[:2000]
        result.entries.append(
            EntryDraft(
                field=field,
                kind="item",
                match_name=name,
                name=name,
                fields=fields,
                overrides={"runes": runes} if runes else {},
                source=src,
            )
        )


def _casting_json(build, m, result, took) -> None:
    sc = m.get("spellcasting", {})
    took("spellCasters")
    took("focusPoints")
    took("focus")
    casters = [c for c in _list(build.get("spellCasters")) if isinstance(c, dict)]
    fp = _whole(build.get("focusPoints"))
    if fp:
        result.put(sc.get("focus_points", "focus.max_points"), fp, "focusPoints")
    if not casters:
        focus = build.get("focus")
        if isinstance(focus, dict) and focus:
            _focus_spells(focus, sc, result)
        return
    first = casters[0]
    tradition = str(first.get("magicTradition") or "").lower()
    if tradition in ("arcane", "divine", "occult", "primal"):
        result.put(sc["tradition"], tradition, "spellCasters[0].magicTradition")
    ctype = str(first.get("spellcastingType") or "").lower()
    if ctype in ("prepared", "spontaneous"):
        result.put(sc["type"], ctype, "spellCasters[0].spellcastingType")
    ability = str(first.get("ability") or "").lower()[:3]
    if ability in _ABILITY_NAMES:
        result.put(sc["attribute"], ability, "spellCasters[0].ability")
    rank = _rank_of_bonus(first.get("proficiency"))
    if rank is not None:
        result.put(sc["rank"], rank, "spellCasters[0].proficiency")
    for group in _list(first.get("spells")):
        if not isinstance(group, dict) or not isinstance(group.get("list"), list):
            continue
        rank_n = _whole(group.get("spellLevel"))
        for spell in group["list"][:200]:
            if not isinstance(spell, str) or not spell.strip():
                continue
            if rank_n == 0:
                result.entries.append(
                    EntryDraft(
                        field=sc["cantrips"],
                        kind="spell",
                        match_name=spell.strip(),
                        name=spell.strip(),
                        source="spellCasters[0].spells",
                    )
                )
            elif rank_n is not None and 1 <= rank_n <= 10:
                result.entries.append(
                    EntryDraft(
                        field=sc["spells"],
                        kind="spell",
                        match_name=spell.strip(),
                        name=spell.strip(),
                        fields={"rank": rank_n},
                        source="spellCasters[0].spells",
                    )
                )
    if first.get("prepared"):
        result.report.skipped(
            "spellCasters[0].prepared",
            "prepared lists",
            "Which spells are prepared isn't read; mark them on the sheet.",
        )
    for i, extra in enumerate(casters[1:], start=1):
        result.report.skipped(
            f"spellCasters[{i}]",
            extra.get("name"),
            "The sheet has one spellcasting entry; only the first is read.",
        )
    if isinstance(build.get("focus"), dict) and build["focus"]:
        _focus_spells(build["focus"], sc, result)


def _focus_spells(focus: Mapping[str, Any], sc, result) -> None:
    for tradition in focus.values():
        if not isinstance(tradition, Mapping):
            continue
        for ability in tradition.values():
            if not isinstance(ability, Mapping):
                continue
            for key in ("focusCantrips", "focusSpells"):
                for spell in ability.get(key) or []:
                    if isinstance(spell, str) and spell.strip():
                        result.entries.append(
                            EntryDraft(
                                field=sc["focus_spells"],
                                kind="spell",
                                match_name=spell.strip(),
                                name=spell.strip(),
                                source=f"focus.{key}",
                            )
                        )


# ── The sheet PDF ────────────────────────────────────────────────────────────


def read_sheet_fields(data: bytes) -> dict[str, str]:
    """The filled form fields of a PDF, ``{name: text}``, and nothing else.

    Blocking (pypdf is pure Python and slow on a big file): call it off the
    event loop. Limits: size, page count, field count, characters per value.
    Never decrypts (an encrypted file is refused), never renders, never runs
    anything: ``PdfReader.get_fields`` reads the AcroForm dictionary."""
    from pypdf import PdfReader

    if len(data) > MAX_PDF_BYTES:
        raise ImportRefused("That PDF is larger than 10 MB.", 413)
    if b"%PDF-" not in data[:1024]:
        raise ImportRefused("That isn't a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ImportRefused(
                "That PDF is encrypted. Save an unprotected copy and try again."
            )
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ImportRefused(NOT_THE_SHEET)
        fields = reader.get_fields() or {}
    except ImportRefused:
        raise
    except Exception:  # noqa: BLE001 - any broken file is told plainly
        raise ImportRefused("That PDF could not be read.") from None
    if len(fields) > MAX_PDF_FIELDS:
        raise ImportRefused(NOT_THE_SHEET)
    out: dict[str, str] = {}
    for name, fld in fields.items():
        value = fld.get("/V") if hasattr(fld, "get") else None
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            text = ", ".join(str(v) for v in value)
        else:
            text = str(value)
        if text in ("", "/Off"):
            continue
        out[str(name)[:300]] = text[:MAX_FIELD_CHARS]
    return out


def _on(value: str | None) -> bool:
    return value is not None and value not in ("", "/Off", "Off", "0", "false")


def from_sheet_pdf(
    fields: Mapping[str, str],
    mapping: Mapping[str, Any] | None = None,
    *,
    code: Any = None,
) -> ImportResult:
    """The official sheet's filled fields, read through the pack's map."""
    pb = mapping or default_mapping()
    m = pb["sheet"]
    present = sum(1 for k in m["signature"] if k in fields)
    # Empty fields are not in *fields*; count the filled signature fields, and
    # accept a sheet with all the identity fields and the six scores filled.
    if present < m.get("signature_min", len(m["signature"])) - 2:
        raise ImportRefused(NOT_THE_SHEET)
    empty = [e.lower() for e in m.get("empty", [])]
    name_key = next((k for k, path in m["text"].items() if path == "name"), "")
    name = _text(fields.get(name_key, ""), empty) or "Unnamed"
    result = ImportResult(
        format="sheet",
        source_ref={
            "kind": "pathbuilder",
            "id": clean_code(code),
            "name": name,
            "format": "sheet",
        },
    )
    report = result.report
    used: set[str] = set()

    def get(key: str) -> str | None:
        used.add(key)
        return fields.get(key)

    for key, path in m["text"].items():
        value = _text(get(key), empty)
        if value is not None:
            result.put(path, value, key)
    level = None
    for key, path in m["numbers"].items():
        raw = get(key)
        if raw is None:
            continue
        n = _whole(raw)
        if n is None:
            report.skipped(key, raw, "Isn't a whole number.")
        else:
            result.put(path, n, key)
            if path == "level":
                level = n
    for key, path in m["money"].items():
        raw = get(key)
        n = _whole(raw) if raw is not None else None
        if n is not None and n >= 0:
            result.put(path, n, key)
    mods: dict[str, int] = {}
    for key, path in m["modifiers"].items():
        raw = get(key)
        if raw is None:
            continue
        n = _whole(raw)
        if n is None:
            report.skipped(key, raw, "Isn't a whole number.")
        else:
            mods[path.split(".")[1]] = n
            result.put(path, n, key)
    boxes = m["rank_boxes"]
    for prefix, path in m["ranks"].items():
        rank = 0
        for i, level_name in enumerate(boxes, start=1):
            if _on(get(f"{prefix} {level_name}")):
                rank = i
        if rank == 0:
            for bonus_key, bonus_path in m.get("bonus_ranks", {}).items():
                if bonus_path == path and level is not None:
                    n = _whole(get(bonus_key))
                    if n is not None and n > level:
                        rank = _RANK_OF_BONUS.get(n - level, 0)
        result.put(path, rank, f"{prefix} (boxes)")
    for key in m.get("bonus_ranks", {}):
        used.add(key)
    _lores_sheet(m, fields, result, get, empty)
    _hp_sheet(m, fields, result, mods, level, get)
    ka = m.get("key_attribute")
    if ka:
        raw = _whole(get(ka["field"]))
        if raw is not None:
            candidates = [k for k, v in mods.items() if v == raw]
            if len(candidates) == 1:
                result.put(ka["path"], candidates[0], ka["field"])
            else:
                report.warn(
                    "The key attribute couldn't be told from the sheet "
                    f"(its modifier is {raw:+d}): set it on the sheet."
                )
    langs = _text(get(m["languages"]), empty, 500)
    if langs:
        names = [p.strip()[:100] for p in re.split(r"[,;\n]", langs) if p.strip()]
        if names:
            result.put("languages", names[:50], m["languages"])
    senses = _text(get(m["senses"]), empty, 500)
    if senses:
        names = [p.strip()[:100] for p in re.split(r"[,;\n]", senses) if p.strip()]
        if names:
            result.put("senses", names[:50], m["senses"])
    _gear_sheet(m, fields, result, get, empty)
    _feats_sheet(m, fields, result, get, empty)
    for key, path in m["totals"].items():
        n = _whole(fields.get(key))
        if n is not None:
            result.checks.append(Check(path, n, key))
    _rest_sheet(m, fields, result, used)
    return result


def _lores_sheet(m, fields, result, get, empty) -> None:
    rows = []
    boxes = m["rank_boxes"]
    for name_key, rank_prefix in zip(
        m["lores"]["names"], m["lores"]["ranks"], strict=False
    ):
        name = _text(get(name_key), empty, 100)
        if name is None:
            continue
        rank = 0
        for i, level_name in enumerate(boxes, start=1):
            if _on(get(f"{rank_prefix} {level_name}")):
                rank = i
        rows.append({"name": name, "rank": rank})
    if rows:
        result.put("lores", rows, "Lore fields")
        result.report.warn(
            "The sheet has room for two Lore skills; a build with more has "
            "only these two here. Import the build's JSON to keep them all."
        )


def _hp_sheet(m, fields, result, mods, level, get) -> None:
    hp = m["hp"]
    total = _whole(get(hp["total"]))
    klass = result.data.get("class")
    per = None
    if isinstance(klass, str):
        per = {k.lower(): v for k, v in hp["class_per_level"].items()}.get(
            klass.strip().lower()
        )
    con = mods.get("con")
    if total is None:
        return
    if per is None or con is None or level is None:
        result.report.warn(
            f"The sheet gives {total} maximum hit points but not the Ancestry "
            "and Class hit points they come from: set them on the sheet."
        )
        return
    ancestry = total - (per + con) * level
    if not 0 <= ancestry <= 20:
        result.report.warn(
            f"The maximum hit points ({total}) don't fit a {klass}'s {per} per "
            "level: set Ancestry and Class hit points on the sheet."
        )
        return
    result.put(hp["class_path"], per, f"{klass}'s hit points per level")
    result.put(
        hp["ancestry_path"],
        ancestry,
        f"{hp['total']} ({total}) less {per} + Con {con:+d} per level",
    )
    result.report.warn(
        f"Ancestry hit points ({ancestry}) were worked back from the sheet's "
        f"maximum ({total}); any bonus hit points are in them."
    )


def _names(text: str | None, empty) -> list[str]:
    out = []
    for line in (text or "").splitlines():
        t = _text(line, empty)
        if t:
            out.append(t)
    return out


def _gear_sheet(m, fields, result, get, empty) -> None:
    field = "inventory"
    st = m["strikes"]
    pattern = re.compile(st["pattern"])
    strikes = sorted(
        (k for k in fields if pattern.match(k)),
        key=lambda k: int(pattern.match(k).group(2)),
    )
    for key in strikes:
        name = _text(get(key), empty)
        if name is None:
            continue
        traits = _text(get(st["traits"].format(name=key)), empty, 500)
        damage = _text(fields.get(f"{key} DAMAGE"), empty, 100)
        attack = _whole(fields.get(f"{key} ATTACK BONUS"))
        notes = [
            f"Pathbuilder: attack {attack:+d}" if attack is not None else "",
            f"damage {damage}" if damage else "",
            traits or "",
        ]
        result.entries.append(
            EntryDraft(
                field=field,
                kind="item",
                match_name=name,
                name=name,
                fields={
                    "qty": 1,
                    "where": "held",
                    "notes": "; ".join(n for n in notes if n)[:2000],
                },
                source=key,
            )
        )
    patterns = [re.compile(p) for p in m["items"]["patterns"]]
    worn_re = re.compile(m["items"]["worn"])
    for key in sorted(fields):
        match = next((p for p in patterns if p.match(key)), None)
        if match is None:
            continue
        name = _text(get(key), empty)
        if name is None:
            continue
        worn = bool(worn_re.match(key))
        qty = 1
        counted = re.fullmatch(r"(.*\S)\s*\(([0-9]{1,5})\)", name)
        if counted:
            name, qty = counted.group(1), int(counted.group(2))
        result.entries.append(
            EntryDraft(
                field=field,
                kind="item",
                match_name=name,
                name=name,
                fields={
                    "qty": qty,
                    "where": "worn" if worn else "stowed",
                    "invested": worn,
                },
                source=key,
            )
        )


def _feats_sheet(m, fields, result, get, empty) -> None:
    seen: set[str] = set()
    for spec in m["feat_fields"]:
        pat = re.compile(spec["pattern"])
        for key in sorted(fields):
            if not pat.match(key):
                continue
            for name in _names(get(key), empty):
                if name.lower() in seen:
                    continue
                seen.add(name.lower())
                result.entries.append(
                    EntryDraft(
                        field="feats",
                        kind="feat",
                        match_name=name,
                        name=name,
                        fields={"slot": spec["slot"]},
                        source=key,
                    )
                )
    for key in m["feature_lists"]:
        for name in _names(get(key), empty):
            if name.lower() in seen:
                continue
            seen.add(name.lower())
            result.entries.append(
                EntryDraft(
                    field="class_features",
                    kind="feat",
                    match_name=re.sub(r"\s*\([^)]*\)\s*$", "", name) or name,
                    name=name,
                    fields={"slot": "feature"},
                    source=key,
                )
            )


def _rest_sheet(m, fields, result, used: set[str]) -> None:
    empty = [e.lower() for e in m.get("empty", [])]
    quiet = [re.compile(p) for p in m["worked_out"] + m["ignored"]]
    unread = [(re.compile(p), why) for p, why in m["unread"].items()]
    check_keys = set(m["totals"])
    grouped: dict[str, list[str]] = {}
    for key, value in fields.items():
        if key in used or key in check_keys:
            continue
        if any(p.match(key) for p in quiet):
            continue
        if _text(value, empty) is None and value not in ("/Yes", "/On"):
            continue
        why = next((w for p, w in unread if p.match(key)), None)
        if why is not None:
            grouped.setdefault(why, []).append(key)
            continue
        result.report.skipped(
            key, value, "Quest Board has no place for this on the sheet."
        )
    for why, keys in grouped.items():
        shown = ", ".join(keys[:3]) + (" …" if len(keys) > 3 else "")
        result.report.skipped(shown, f"{len(keys)} fields", why)


def empty_report() -> Report:
    return Report()
