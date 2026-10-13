"""How a session is named wherever a title is shown (D300, #1156).

A session with no title reads "Session 14" (its number, D86), never "Untitled"
and never blank. The frontend's twin is ``sessionLabel`` in ``vocabulary.js``;
keep them saying the same thing.

Takes anything with a ``title`` and a ``number`` (a session, or a row that
carries both), so a query that selects columns can use it too.
"""


def session_name(session: object) -> str:
    """The short name: "Session 14", or "This session" for one with no number."""
    number = getattr(session, "number", None)
    if number is not None:
        return f"Session {number}"
    return "This session"


def display_title(session: object) -> str:
    """The title when it has one, otherwise the short name."""
    title = (getattr(session, "title", None) or "").strip()
    return title or session_name(session)
