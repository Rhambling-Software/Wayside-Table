"""Who reads a wiki page's stored text raw (lane 8 PR 1, #734, headline 2).

Since lane 8 a page's text holds its secrets as blocks (``:::gm``, ``:::for``,
``:::party``), so the stored ``body`` is no longer public: every path that
hands a page's text — or anything made from it — to a person, a model or
Discord must go through ``wiki_text.render_for`` (or ``wiki_audience``'s
``render``/``table_text``, or ``wiki_text.table_view``).

This test lists **every** ``.body`` read under ``app/`` by module, function
and the expression read from, and fails on any new one. Most are not pages at
all (a discussion post, a request, the storyline); they are listed so that a
new ``entry.body`` in an unlisted function can't hide among them.

Adding a row here is a decision, not a fix for a red test. A raw read of a
page's text belongs only in: the renderer and the audience module; the
writer's side (a save, a restore, a merge, which rewrite the stored text as a
whole); the GM's own export and Prep context; and comparisons whose result is
never shown (a proposal's de-duplication).
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

#: (module, function, what ``.body`` is read from) → why it may.
PAGE_TEXT_RAW = {
    ("services/wiki_summary.py", "_text_lost", "inspect(entry).attrs"): (
        "the two versions' table views, compared to drop a stale summary"
    ),
    # The renderer itself, and the page-audience module around it.
    ("services/wiki_audience.py", "render", "entry"): "the renderer",
    ("services/wiki_audience.py", "table_text", "entry"): "the table's view",
    ("services/wiki_audience.py", "gm_text", "entry"): "the :::gm blocks only",
    ("routers/campaigns.py", "_legacy_view", "entry"): "rendered for the reader",
    ("routers/campaigns.py", "list_lore_versions", "v"): "rendered for the reader",
    ("routers/campaigns.py", "list_lore_versions", "entry"): (
        "rendered for the reader, to compare against the newest version"
    ),
    ("services/draft_service.py", "_table_view", "entry"): "the table's view",
    ("routers/campaigns.py", "get_lore_section", "entry"): "rendered for the reader",
    ("services/wiki_feed.py", "list_recent", "entry"): "rendered for the reader",
    ("services/wiki_feed.py", "list_recent", "version"): "rendered for the reader",
    ("services/shelf_service.py", "_lore_snapshot", "entry"): "the table's view",
    ("services/lore_service.py", "enqueue_lore_entry_summary", "entry"): (
        "the table's view, to decide there is anything to summarise"
    ),
    ("tasks/reminder_tasks.py", "_generate_lore_entry_summary_async", "entry"): (
        "the table's view"
    ),
    ("tasks/reminder_tasks.py", "run_lore_entry_draft_generation", "entry"): (
        "the table's view, for the model"
    ),
    # The writer's side: the stored text is merged or rewritten whole.
    ("routers/campaigns.py", "update_lore_entry", "entry"): "merge_edit",
    ("services/lore_service.py", "update_lore_entry", "entry"): (
        "the version snapshot, and the old page's notes boxes"
    ),
    ("services/lore_service.py", "restore_lore_version", "version"): "a restore",
    ("routers/campaigns.py", "restore_lore_version", "version"): (
        "merge_edit (a player's own restore, headline 3)"
    ),
    ("routers/campaigns.py", "restore_lore_version", "entry"): "merge_edit",
    ("services/lore_service.py", "approve_lore_proposal", "target"): (
        "merge_edit (the model gets the table's view)"
    ),
    ("services/draft_service.py", "approve_draft", "target"): "merge_edit",
    ("services/draft_service.py", "_accept_suggestion", "target"): (
        "merge_edit, as the player who suggested it (lane 8 PR 2a)"
    ),
    # The records of a page's links and footnotes (lane 8 PR 2a): written
    # from the stored text, each with its block, which is resolved per
    # reader when read (wiki_text.blocks_visible).
    ("services/wiki_links.py", "index_page", "entry"): "records links, with blocks",
    ("services/wiki_links.py", "rename_character_in_blocks", "entry"): (
        "rewrites the :::for lines that name a renamed character"
    ),
    ("services/wiki_links.py", "rename_party_in_blocks", "entry"): (
        "rewrites the :::party lines that name a renamed party (lane 8 PR 3)"
    ),
    ("routers/campaigns.py", "_rewrite_links_to", "page"): (
        "IS-037: a link's name rewritten in place, blocks and all"
    ),
    ("services/discussion_service.py", "make_canon", "entry"): (
        "merge_edit (the section is added to the table's view)"
    ),
    ("services/shelf_service.py", "end_pin", "entry"): "appends to the GM block",
    ("services/shelf_service.py", "harvest_notes_on_complete", "entry"): (
        "appends to the GM block"
    ),
    # The GM's own: an export, and Prep's context (#687 lane 6).
    ("routers/campaigns.py", "build_campaign_export", "e"): "the GM's export",
    # ``_write_export_entries`` is the part of ``build_campaign_export`` that writes
    # the zip's files, on a thread (#991 part 2): the same reads, the same route.
    ("routers/campaigns.py", "_write_export_entries", "entry"): "the GM's export",
    ("services/generation_service.py", "lore_context", "entry"): (
        "the GM's Prep: a GM reads every block"
    ),
    ("services/quest_service.py", "gm_open_quests_context", "entry"): (
        "the GM's Prep: a GM reads every block (lane 8 PR 4)"
    ),
    ("services/wiki_health.py", "_unlinked_mentions", "mentioner"): (
        "Wiki health is GM-only: a GM reads every block"
    ),
    ("services/wiki_health.py", "link_mention", "mentioner"): (
        "Wiki health's Link it (D301, require_gm): a GM editing the page, like "
        "the editor; the stored text is edited whole, one span replaced"
    ),
    ("services/wiki_health.py", "_outside_picture_pages", "page"): (
        "Wiki health is GM-only: the pictures a page's text links, found in "
        "the stored text (#1181)"
    ),
    ("services/wiki_health.py", "bring_pictures_in", "page"): (
        "Wiki health's Bring it in (#1181, require_gm): a GM editing the page, "
        "like Link it; the stored text is edited whole, addresses replaced"
    ),
    ("services/stored_files.py", "_references", "page"): (
        "the Files page (#1181, require_gm): finds which stored files a page's "
        "text points at, to say whether one is still used; the text is not shown"
    ),
    ("services/stored_files.py", "excerpts", "page"): (
        "the Files page (#1181, require_gm): the lines that point at a file "
        "about to be removed, for the GM who would break them"
    ),
    ("services/planning_service.py", "planning_view", "entry"): (
        "the GM's own Planning page (require_gm): the top ':::gm' block is "
        "the old notes box (lane 8 PR 4)"
    ),
    # A comparison whose result is never shown.
    ("services/lore_service.py", "_prepare_lore_proposals", "target"): (
        "de-duplication: a proposal repeating a GM block is dropped, not shown"
    ),
}

#: ``.body`` reads that are not a wiki page's text.
NOT_A_PAGE = {
    ("routers/bot.py", "bot_recording_started", "refusal"),
    ("routers/sessions.py", "session_record_start", "refusal"),
    ("routers/campaigns.py", "_lore_response", "split"),
    ("routers/campaigns.py", "list_lore_versions", "split"),
    ("routers/campaigns.py", "update_lore_entry", "split"),
    ("routers/campaigns.py", "create_lore_entry", "data"),
    # Fill it in (#1328): a draft's own text (the engine's dataclass and the
    # save's request), never a stored page's.
    ("fill/engine.py", "to_wire", "self"),
    ("services/fill_service.py", "save", "d"),
    ("services/fill_service.py", "save", "p"),
    ("routers/campaigns.py", "build_campaign_export", "storyline"),
    ("routers/campaigns.py", "patch_storyline", "body"),
    # The campaign's storyline, read to find the pages its links name (#1135).
    ("routers/campaigns.py", "get_storyline", "storyline"),
    ("routers/campaigns.py", "patch_storyline", "storyline"),
    ("routers/discussions.py", "edit_discussion_post", "payload"),
    ("services/discussion_archive.py", "export_threads", "p"),
    ("services/discussion_service.py", "_post_view", "post"),
    ("services/discussion_service.py", "create_thread", "payload"),
    ("services/discussion_service.py", "make_canon", "post"),
    ("services/discussion_service.py", "reply", "payload"),
    ("services/lore_service.py", "approve_lore_proposal", "entry"),  # a proposal
    ("services/wiki_text.py", "append_gm_note", "split"),
    ("services/wiki_text.py", "replace_legacy", "split"),
    (
        "tasks/reminder_tasks.py",
        "_generate_session_title_suggestions_async",
        "storyline",
    ),
    ("tasks/reminder_tasks.py", "_not_in_the_story", "storyline"),
    ("tasks/reminder_tasks.py", "_update_campaign_storyline_async", "storyline"),
    ("tasks/reminder_tasks.py", "run_lore_entry_draft_generation", "proposal"),
    # A personal note's own body (IS-105), not a wiki page's.
    ("routers/campaigns.py", "_note_out", "note"),
    # A person's own note on a page, moved with the page when two are merged.
    ("services/wiki_merge.py", "merge_pages", "note"),
    ("services/wiki_merge.py", "merge_pages", "ours"),
    ("routers/campaigns.py", "set_lore_personal_note", "data"),
}


def _body_reads() -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = str(path.relative_to(APP)).replace("\\", "/")

        def walk(node, function):
            for child in ast.iter_child_nodes(node):
                name = function
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = child.name
                if (
                    isinstance(child, ast.Attribute)
                    and child.attr == "body"
                    and isinstance(child.ctx, ast.Load)
                ):
                    found.add((rel, name, ast.unparse(child.value)))
                walk(child, name)

        walk(tree, "<module>")
    return found


def test_every_read_of_a_body_is_listed():
    unlisted = _body_reads() - set(PAGE_TEXT_RAW) - NOT_A_PAGE
    assert not unlisted, (
        "A new .body read. If it is a wiki page's text, read it through "
        "wiki_text.render_for / wiki_audience instead (see this module's "
        f"docstring): {sorted(unlisted)}"
    )


def test_nothing_queries_the_stored_text_in_sql():
    """``LoreEntry.body`` in a query (a filter, a search) would match words
    in a block the reader can't see."""
    reads = _body_reads()
    assert not {r for r in reads if r[2] in ("LoreEntry", "LoreEntryVersion")}


def test_the_lists_are_current():
    """A row for a read that has gone is a row nobody is checking."""
    reads = _body_reads()
    assert set(PAGE_TEXT_RAW) <= reads, sorted(set(PAGE_TEXT_RAW) - reads)
    assert NOT_A_PAGE <= reads, sorted(NOT_A_PAGE - reads)


def test_no_prompt_module_reads_a_page_raw_but_the_gms_prep():
    """The modules that build prompts (lane 7's list) read a page only
    through the renderer; the GM's own Prep is the one exception."""
    from tests.test_discussions_no_ai import AI_MODULES

    raw = {(m, f) for (m, f, _base) in PAGE_TEXT_RAW if m in AI_MODULES}
    assert raw <= {
        ("services/generation_service.py", "lore_context"),
        ("services/lore_service.py", "_prepare_lore_proposals"),
        ("services/lore_service.py", "approve_lore_proposal"),
        ("services/lore_service.py", "enqueue_lore_entry_summary"),
        ("services/lore_service.py", "update_lore_entry"),
        ("services/lore_service.py", "restore_lore_version"),
        ("services/quest_service.py", "gm_open_quests_context"),
    }, raw
