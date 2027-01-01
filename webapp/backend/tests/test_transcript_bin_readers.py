"""Who reads a session's stored transcript raw (#680).

A transcript in the bin is still stored — in ``sessions.transcript`` and in
``transcript_segments`` — so that a restore is whole. That only works as a bin
if nothing reads the stored words while it is there: every path that serves a
transcript, searches it, cites it or sends it to a model must go through
``app.retention.readable_transcript`` (or filter on
``Session.transcript_trashed_at``), and a new reader that forgets is a
transcript the GM was told is in the bin turning up in a search or a prompt.

So this lists **every** ``.transcript`` read and every use of
``TranscriptSegment`` under ``app/``, by module and function, and fails on any
new one — the shape of ``tests/wiki/test_title_readers.py``. An AST cannot know
what a name holds, so it lists them all: a recording test's transcript and a
request body's are here too, so a new ``session.transcript`` in an unlisted
function cannot hide among them.

Adding a row is a decision, not a fix for a red test. A raw read belongs only
in: the bin's own helpers; the sweep that bins and destroys; a member erase,
which must reach a binned transcript; the writer's side (the pipeline writing
a fresh transcript); and something that is not a session's transcript at all.
Anything that shows, searches, exports or prompts with the words is a reader,
and uses the helper.

What this cannot see, so a reviewer must: a read without the attribute (SQL in
a string, ``row._mapping``, a schema with ``from_attributes`` validated from a
session — ``SessionResponse`` is built field by field, in
``session_service.build_session_response``); and anything derived from the
transcript and stored elsewhere (a summary, a highlight, an event's cited
lines), which is published content the bin deliberately leaves alone.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

#: (module, function) → why a raw ``.transcript`` read may be there.
TRANSCRIPT_READS = {
    # ── The bin's own helpers: the one place the rule is written ─────────────
    ("retention.py", "readable_transcript"): "the reader every reader uses",
    ("services/room_recording.py", "check_can_record"): (
        "only whether the session has any text yet, before taking a recording"
    ),
    ("retention.py", "transcript_window_elapsed"): "the window: has it any text",
    ("retention.py", "transcript_window_catches"): "the window: has it any text",
    ("retention.py", "select_retention_catch"): (
        "the sweep's prefilter, a column in a WHERE; binned rows are excluded"
    ),
    # ── The sweep and its warning ────────────────────────────────────────────
    ("tasks/cleanup_tasks.py", "_sweep_retention_windows"): (
        "bins and destroys; reads only whether there is text"
    ),
    ("tasks/cleanup_tasks.py", "_warn_before_audio_deletion_async"): (
        "a column in a WHERE: binned transcripts that still have text"
    ),
    ("tasks/cleanup_tasks.py", "_warn_about_session"): (
        "only whether a binned transcript still has text to warn about"
    ),
    ("routers/campaign_ai.py", "read_ai_features"): (
        "a column in a WHERE: whether there is any text to keep, binned or not"
    ),
    # ── What to do with the audio, by whether it was ever written down ───────
    ("retention.py", "_unfinished_room_recordings"): (
        "a column in a WHERE: recordings that never produced any text"
    ),
    ("retention.py", "never_sent"): "only whether there is any text",
    ("services/audio_files.py", "delete_trashed"): "only whether there is any text",
    ("routers/admin.py", "restore_audio"): "only whether there is any text",
    # ── An administrator's support tools (#1396) ─────────────────────────────
    ("services/reprocess_service.py", "summary_refusal"): (
        "only whether there is any text; a binned one is refused before it"
    ),
    ("services/reprocess_service.py", "transcript_edited"): (
        "compares it with a kept version, and answers only yes or no; a binned one is no"
    ),
    ("services/support_service.py", "_recording"): (
        "only whether there is a transcript that processing again would replace"
    ),
    # ── Named so that it is not loaded ───────────────────────────────────────
    ("routers/search.py", "_sessions"): "deferred: never loaded",
    ("routers/search.py", "_spoken"): "deferred: never loaded",
    # ── A person's rename must reach a binned transcript too (#1377) ─────────
    ("services/person_rename.py", "rename_person"): (
        "a writer: a real person's old name is rewritten in the stored words, "
        "in the bin or out of it, and never served from here"
    ),
    # ── A member erase must reach a binned transcript ────────────────────────
    ("services/member_erasure.py", "awaiting_transcript"): (
        "only whether there is any text yet, in the bin or out of it"
    ),
    ("tasks/erasure_tasks.py", "_plan_session_scrub"): (
        "the erase: the stored words, in the bin or out of it"
    ),
    # ── Searches: a column in a query that also filters on the bin ───────────
    ("routers/campaigns.py", "search_session_memory"): (
        "ts_headline over the column, beside transcript_trashed_at IS NULL"
    ),
    # ── A GM's write, refused by the router while it is in the bin ───────────
    ("routers/sessions.py", "update_session"): (
        "the request body's transcript, not the session's"
    ),
    # ── Not a session's transcript ───────────────────────────────────────────
    ("routers/recording_tests.py", "_out"): "a recording test's own",
    # ── Transcript versions (#1491) ──────────────────────────────────────────
    ("services/transcript_versions.py", "record"): (
        "the text a writer has just put there, recorded as a version"
    ),
    ("services/transcript_versions.py", "landed_since"): (
        "only whether there is any text, before a run saves its own"
    ),
    ("services/room_recording.py", "rebuild_transcript"): (
        "a writer: carries the GM's edits over a renaming; refused while binned"
    ),
    ("tasks/recording_tasks.py", "process_audio._run"): (
        "the transcript written while this run transcribed, which it keeps and "
        "summarises instead of its own; landed_since says no for a binned one"
    ),
    ("services/transcript_versions.py", "put_back"): (
        "compared with the version put back; the router refuses a binned one"
    ),
    ("routers/session_review.py", "put_back_transcript_version"): (
        "after _refuse_if_transcript_binned"
    ),
    ("services/session_service.py", "update_session_with_plan"): (
        "the text before a GM's edit, compared only when the request sets one,"
        " which is popped while the transcript is in the bin"
    ),
    ("services/import_service.py", "import_campaign"): (
        "a session just built from the file, which never carries a binned one"
    ),
    ("tasks/erasure_tasks.py", "count_member_erasure"): (
        "counts what the erase would do, which reaches a binned transcript too"
    ),
    ("tasks/erasure_tasks.py", "run_member_erasure"): (
        "the erase, which reaches a binned transcript and its versions too"
    ),
}

#: (module, function) → why ``TranscriptSegment`` may be used there, and what
#: keeps a binned transcript's rows from being read through it.
SEGMENT_USES = {
    # A person's rename relabels their own rows, binned or not (#1377).
    ("services/person_rename.py", "rename_person"): (
        "a writer: relabels the person's own segment rows, never serves them"
    ),
    ("tasks/cleanup_tasks.py", "_sweep_retention_windows"): (
        "deletes a destroyed transcript's rows"
    ),
    ("tasks/erasure_tasks.py", "_load_transcript_rows"): (
        "the erase's rows, in the bin or out of it"
    ),
    ("tasks/recording_tasks.py", "_saved_segments"): (
        "a resumed run's rows, read only when transcript_saved_by_run has found"
        " the transcript out of the bin"
    ),
    ("tasks/wiki_tasks.py", "generate_lore_proposals._run"): (
        "the lore task: rows are read only when readable_transcript is not None"
    ),
    ("tasks/recording_tasks.py", "process_audio._run"): (
        "the pipeline replacing a transcript's rows with a fresh run's"
    ),
    # A room recording (#1541): the pipeline writing its rows, and the GM
    # naming voices and lines, which room_recording.can_name and name_line
    # refuse while the transcript is in the bin.
    ("tasks/room_tasks.py", "_run_process_room_audio"): (
        "the pipeline writing a fresh run's rows"
    ),
    ("tasks/room_tasks.py", "_run_summarise_session"): (
        "reads the rows for the summary, only after readable_transcript"
    ),
    ("services/room_recording.py", "apply_names"): (
        "a writer: relabels the GM's named voices; refused while binned"
    ),
    ("services/room_recording.py", "_rows"): (
        "the rows a writer rebuilds the text from; refused while binned"
    ),
    ("services/room_recording.py", "stash_entry"): "a type annotation",
    ("services/room_recording.py", "_line_dict"): "a type annotation",
    ("routers/room_recording.py", "name_line"): (
        "a writer: names one line; refused while the transcript is in the bin"
    ),
    ("routers/room_recording.py", "voice_lines"): (
        "GM-only; refused while the transcript is in the bin"
    ),
    ("routers/search.py", "_spoken"): (
        "joined to Session, filtered on transcript_trashed_at IS NULL"
    ),
    ("services/lore_service.py", "generate_session_lore_proposals"): (
        "read only inside `if transcript:`, which is readable_transcript"
    ),
    ("services/lore_service.py", "_render_segment_line"): "a type annotation",
    ("services/lore_service.py", "render_segment_lines"): "a type annotation",
    ("services/lore_service.py", "chunk_segments"): "a type annotation",
    ("services/lore_service.py", "sample_evenly_over_segments"): "a type annotation",
    ("services/lore_service.py", "chunk_transcript_for_extraction"): (
        "a type annotation"
    ),
    ("services/transcript_qa_service.py", "get_speaker_transcript_stats"): (
        "its one caller, the GM's speakers route, answers [] for a binned one"
    ),
    ("models/session.py", "<module>"): "the relationship's annotation",
    # Facts the session may have changed (#1280).
    ("services/fact_suggestions.py", "_lines"): (
        "both callers read them only after readable_transcript(session) is " "not None"
    ),
    ("services/fact_suggestions.py", "_lines_to_store_from"): "a type annotation",
    ("services/fact_suggestions.py", "sessions_to_backfill"): (
        "an EXISTS on the rows, filtered on transcript_trashed_at IS NULL"
    ),
    ("services/fact_suggestions.py", "_candidates"): "a type annotation",
    ("services/fact_suggestions.py", "excerpts_for"): "a type annotation",
    ("services/fact_suggestions.py", "match_quote"): "a type annotation",
    ("services/fact_suggestions.py", "build_prompt"): "a type annotation",
    ("services/fact_suggestions.py", "validate_changes"): "a type annotation",
}


class _Reads(ast.NodeVisitor):
    def __init__(self) -> None:
        self.stack: list[str] = []
        self.transcript: set[str] = set()
        self.segment: set[str] = set()

    def _where(self) -> str:
        # Dotted, so the tasks' inner ``_run`` functions are told apart.
        return ".".join(self.stack) if self.stack else "<module>"

    def _function(self, node) -> None:
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node) -> None:
        # A class body is its module's: column definitions, not reads.
        self.generic_visit(node)

    def visit_Attribute(self, node) -> None:
        if node.attr == "transcript" and isinstance(node.ctx, ast.Load):
            self.transcript.add(self._where())
        self.generic_visit(node)

    def visit_Name(self, node) -> None:
        if node.id == "TranscriptSegment" and isinstance(node.ctx, ast.Load):
            self.segment.add(self._where())

    def visit_Constant(self, node) -> None:
        # A string annotation: Sequence["TranscriptSegment"], Mapped[list[...]].
        if isinstance(node.value, str) and "TranscriptSegment" in node.value:
            if "\n" not in node.value and " " not in node.value.strip("[]\"' "):
                self.segment.add(self._where())


def _collect() -> tuple[set, set]:
    transcript: set[tuple[str, str]] = set()
    segment: set[tuple[str, str]] = set()
    for path in sorted(APP.rglob("*.py")):
        module = path.relative_to(APP).as_posix()
        reads = _Reads()
        reads.visit(ast.parse(path.read_text(encoding="utf-8")))
        transcript |= {(module, where) for where in reads.transcript}
        segment |= {(module, where) for where in reads.segment}
    return transcript, segment


def _explain(kind: str, new: set, gone: set) -> str:
    lines = []
    if new:
        lines.append(
            f"New raw {kind} under app/. A transcript in the bin (#680) must not "
            "be served, searched or sent to a model: read it through "
            "app.retention.readable_transcript, or — if this really is the "
            "sweep, an erase, a writer, or not a session's transcript — add it "
            "to the list in this file with the reason:"
        )
        lines += [f"  {module} :: {where}" for module, where in sorted(new)]
    if gone:
        lines.append(f"Listed here but no longer a raw {kind} — remove the row:")
        lines += [f"  {module} :: {where}" for module, where in sorted(gone)]
    return "\n".join(lines)


def test_every_raw_read_of_a_transcript_is_one_of_the_listed_ones():
    found, _ = _collect()
    listed = set(TRANSCRIPT_READS)
    assert found == listed, _explain(
        "`.transcript` read", found - listed, listed - found
    )


def test_every_use_of_the_transcript_rows_is_one_of_the_listed_ones():
    _, found = _collect()
    listed = set(SEGMENT_USES)
    assert found == listed, _explain(
        "use of TranscriptSegment", found - listed, listed - found
    )


def test_every_listed_read_says_why():
    for table in (TRANSCRIPT_READS, SEGMENT_USES):
        for key, why in table.items():
            assert isinstance(why, str) and why.strip(), key


def test_the_reader_withholds_a_binned_transcript_and_only_that():
    from datetime import datetime, timezone

    from app.models.session import Session
    from app.retention import readable_transcript, transcript_in_bin

    live = Session(transcript="[00:00:01] Dana: Welcome back.")
    binned = Session(
        transcript="[00:00:01] Dana: Welcome back.",
        transcript_trashed_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
    )

    assert readable_transcript(live) == live.transcript
    assert not transcript_in_bin(live)
    assert readable_transcript(binned) is None
    assert transcript_in_bin(binned)
    # The words are still stored: the bin is not a deletion.
    assert binned.transcript is not None
    assert readable_transcript(Session()) is None
