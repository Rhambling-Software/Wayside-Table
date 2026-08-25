"""Structural guard against silently dropped session response fields (#417).

``build_session_response`` constructs ``SessionResponse`` field by field. That
list is kept in sync by hand, and nothing caught it drifting: five declared
fields — ``lore_generation_status``, ``lore_generation_error``,
``content_approved_at``, ``content_approved_by_id`` and ``erasure_notes`` —
were never populated at all, so the lore-generation status UI could not render,
the GM's approval state was invisible, and #118 erasure notices never appeared.

It was found by accident, while adding a sixth field to the same builder.

This test makes the invariant structural: every field on ``SessionResponse``
that corresponds to an attribute of ``Session`` must actually be passed. It is
deliberately a source-level check rather than a value comparison, because a
value check only catches fields a test author remembered to populate — which is
the same failure mode that let this happen.
"""

import ast
import inspect
import textwrap

from app.models.session import Session
from app.schemas.session import SessionResponse
from app.services import session_service


def _kwargs_passed_to_session_response() -> set[str]:
    """Return the kwarg names in build_session_response's SessionResponse(...) call."""
    source = textwrap.dedent(inspect.getsource(session_service.build_session_response))
    tree = ast.parse(source)
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SessionResponse"
    ]
    assert len(calls) == 1, (
        "expected exactly one SessionResponse(...) construction in "
        f"build_session_response, found {len(calls)}"
    )
    return {kw.arg for kw in calls[0].keywords if kw.arg is not None}


def test_every_session_backed_response_field_is_populated():
    passed = _kwargs_passed_to_session_response()

    # Fields that come from somewhere other than the Session row — computed by
    # the service or assembled from relationships — are out of scope here.
    session_backed = {
        name for name in SessionResponse.model_fields if hasattr(Session, name)
    }

    missing = sorted(session_backed - passed)
    assert not missing, (
        "SessionResponse declares these Session-backed fields, but "
        "build_session_response never passes them, so the API silently returns "
        f"their defaults: {missing}. Add them to the builder."
    )


def test_builder_does_not_pass_unknown_fields():
    # The mirror image: a kwarg that is no longer a response field would be a
    # TypeError at runtime, but only on a code path someone happens to exercise.
    passed = _kwargs_passed_to_session_response()
    unknown = sorted(passed - set(SessionResponse.model_fields))
    assert not unknown, f"build_session_response passes unknown fields: {unknown}"
