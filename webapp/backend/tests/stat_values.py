"""Does a stat block an adapter wrote fit its game's schema? A reading for the
tests: the app itself checks a page's stats against its sheet (D205)."""


def _index_schema_fields(section: dict) -> dict[str, dict]:
    """Flatten a schema section's groups into ``{field_key: field_def}``."""
    field_defs: dict[str, dict] = {}
    for group in section.get("groups", []):
        for field in group.get("fields", []):
            field_defs[field["key"]] = field
    return field_defs


def _validate_field_value(field: dict, value) -> None:
    """Raise ValueError if *value* violates *field*'s type/constraints.

    A ``None`` value is treated as "field omitted" (partial data is allowed).
    """
    if value is None:
        return
    ftype = field.get("type")
    label = field.get("label") or field.get("key")
    if ftype == "int":
        # bool is a subclass of int in Python — reject it explicitly.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"'{label}' must be an integer")
        lo = field.get("min")
        hi = field.get("max")
        if lo is not None and value < lo:
            raise ValueError(f"'{label}' must be at least {lo}")
        if hi is not None and value > hi:
            raise ValueError(f"'{label}' must be at most {hi}")
    elif ftype in ("str", "text"):
        if not isinstance(value, str):
            raise ValueError(f"'{label}' must be text")
    elif ftype == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"'{label}' must be true or false")
    elif ftype == "enum":
        choices = field.get("choices") or []
        if not isinstance(value, str) or value not in choices:
            raise ValueError(f"'{label}' must be one of: {', '.join(choices)}")
    elif ftype in ("list[str]", "list[text]"):
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            raise ValueError(f"'{label}' must be a list of text values")
    else:
        raise ValueError(f"'{label}' has an unsupported field type")


def validate_stats_values(definition: dict, entry_type: str, values: dict) -> None:
    """Validate a stat *values* payload against *definition* for *entry_type*.

    Raises ValueError on: entry_type with no section, unknown field key, type
    mismatch, out-of-range int, or unknown enum choice. Missing fields are
    fine (partial data is allowed). Hand-rolled — no jsonschema dependency.
    """
    section = definition.get(entry_type)
    if section is None:
        raise ValueError(
            f"This game system has no stat fields for '{entry_type}' entries"
        )
    if not isinstance(values, dict):
        raise ValueError("stats values must be an object")
    field_defs = _index_schema_fields(section)
    for key, value in values.items():
        field = field_defs.get(key)
        if field is None:
            raise ValueError(f"Unknown stat field '{key}'")
        _validate_field_value(field, value)
