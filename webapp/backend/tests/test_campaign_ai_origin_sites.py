"""Every resolution with a campaign in scope must say which campaign (#128).

The per-campaign providers are only as real as the *origin sites*. Resolution
itself is one function per side and is well tested; the way this feature breaks
is that somebody adds a nineteenth call site next month, writes
``get_llm_config(db)`` because that is what every example in the file says, and
a group's summarisation quietly goes back on the admin's key. Nothing fails. The
summary is fine. The bill is just wrong, on someone else's card.

That is not a class of bug review catches reliably, because the omitted argument
is invisible — it looks exactly like correct code. So it is checked
mechanically, in the same spirit as #484's signature guard: parse the modules
that resolve AI configs, and for every call in a function that plainly has a
campaign in scope, require ``campaign_id=`` to be passed.

The rule is deliberately crude, and both halves of the crudeness are on purpose:

* **Scope is judged by name**, from arguments and assignments — ``campaign``,
  ``campaign_id``, ``session``, ``session_id``, ``row``/``draft``/``entry``
  are not in the list because "has a variable called row" is not evidence of
  anything. A false negative here costs a missed site; a false positive costs
  an argument nobody can pass, which is worse.
* **The escape hatch is an allowlist with a reason**, not a magic comment. A
  genuinely instance-scoped caller exists (the admin test buttons, the provider
  canary) and must keep working — but adding one should be a deliberate edit to
  this list, read by whoever reviews it, rather than a line of prose in a file
  nobody diffs.
"""

import ast
import pathlib

import pytest

#: The resolvers. ``require_llm_config`` is a wrapper but takes the same
#: argument, so omitting it there is the same mistake.
RESOLVERS = {"get_llm_config", "require_llm_config", "get_whisper_config"}

#: Modules that resolve an AI config for real work. Not a glob: adding a module
#: here should be a decision, and a glob would silently start policing tests.
WATCHED = (
    # No resolver calls today. Listed because it is where AI-facing admin
    # endpoints go, so the next one written there is policed on the day it is
    # written rather than whenever someone remembers this file exists.
    "app/routers/admin.py",
    "app/routers/bot.py",
    "app/routers/campaign_ai.py",
    "app/routers/campaign_export.py",
    "app/routers/campaign_members.py",
    "app/routers/campaign_story.py",
    "app/routers/campaigns.py",
    "app/routers/lore.py",
    "app/routers/lore_drafts.py",
    "app/routers/lore_files.py",
    "app/routers/lore_links.py",
    "app/routers/sessions.py",
    "app/routers/users.py",
    "app/routers/wiki_tools.py",
    "app/routers/workbench.py",
    "app/services/capability_service.py",
    "app/services/lore_service.py",
    "app/tasks/announcement_tasks.py",
    "app/tasks/canary_tasks.py",
    "app/tasks/cleanup_tasks.py",
    "app/tasks/erasure_tasks.py",
    "app/tasks/llm_task.py",
    "app/tasks/planning_tasks.py",
    "app/tasks/recording_tasks.py",
    "app/tasks/reminder_tasks.py",
    "app/tasks/room_tasks.py",
    "app/tasks/wiki_tasks.py",
)

#: Names whose presence means a campaign is reachable from this function.
CAMPAIGN_SCOPE_NAMES = {"campaign", "campaign_id", "session", "session_id"}

#: ``(module, enclosing function)`` → why this one is instance-scoped.
#:
#: Each of these answers a question about the *deployment*, not about a
#: campaign, and routing it through a campaign's provider would spend someone
#: else's money or report on an endpoint they cannot fix.
INSTANCE_SCOPED = {
    (
        "app/routers/users.py",
        "admin_test_llm",
    ): "Admin's own connectivity button — probes the instance endpoint an admin can fix.",
    (
        "app/routers/users.py",
        "admin_test_whisper",
    ): "Same, on the ASR side.",
    (
        "app/routers/bot.py",
        "bot_get_settings",
    ): "Describes the deployment to the bot at startup, before any campaign exists.",
    (
        "app/tasks/canary_tasks.py",
        "_provider_canary_async",
    ): "Monthly health check of the operator's own providers; must not spend a group's key on a schedule.",
}

BACKEND_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _called_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _bound_names(fn: ast.AST) -> set[str]:
    """Every name the function takes as an argument or assigns to.

    Nested functions count: the Celery task bodies in ``reminder_tasks`` are
    ``async def _run()`` closures inside a task that took the id, so looking
    only at the immediate signature would exempt most of the sites that matter.
    Handled by walking the whole subtree of the *outermost* function instead.
    """
    names: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for arg in (
                *args.posonlyargs,
                *args.args,
                *args.kwonlyargs,
                *([args.vararg] if args.vararg else []),
                *([args.kwarg] if args.kwarg else []),
            ):
                names.add(arg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def _origin_sites():
    """Yield ``(module, function, lineno, call, scope_names)`` for every resolver call.

    Attributed to the *outermost* enclosing function, which is the unit an
    allowlist entry can name and the unit a reader thinks in.
    """
    for rel in WATCHED:
        path = BACKEND_ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        # Only outermost functions: a nested def is already walked as part of
        # its parent, so visiting it again would double-report every site.
        nested = {
            inner
            for outer in ast.walk(tree)
            if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef))
            for inner in ast.walk(outer)
            if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef))
            and inner is not outer
        }
        for top in ast.walk(tree):
            if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if top in nested:
                continue
            scope = _bound_names(top)
            for node in ast.walk(top):
                if isinstance(node, ast.Call) and _called_name(node) in RESOLVERS:
                    yield rel, top.name, node.lineno, node, scope


def test_the_watched_modules_are_all_present():
    """A rename that moves a resolver out from under the guard should fail here,
    not silently stop checking anything."""
    for rel in WATCHED:
        assert (BACKEND_ROOT / rel).is_file(), f"{rel} has moved — update WATCHED"


def test_there_are_origin_sites_to_check():
    """Guards that assert over an empty set pass forever."""
    assert len(list(_origin_sites())) >= 15


def test_every_campaign_scoped_resolution_names_its_campaign():
    offenders = []
    for rel, fn_name, lineno, node, scope in _origin_sites():
        if (rel, fn_name) in INSTANCE_SCOPED:
            continue
        if not (scope & CAMPAIGN_SCOPE_NAMES):
            continue
        passes_campaign = (
            any(kw.arg == "campaign_id" for kw in node.keywords) or len(node.args) >= 2
        )
        if not passes_campaign:
            offenders.append(f"{rel}:{lineno} in {fn_name}()")

    assert not offenders, (
        "These resolve an AI config with a campaign in scope but do not say "
        "which campaign, so a group that brought its own provider would be "
        "billed to the instance's instead (#128). Pass campaign_id=..., or — if "
        "the call really is about the deployment rather than a campaign — add "
        "it to INSTANCE_SCOPED in this file with the reason:\n  "
        + "\n  ".join(offenders)
    )


@pytest.mark.parametrize("entry", sorted(INSTANCE_SCOPED))
def test_every_allowlisted_site_still_exists(entry):
    """An allowlist that outlives its call sites stops being a record of
    decisions and becomes a place exemptions hide."""
    rel, fn_name = entry
    assert any(
        r == rel and f == fn_name for r, f, _, _, _ in _origin_sites()
    ), f"{rel}:{fn_name}() no longer resolves an AI config — drop it from INSTANCE_SCOPED"
