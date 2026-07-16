"""Shared pagination helpers for list endpoints.

Convention (see ``docs/API.md``): paginated endpoints accept ``limit`` and
``offset`` query parameters and report the total unfiltered count in the
``X-Total-Count`` response header. The response body stays a plain JSON array,
so existing clients that ignore the header keep working unchanged.
"""

from dataclasses import dataclass

from fastapi import Query

DEFAULT_LIMIT = 200
MAX_LIMIT = 500


@dataclass(frozen=True)
class Pagination:
    """Validated, clamped pagination parameters."""

    limit: int
    offset: int


def pagination(
    limit: int = Query(
        DEFAULT_LIMIT,
        ge=1,
        description=(
            f"Maximum number of items to return. Defaults to {DEFAULT_LIMIT}; "
            f"values above {MAX_LIMIT} are clamped to {MAX_LIMIT}."
        ),
    ),
    offset: int = Query(
        0,
        ge=0,
        description="Number of items to skip before returning results.",
    ),
) -> Pagination:
    """FastAPI dependency yielding clamped ``limit``/``offset`` values.

    A ``limit`` above :data:`MAX_LIMIT` is clamped down rather than rejected;
    negative or non-integer ``limit``/``offset`` values are rejected by FastAPI
    with a 422 response.
    """
    return Pagination(limit=min(limit, MAX_LIMIT), offset=offset)
