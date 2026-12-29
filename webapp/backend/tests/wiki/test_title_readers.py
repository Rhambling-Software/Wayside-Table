"""Who reads a wiki page's title raw (#877; lane 8 PR 3, IS-122).

A page can be an unidentified item: it has a ``player_title`` ("A tarnished
silver ring"), and until a GM identifies it nobody but a GM may learn its
``title``. So the stored title is no more public than the stored text
(:mod:`tests.wiki.test_body_readers`): every path that names a page to a
person, a model or Discord goes through ``wiki_audience.title_for`` (one
reader), ``wiki_audience.table_title`` (words written once for everyone: a
bell row, a Discord post, a milestone, a prompt) or their column forms,
``sql_title_for`` and ``sql_table_title``.

This test lists **every** ``.title`` read under ``app/`` by module, function
and the expression read from, and fails on any new one. An AST can't know
what a name holds, so it lists them all: most are a session's, a thread's or
a request's own title, and they are listed so that a new ``entry.title`` in
an unlisted function can't hide among them. A page's title is also counted:
a second ``entry.title`` in a function that already has one is a new read.

Adding a row here is a decision, not a fix for a red test. A raw read of a
page's title belongs only in: the helpers, and a query that hands them their
columns; a comparison, a match or a sort key whose result is never shown; the
writer's side (a save, a restore, a merge, an import); and a route only a GM
can call. Words that can reach anyone else use the helper — and words read by
a mixed audience use the table's name, GMs included.

What this can't see, so a reviewer must: a title read without the attribute
(``row["title"]``, ``**row._mapping``, a schema with ``from_attributes``
validated from a page, SQL in a string); a title already copied somewhere
else and read from there under another name (a reveal's, a milestone's, a
sheet's own name, a loot line's — each is written through a helper, and each
is a row below or was checked by hand in #877); and a page's other names,
its aliases, which ``_lore_response`` and the searches hide for the same
reason.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

#: (module, function, what ``.title`` is read from) → (how many times, why
#: it may). Every one of these is, or carries, a wiki page's title.
PAGE_TITLES = {
    # Facts the session may have changed (#1280): the GMs' alone. The worker
    # sorts the pages and matches and names them to the campaign's own LLM
    # (the types asked about, NPCs to businesses, have no unidentified page),
    # and the GM-only routes name the page the suggestion is for.
    ("services/fact_suggestions.py", "_candidates", "p"): (
        4,
        "checks a linked page is named at all, orders the linked pages, finds "
        "the others the transcript names, and breaks ties between them; the "
        "GMs' pass only (#1342)",
    ),
    ("services/fact_suggestions.py", "_suggest", "entry"): (
        2,
        "the page's name and its mentions, for the campaign's own model",
    ),
    ("services/fact_suggestions.py", "list_pending", "LoreEntry"): (
        1,
        "a sort key; the route is the GMs'",
    ),
    ("services/fact_suggestions.py", "suggestion_out", "entry"): (
        1,
        "the page beside its suggestion; only GM routes build it",
    ),
    # Fill it in (#1328): the "One you have..." menu, a company's place and a
    # save's links read the title column and hand it to ``title_for`` with the
    # row, so the reader gets the name they are allowed to know.
    ("services/fill_service.py", "existing_offers", "LoreEntry"): (
        1,
        "the column, handed to title_for with its row for the viewer",
    ),
    ("services/fill_service.py", "_place", "LoreEntry"): (
        1,
        "the column, handed to title_for with its row for the viewer",
    ),
    ("services/fill_service.py", "_linked", "LoreEntry"): (
        1,
        "the column, handed to title_for with its row for the viewer",
    ),
    # The page a save just made, named in its answer: the writer's own words.
    ("routers/wiki_tools.py", "fill_save", "e"): (
        1,
        "the writer's side: the title the writer just saved, in her own answer",
    ),
    # The Names drawer (#1257): a draw leaves out every page's name, so the
    # GM never gets a name the wiki already holds. Compared, never shown.
    ("services/name_service.py", "excluded_keys", "LoreEntry"): (
        1,
        "a comparison key; the result is never shown and the drawer is the GMs'",
    ),
    # The names-run sweep (#1345): a run counts as used when one of its names
    # became a page. Compared as keys in the worker, never shown or sent.
    (
        "services/generation_result_service.py",
        "delete_unused_names_runs",
        "LoreEntry",
    ): (
        1,
        "a comparison key in the daily sweep; nothing is shown or sent",
    ),
    # The readers themselves.
    ("services/wiki_audience.py", "title_for", "entry"): (1, "the reader"),
    ("services/wiki_audience.py", "table_title", "entry"): (1, "the table's"),
    ("services/wiki_audience.py", "sql_table_title", "LoreEntry"): (
        1,
        "the table's, as a column",
    ),
    ("services/wiki_audience.py", "sql_title_for", "LoreEntry"): (
        1,
        "the reader's, as a column: the true title for a GM only",
    ),
    ("services/discussion_service.py", "title_for", "self"): (
        2,
        "a thread's page: the true title for a GM, else the table's",
    ),
    # A query that hands a reader its columns (title, player_title,
    # identified_at), and the rows it is read from.
    ("services/discussion_service.py", "_load_things", "LoreEntry"): (
        1,
        "selected with player_title for _Page.title_for",
    ),
    ("services/discussion_service.py", "_load_things", "row"): (
        1,
        "kept beside table_title on _Page, which names it per reader",
    ),
    ("services/wiki_links.py", "load_names", "LoreEntry"): (
        1,
        "selected with player_title for NameIndex",
    ),
    ("services/wiki_links.py", "load_names", "row"): (
        1,
        "NameIndex: named by NameIndex.title_for, hidden by hidden_from",
    ),
    ("services/wiki_links.py", "mentioned_in", "LoreEntry"): (
        2,
        "selected for title_for; the ORDER BY is re-sorted by the shown name",
    ),
    ("services/timeline_service.py", "_wiki", "LoreEntry"): (
        1,
        "load_only, with player_title, for title_for",
    ),
    ("services/quest_service.py", "<module>", "LoreEntry"): (
        1,
        "_COLUMNS, with player_title, for title_for in _page",
    ),
    ("services/sheet_service.py", "editable_sheets", "LoreEntry"): (
        1,
        "selected with player_title for title_for",
    ),
    ("services/vocabulary_service.py", "_lore_candidates", "LoreEntry"): (
        1,
        "the transcriber's vocabulary: the WHERE leaves unidentified items out",
    ),
    ("services/foundry_push.py", "_lore_source", "entry"): (
        1,
        "Send to Foundry is the GM's and lands in a GM-only actor: the true "
        "title, never an unidentified item's player title (the route is "
        "require_gm and the page is checked against the campaign)",
    ),
    # Already named for its reader: the title came through a helper, and is
    # carried on a row of another kind.
    ("routers/bot.py", "bot_guild_quests", "q"): (
        1,
        "a BotQuest, named by sql_table_title",
    ),
    ("routers/lore.py", "_quest_page_response", "q"): (
        1,
        "a QuestPage, named by title_for in quest_service._page",
    ),
    ("routers/wiki_tools.py", "get_wiki_recent", "c"): (
        1,
        "a wiki_feed change, named by title_for",
    ),
    ("services/shelf_service.py", "_dispatch_discord", "reveal"): (
        1,
        "a reveal's own title: a card's snapshot or a handout's, both written "
        "with table_title",
    ),
    ("services/foundry_handouts.py", "send_reveal", "reveal"): (
        2,
        "a reveal's own frozen title, as above, into the Foundry journal's name",
    ),
    ("services/foundry_handouts.py", "take_back_reveal", "reveal"): (
        1,
        "a reveal's own frozen title, as above, for the journal it hides",
    ),
    ("services/prep_shelf_archive.py", "_reveals_out", "r"): (
        1,
        "a reveal's own title, as above, into the GM's export file (#830)",
    ),
    # Compared, matched or sorted; the result is never shown.
    ("services/person_rename.py", "_ambiguous_in_campaign", "LoreEntry"): (
        1,
        "compared with a person's old name, to refuse an ambiguous rename (#1377)",
    ),
    ("services/pronoun_context.py", "_former", "LoreEntry"): (
        1,
        "selected beside the table's title only to compare the two (#1377)",
    ),
    ("services/pronoun_context.py", "_former", "row"): (
        1,
        "compared with the table's title to leave out an unidentified item",
    ),
    ("services/lore_service.py", "list_lore_entries", "entry"): (
        1,
        "compared with title_for's answer, to know the name is hidden",
    ),
    ("routers/bot.py", "ask_lore_context", "LoreEntry"): (
        1,
        "an ORDER BY under a LIMIT; each page is named by table_title",
    ),
    ("services/campaign_character_service.py", "_page_to_adopt", "LoreEntry"): (
        1,
        "finds a character's own page by name, to link it",
    ),
    ("services/campaign_service.py", "assign_unlinked_member", "entry"): (
        1,
        "an equality check against an imported character's name",
    ),
    ("services/lore_service.py", "_entry_name_keys", "entry"): (
        1,
        "matches a proposal to the page it is about by its own name; the "
        "table's name for an unidentified item is added beside it "
        "(_entry_table_key), and the match is never shown",
    ),
    ("services/lore_service.py", "title_to_write", "target"): (
        2,
        "an approved proposal keeps its page's own title where the proposal "
        "is named by the players' name for it: a GM's approval, and the "
        "title is the one the page already has",
    ),
    ("services/world_calendar_service.py", "collect_uses", "LoreEntry"): (
        1,
        "load_only: the page that uses a date, named in the C6 refusal list",
    ),
    ("services/world_calendar_service.py", "collect_uses", "entry"): (
        2,
        "names the page that uses a date, for the C6 refusal list: shown to "
        "GMs only (the calendar's routes are GM routes)",
    ),
    ("services/prep_service.py", "_wiki_names", "LoreEntry"): (
        1,
        "the GM's plan: a name to a page id",
    ),
    ("services/prep_service.py", "_wiki_names", "entry"): (
        1,
        "the GM's plan: a name to a page id",
    ),
    ("services/vocabulary_service.py", "campaign_person_names", "LoreEntry"): (
        1,
        "the names the hallucination filter leaves alone: never sent to the "
        "transcriber, never logged (a count is)",
    ),
    ("services/wiki_links.py", "title_clash", "LoreEntry"): (
        1,
        "a name clash: an unidentified item is never one for a player",
    ),
    ("services/wiki_links.py", "title_clash", "row"): (
        1,
        "a name clash: an unidentified item is never one for a player",
    ),
    ("routers/lore_common.py", "_settle_name", "other"): (
        4,
        "title_clash's page: a GM's, or one that isn't unidentified",
    ),
    ("routers/lore_common.py", "_settle_name", "taken"): (
        1,
        "title_clash's page: a GM's, or one that isn't unidentified",
    ),
    # The writer's side: the stored title is kept, moved or written back.
    ("routers/lore.py", "update_lore_entry", "entry"): (
        7,
        "a save: a player can't send a title for an unidentified item (#912), "
        "and a suggestion's draft is the GMs'",
    ),
    ("services/lore_service.py", "update_lore_entry", "entry"): (
        6,
        "the version snapshot, and the old title kept as an alias or a former "
        "name, matched exactly against the names already kept (#1377)",
    ),
    ("services/lore_service.py", "restore_lore_version", "version"): (
        1,
        "a GM's restore (a player's moves only the text)",
    ),
    ("services/lore_service.py", "approve_lore_proposal", "entry"): (
        1,
        "a proposal's own title, written to its page on a GM's approval",
    ),
    ("services/lore_service.py", "_prepare_lore_proposals", "target"): (
        1,
        "a proposal takes its page's title: proposals are the GMs' only",
    ),
    ("services/wiki_merge.py", "merge_blocker", "source"): (
        1,
        "names the page to a GM who can't merge it yet",
    ),
    ("services/wiki_merge.py", "merge_blocker", "target"): (
        1,
        "names the page to a GM who can't merge it yet",
    ),
    ("services/wiki_merge.py", "merge_pages", "source"): (
        3,
        "a GM's merge: the old title becomes an alias",
    ),
    ("services/wiki_merge.py", "merge_pages", "target"): (
        3,
        "a GM's merge: the old title becomes an alias",
    ),
    ("services/import_service.py", "import_campaign", "entry"): (
        1,
        "an import, into a new campaign whose only member is its GM",
    ),
    ("services/draft_service.py", "_drop_unchanged", "version"): (
        1,
        "a comparison, never shown: whether the draft only copied this title",
    ),
    ("services/draft_service.py", "start_rephrase_draft", "entry"): (
        1,
        "a GM's draft (require_gm): the title an approval writes back",
    ),
    ("services/draft_service.py", "start_expand_backstory_draft", "entry"): (
        1,
        "a GM's draft (require_gm): the title an approval writes back",
    ),
    ("services/draft_service.py", "start_promote_draft", "entry"): (
        1,
        "a GM's draft (require_gm): the title an approval writes back",
    ),
    ("services/draft_service.py", "start_generate_statblock_draft", "entry"): (
        1,
        "a GM's draft (require_gm): the title an approval writes back",
    ),
    ("services/draft_service.py", "start_convert_stats_draft", "entry"): (
        1,
        "a GM's draft (require_gm): the title an approval writes back",
    ),
    ("services/draft_service.py", "start_merge_draft", "proposal"): (
        1,
        "a proposal's own title, passed to title_to_write, which keeps the "
        "page's title where it is the players' name for it",
    ),
    ("services/draft_service.py", "start_append_draft", "entry"): (
        1,
        "a GM's draft (require_gm): the title an approval writes back",
    ),
    # A GM's own: the route is require_gm, or the reader is checked first.
    ("routers/session_review.py", "search_event_people", "LoreEntry"): (
        3,
        "the Reword picker (get_session_for_gm): table-audience NPC pages only",
    ),
    ("services/wiki_history.py", "version_title", "version"): (
        3,
        "History: an old title, for a GM or when it is a name the reader can "
        "see; else title_for",
    ),
    ("routers/campaign_members.py", "list_unlinked_members", "assignment.lore_entry"): (
        1,
        "require_gm",
    ),
    ("routers/campaign_members.py", "list_unlinked_members", "owner.lore_entry"): (
        1,
        "require_gm (a sort key)",
    ),
    ("routers/wiki_tools.py", "list_lore_suggestions", "entry"): (1, "require_gm"),
    ("routers/lore.py", "list_lore_trash", "e"): (1, "require_gm"),
    ("routers/lore_drafts.py", "list_convert_stats_queue", "LoreEntry"): (
        1,
        "require_gm",
    ),
    ("routers/lore_drafts.py", "list_convert_stats_queue", "e"): (1, "require_gm"),
    ("routers/campaign_export.py", "build_campaign_export", "LoreEntry"): (
        1,
        "the GM's export (player_title travels beside it)",
    ),
    ("routers/campaign_export.py", "build_campaign_export", "e"): (
        1,
        "the GM's export (player_title travels beside it)",
    ),
    # ``_write_export_entries`` is the part of ``build_campaign_export`` that writes
    # the zip's files, on a thread (#991 part 2): the same reads, the same route.
    ("routers/campaign_export.py", "_write_export_entries", "entry"): (
        2,
        "the GM's export",
    ),
    # The setup dialog's list of pages (#125): GM only (`require_gm`), the true
    # titles, as the GM's own export has them.
    ("services/setup_archive.py", "page_picks", "LoreEntry"): (
        1,
        "the GM's setup dialog (require_gm)",
    ),
    ("services/setup_archive.py", "page_picks", "entry"): (
        1,
        "the GM's setup dialog (require_gm)",
    ),
    ("services/quest_archive.py", "export_quests", "LoreEntry"): (
        1,
        "the GM's export (require_gm): a quest's live giver, selected to be "
        "named in the quest's own Markdown file (#991)",
    ),
    ("services/quest_archive.py", "export_quests", "row"): (
        1,
        "the GM's export, as above: the giver's name in the quest's file",
    ),
    ("services/sheet_archive.py", "import_sheets", "entry"): (
        2,
        "an import's own answer to the person who ran it, the new campaign's "
        "GM: which page's sheet was left out, or could not be read (#991)",
    ),
    ("services/lore_service.py", "list_bot_proposals", "LoreEntry"): (
        1,
        "proposals are the GMs' only",
    ),
    ("services/generation_service.py", "lore_context", "entry"): (
        1,
        "the GM's Prep: a GM reads every page by its own name",
    ),
    ("services/quest_service.py", "gm_open_quests_context", "entry"): (
        1,
        "the GM's Prep",
    ),
    ("services/planning_service.py", "planning_view", "entry"): (
        1,
        "the GM's own Planning page (require_gm)",
    ),
    # The Files pages (#1181): the GM reads every page by its own name.
    ("services/stored_files.py", "gather", "entry"): (
        3,
        "the Files page is GM-only (require_gm): a GM reads every page",
    ),
    ("services/stored_files.py", "resolve", "entry"): (
        2,
        "the Files page is GM-only (require_gm); an admin's open is audited",
    ),
    ("services/stored_files.py", "_used_on", "entry"): (
        1,
        "the Files page is GM-only (require_gm)",
    ),
    ("services/stored_files.py", "_references", "page"): (
        1,
        "the Files page is GM-only (require_gm)",
    ),
    ("services/stored_files.py", "excerpts", "page"): (
        1,
        "the Files page is GM-only (require_gm)",
    ),
    ("routers/wiki_tools.py", "bring_wiki_pictures_in", "done.page"): (
        1,
        "Bring it in (#1181) is GM-only (require_gm)",
    ),
    ("services/wiki_health.py", "_page_out", "entry"): (1, "Wiki health is GM-only"),
    ("services/wiki_health.py", "_unlinked_mentions", "target"): (
        1,
        "Wiki health is GM-only: pairs whose title no link can name are left out",
    ),
    ("services/wiki_health.py", "link_mention", "target"): (
        1,
        "Link it (D301) is GM-only (require_gm): the link is written with the page's own title",
    ),
    ("services/wiki_health.py", "_link_text", "target"): (
        1,
        "Link it (D301) is GM-only (require_gm): the link is written with the page's own title",
    ),
    ("routers/wiki_tools.py", "link_wiki_mention", "done.mentioner"): (
        1,
        "Link it (D301) is GM-only (require_gm): the link is written with the page's own title",
    ),
    ("routers/wiki_tools.py", "link_wiki_mention", "done.target"): (
        1,
        "Link it (D301) is GM-only (require_gm): the link is written with the page's own title",
    ),
    ("services/wiki_health.py", "_live_pages", "LoreEntry"): (
        1,
        "Wiki health is GM-only",
    ),
    ("services/wiki_health.py", "_unlinked_mentions", "p"): (
        1,
        "Wiki health is GM-only",
    ),
    ("services/wiki_health.py", "_possible_duplicates", "a"): (
        1,
        "Wiki health is GM-only",
    ),
    ("services/wiki_health.py", "_possible_duplicates", "b"): (
        1,
        "Wiki health is GM-only",
    ),
    # The audit log, which only an instance admin reads (require_admin).
    ("routers/lore.py", "delete_lore_entry", "entry"): (1, "the audit log"),
    ("routers/lore.py", "restore_lore_entry", "entry"): (1, "the audit log"),
    ("routers/lore.py", "restore_lore_version", "entry"): (1, "the audit log"),
    ("tasks/cleanup_tasks.py", "_purge_trashed_lore_entries_async", "e"): (
        1,
        "the audit log: the only record a purged page existed",
    ),
}

#: ``.title`` reads that are not a wiki page's title: a session's, a
#: thread's, a milestone's, an arc's, a card's, a section heading's, a
#: request's own field, or ``str.title()``.
NOT_A_PAGE = {
    # The add-on's own words, not a wiki page (#1145).
    ("routers/addon.py", "_shown", "notice"),
    # Printing a handout (#1554): a reveal's frozen title (table_title when
    # shown), and the session's own.
    ("routers/handout_print.py", "print_handouts", "r"),
    ("routers/handout_print.py", "print_handouts", "session"),
    # The shared screen (#1552): a reveal's frozen title (written through
    # table_title when it was shown) and the session's own title.
    ("routers/screens.py", "screen_me", "reveal"),
    ("routers/screens.py", "screen_me", "session"),
    ("services/session_label.py", "display_title", "getattr(session)"),
    # A session's own title, for the bot's embed title (#1184).
    ("services/bot_post_facts.py", "session_facts", "getattr(session)"),
    # The journal builder's own field: the service fills it from table_title,
    # so it is the party's name for an unidentified item (#13, D362).
    ("services/foundry_journal.py", "journal", "source"),
    # The weekly digest's line: a session's display_title, never a page's (#11).
    ("services/digest_service.py", "line", "item"),
    ("reference/adapters/fivetools.py", "_size_label", "code"),
    ("reference/adapters/foundry.py", "_enricher_text", "statistic.replace('-', ' ')"),
    ("reference/adapters/foundry_maps/dnd5e.py", "_creature_type", "value"),
    ("reference/adapters/foundry_maps/dnd5e.py", "_proficient_skills", "key"),
    (
        "reference/adapters/foundry_maps/pf2e.py",
        "_languages_text",
        "value.replace('-', ' ')",
    ),
    (
        "reference/adapters/foundry_maps/pf2e.py",
        "_skills_text",
        "key.replace('-', ' ')",
    ),
    ("reference/adapters/open5e.py", "_bonus_line", "key.replace('_', ' ')"),
    ("reference/adapters/orcbrew.py", "_record", "_titled(entity_id) or entity_id"),
    ("routers/bot.py", "bot_ask_question", "s"),
    ("routers/bot.py", "bot_guild_recordable_sessions", "s"),
    ("routers/bot.py", "bot_guild_session_history", "s"),
    ("routers/bot.py", "bot_guild_session_list", "s"),
    ("routers/lore_common.py", "_lore_response", "s"),  # a section's heading
    ("routers/lore_common.py", "_normalise_timeline_events", "event"),
    ("routers/campaigns.py", "_preview_session", "session"),
    ("routers/lore_common.py", "_settle_name", "choice"),  # the writer's own words
    # A version already cut for its reader (``_cut``: title_for, version_title).
    ("routers/lore_history.py", "_look", "cut"),
    ("routers/lore_history.py", "_compare", "a"),
    ("routers/lore_history.py", "_compare", "b"),
    ("routers/lore_history.py", "read_page_version", "cut"),
    # ``_History.title``, which is title_for.
    ("routers/lore_history.py", "list_page_history", "history"),
    ("routers/lore_history.py", "compare_page_versions", "history"),
    ("routers/campaign_story.py", "create_arc", "data"),
    ("routers/lore.py", "create_lore_entry", "data"),  # the request's
    # Fill it in (#1328): a draft's own title, in the engine's dataclasses and
    # the save's request, and the editor's title sent as roll context.
    ("fill/engine.py", "roll_company", "p"),
    ("fill/engine.py", "roll_company", "page"),
    ("fill/engine.py", "roll_company", "pages[0]"),
    ("fill/engine.py", "roll_company", "settlement"),
    ("fill/engine.py", "to_wire", "self"),
    ("services/fill_service.py", "roll", "data.context"),
    ("services/fill_service.py", "save", "d"),
    ("services/fill_service.py", "save", "p"),
    ("routers/campaign_story.py", "create_milestone", "data"),
    ("routers/lore.py", "create_quest_page", "data"),  # the request's
    ("routers/campaign_export.py", "build_campaign_export", "m"),
    ("routers/campaign_export.py", "build_campaign_export", "s"),
    ("routers/campaign_export.py", "_write_export_entries", "m"),
    ("routers/campaign_export.py", "_write_export_entries", "s"),
    ("routers/campaign_export.py", "_write_export_entries", "sessions[idx]"),
    ("routers/campaigns.py", "get_campaign_live", "session"),
    ("routers/lore_files.py", "list_my_handouts", "getattr(s)"),  # a session
    ("routers/lore.py", "get_lore_entry", "s"),  # a session
    ("routers/lore.py", "get_lore_section", "found[0]"),  # a heading
    ("routers/campaign_story.py", "list_campaign_quotes", "sess"),  # a session (#1191)
    ("routers/campaigns.py", "search_session_memory", "Session"),
    ("routers/campaigns.py", "search_session_memory", "row"),
    ("routers/campaign_story.py", "update_arc", "data"),
    ("routers/content_packs.py", "make_reference_entry_ours", "body"),  # the request's
    ("routers/search.py", "_sessions", "Session"),
    ("routers/search.py", "_sessions", "session"),
    ("routers/session_review.py", "put_back_summary_version", "session"),
    ("routers/session_review.py", "put_back_transcript_version", "session"),
    ("routers/sessions.py", "download_ics", "session"),
    ("routers/sessions.py", "recompose_summary", "session"),
    ("routers/sessions.py", "restore_previous_summary", "session"),
    ("routers/sessions.py", "unapprove_session_content", "session"),
    ("routers/sessions.py", "uncancel_session", "session"),
    ("routers/sessions.py", "uncomplete_session", "session"),
    ("routers/sheets.py", "make_a_block", "payload"),  # the request's
    ("schemas/prep.py", "_require_source", "self"),
    ("schemas/shelf.py", "_require_source", "self"),
    ("services/attention_service.py", "_sort_key", "item"),
    ("services/attention_service.py", "get_attention_items", "Session"),
    ("services/campaign_service.py", "list_user_campaigns", "prep[campaign.id]"),
    ("services/capability_service.py", "as_dict", "self"),
    ("services/discussion_archive.py", "export_threads", "thread"),
    ("services/prep_shelf_archive.py", "export_sections", "a"),
    ("services/discussion_service.py", "_about_view", "s"),
    ("services/discussion_service.py", "_load_things", "Session"),
    ("services/discussion_service.py", "_summary", "thread"),
    ("services/discussion_service.py", "create_thread", "payload"),
    ("services/discussion_service.py", "make_canon", "payload"),
    ("services/discussion_service.py", "open_thread_titles", "T"),
    ("services/discussion_service.py", "open_thread_titles", "row"),
    ("services/discussion_service.py", "texts_naming", "DiscussionThread"),
    ("services/discussion_service.py", "update_thread", "payload"),
    ("services/discussion_telling.py", "_line", "thread"),
    ("services/discussion_telling.py", "needs_you", "T"),
    ("services/discussion_telling.py", "needs_you", "row"),
    ("services/generation_service.py", "_series_prev_session_context", "prev"),
    ("services/generation_service.py", "_session_prep_notes_context", "session"),
    ("services/generation_service.py", "arcs_context", "arc"),
    ("services/home_service.py", "_this_week_for", "session"),
    ("services/home_service.py", "get_home", "played"),
    ("services/lore_service.py", "generate_session_lore_proposals", "session"),
    ("services/notification_service.py", "_sentence", "session"),
    ("services/notification_service.py", "_subject", "session"),
    ("services/planning_service.py", "planning_view", "a"),
    ("services/planning_service.py", "planning_view", "s"),
    ("services/prep_service.py", "_session_view", "session"),
    ("services/prep_service.py", "insert_item", "payload"),
    ("services/recording_presence.py", "describe_other", "Session"),
    ("services/safety_service.py", "waiting", "Session"),
    ("services/series_service.py", "list_series_sessions", "session"),
    ("services/series_service.py", "update_series", "s"),
    ("services/session_feedback_service.py", "get_prompts", "Session"),
    ("services/session_note_service.py", "get_campaign_notes", "session"),
    ("services/session_service.py", "_session_name", "session"),
    ("services/session_service.py", "build_session_response", "session"),
    ("services/session_service.py", "create_session", "data"),
    ("services/session_service.py", "ripple_preview", "m.session"),
    ("services/session_service.py", "ripple_preview", "s"),
    ("services/sheet_levelup.py", "_label_of", "key.replace('_', ' ')"),
    # The milestone just written, named with table_title.
    ("services/sheet_levelup.py", "_milestone", "row"),
    ("services/sheet_levelup.py", "_milestone", "had"),
    # Only its last words are read: whether it is still "… reached level 4".
    ("services/sheet_levelup.py", "drop_milestones_above", "row"),
    ("services/sheet_levelup.py", "_milestone", "session"),
    (
        "services/sheet_rest.py",
        "_condition_name",
        "slug.replace('_', ' ').replace('-', ' ')",
    ),
    ("services/sheet_service.py", "_prose", "section"),  # a heading
    (
        "services/shelf_service.py",
        "_generation_snapshot_fields",
        "(tool_id or 'generation').replace('_', ' ')",
    ),
    ("services/shelf_service.py", "_campaign_sessions", "Session"),
    ("services/shelf_service.py", "_recap", "previous"),
    ("services/shelf_service.py", "_session_label", "session"),
    ("services/shelf_service.py", "_session_ref", "session"),
    ("services/shelf_service.py", "add_card", "payload"),  # the GM's own words
    ("services/shelf_service.py", "update_card", "payload"),  # the GM's own words
    ("services/this_week_service.py", "get_this_week", "played"),
    ("services/this_week_service.py", "get_this_week", "session"),
    # A played one-shot's sessions (#1529): session titles, not pages.
    ("services/this_week_service.py", "_one_shot", "x"),
    ("services/timeline_service.py", "_milestones", "m"),
    ("services/timeline_service.py", "_sessions", "Session"),
    ("services/timeline_service.py", "_sessions", "s"),
    ("services/usage_service.py", "_load_rows", "Session"),
    # A session's title for an infobox's First met / Last seen (#1279).
    ("services/wiki_facts.py", "_session_value", "session"),
    # A session's title beside a fact suggestion (#1280).
    ("services/fact_suggestions.py", "_session_part", "session"),
    # A link as written in a page's text: the name typed, not a page's title.
    ("services/wiki_links.py", "index_page", "link"),
    ("services/wiki_links.py", "links_for", "link"),
    # A parsed link's target as the text wrote it, not a page's title (#1135).
    ("services/wiki_links.py", "visible_links", "link"),
    ("services/shelf_service.py", "_attach_links", "link"),
    ("services/wiki_links.py", "references_for", "Session"),
}

#: What a page is usually called in this codebase. A read from one of these
#: is never "not a page" without a second look.
PAGE_NAMES = {"LoreEntry", "LoreEntryVersion", "entry", "ctx.entry", "lore_entry"}


def _is_getattr_title(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == "title"
    )


def _title_reads() -> Counter:
    """Every ``x.title`` read (and ``getattr(x, "title")``, as
    ``"getattr(x)"``) under ``app/``, counted by module, function and ``x``."""
    found: Counter = Counter()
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
                    and child.attr == "title"
                    and isinstance(child.ctx, ast.Load)
                ):
                    found[(rel, name, ast.unparse(child.value))] += 1
                elif _is_getattr_title(child):
                    base = ast.unparse(child.args[0])
                    found[(rel, name, f"getattr({base})")] += 1
                walk(child, name)

        walk(tree, "<module>")
    return found


def test_every_read_of_a_title_is_listed():
    unlisted = set(_title_reads()) - set(PAGE_TITLES) - NOT_A_PAGE
    assert not unlisted, (
        "A new .title read. If it is a wiki page's title, read it through "
        "wiki_audience.title_for / table_title instead (see this module's "
        f"docstring): {sorted(unlisted)}"
    )


def test_no_function_reads_a_pages_title_more_often_than_listed():
    """A second ``entry.title`` beside a listed one is a new read: the
    reason given for the first doesn't cover it."""
    reads = _title_reads()
    changed = {
        key: (reads[key], count)
        for key, (count, _why) in PAGE_TITLES.items()
        if key in reads and reads[key] != count
    }
    assert not changed, (
        "The number of page-title reads here has changed (found, listed). "
        "Check each one against this module's docstring, then update the "
        f"count: {changed}"
    )


def test_the_lists_are_current():
    """A row for a read that has gone is a row nobody is checking."""
    reads = set(_title_reads())
    assert set(PAGE_TITLES) <= reads, sorted(set(PAGE_TITLES) - reads)
    assert NOT_A_PAGE <= reads, sorted(NOT_A_PAGE - reads)
    assert not set(PAGE_TITLES) & NOT_A_PAGE


def test_nothing_called_a_page_is_listed_as_not_one():
    """The second list is for sessions, threads and requests. A read from
    ``entry`` or the model itself always gives its reason."""
    assert not {key for key in NOT_A_PAGE if key[2] in PAGE_NAMES}


def test_every_reason_is_given():
    assert all(why.strip() and count > 0 for count, why in PAGE_TITLES.values())


def test_no_prompt_module_reads_a_title_raw_but_the_listed():
    """The modules that build prompts (lane 7's list) name a page through
    the helpers; what is left is the GM's own Prep, matching, and the
    writer's side."""
    from tests.test_discussions_no_ai import AI_MODULES

    raw = {(m, f) for (m, f, _base) in PAGE_TITLES if m in AI_MODULES}
    assert raw <= {
        ("services/generation_service.py", "lore_context"),
        ("services/quest_service.py", "gm_open_quests_context"),
        ("services/quest_service.py", "<module>"),
        ("services/vocabulary_service.py", "_lore_candidates"),
        ("services/vocabulary_service.py", "campaign_person_names"),
        ("services/lore_service.py", "_entry_name_keys"),
        ("services/lore_service.py", "title_to_write"),
        ("services/lore_service.py", "_prepare_lore_proposals"),
        ("services/lore_service.py", "approve_lore_proposal"),
        ("services/lore_service.py", "list_bot_proposals"),
        ("services/lore_service.py", "list_lore_entries"),
        ("services/lore_service.py", "update_lore_entry"),
        ("services/lore_service.py", "restore_lore_version"),
    }, raw
