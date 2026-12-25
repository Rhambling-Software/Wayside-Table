"""Unit tests for the quote board extraction validator (#116).

These exercise ``highlight_finder.extract_highlights`` in isolation: the LLM call
(``generate_structured_text``) is monkeypatched, so no network or DB is needed.
The property under test is the hallucination filter — a quote survives only if
its text appears verbatim (modulo whitespace/case) in the transcript.
"""

import json
import re
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.services import highlight_finder, llm_service, summary_writer
from app.services.llm_service import estimate_tokens, prompt_budget_tokens
from app.providers.llm import DEFAULT_CONTEXT_TOKENS, LLMConfig


def _target(
    endpoint_url: str,
    *,
    api_key: str = "",
    model: str = "",
    context_tokens: int = DEFAULT_CONTEXT_TOKENS,
    provider: str = "",
) -> LLMConfig:
    """A real LLMConfig, never a stand-in for one.

    A double that drifts from the dataclass is a test that keeps passing while
    production breaks, which is the whole reason the target travels as one
    object (#484).
    """
    return LLMConfig(
        endpoint_url=endpoint_url,
        api_key=api_key,
        model=model,
        context_tokens=context_tokens,
        provider=provider,
    )


_TRANSCRIPT = (
    "[00:00:05] Alice: I rolled a natural twenty on the door.\n"
    "[00:00:11] Bob: Then the whole tavern goes quiet.\n"
    "[00:00:19] Alice: We should not have opened that chest."
)


async def _run(fake_response: str, **kwargs):
    """Run the real extractor and hand back ``.highlights`` — the shape almost
    every test here cares about. ``extract_highlights`` returns a
    ``HighlightsExtraction`` (#614); tests that need ``.failed_windows`` too
    call ``highlight_finder.extract_highlights`` directly instead of this helper.
    """

    async def _fake_generate(*args, **_kw):
        return fake_response

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _fake_generate
    try:
        result = await highlight_finder.extract_highlights(
            _TRANSCRIPT,
            "Test Campaign",
            "D&D 5e",
            _target("http://llm.local", api_key="", model="model"),
            **kwargs,
        )
        return result.highlights
    finally:
        highlight_finder.generate_structured_text = orig


async def test_hallucinated_quote_is_dropped_real_one_survives():
    response = json.dumps(
        {
            "quotes": [
                {
                    "speaker": "Alice",
                    "quote": "I rolled a natural twenty on the door.",
                    "timestamp_ref": "[00:00:05]",
                },
                {
                    # Not present anywhere in the transcript — must be filtered.
                    "speaker": "Bob",
                    "quote": "I cast fireball at the darkness.",
                    "timestamp_ref": "[00:01:00]",
                },
            ],
            "moments": ["The party opens the cursed chest."],
        }
    )
    results = await _run(response)

    quotes = [r for r in results if r["kind"] == "quote"]
    moments = [r for r in results if r["kind"] == "moment"]

    assert len(quotes) == 1
    assert quotes[0]["speaker"] == "Alice"
    assert quotes[0]["text"] == "I rolled a natural twenty on the door."
    assert quotes[0]["timestamp_ref"] == "[00:00:05]"
    # Moments are free-form and are not substring-checked.
    assert len(moments) == 1
    assert moments[0]["speaker"] is None


async def test_quote_match_is_whitespace_and_case_insensitive():
    response = json.dumps(
        {
            "quotes": [
                {
                    "speaker": "bob",
                    # Different case + collapsed/extra whitespace vs transcript.
                    "quote": "THEN the   whole tavern goes quiet.",
                    "timestamp_ref": "[00:00:11]",
                }
            ],
            "moments": [],
        }
    )
    results = await _run(response)
    assert len(results) == 1
    assert results[0]["kind"] == "quote"


async def test_malformed_json_returns_empty_list():
    assert await _run("this is not json at all") == []
    assert await _run("") == []
    # Prose-wrapped garbage with no JSON object.
    assert await _run("Sorry, I could not comply.") == []


# ── Structurally-damaged responses (#279) ─────────────────────────────────────
#
# The prod llama.cpp endpoint does not enforce its JSON grammar and returns a
# truncated or over-closed object on ~2/3 of large prompts. Before the tolerant
# parser these all yielded [] — silently, and indistinguishably from "the model
# found nothing memorable", which is how the empty quote board went unnoticed.


async def test_truncated_response_missing_closing_brace_is_recovered():
    raw = (
        '{"quotes": [{"speaker": "Alice", '
        '"quote": "I rolled a natural twenty on the door.", '
        '"timestamp_ref": "[00:00:05]"}]'
    )
    results = await _run(raw)
    assert len(results) == 1
    assert results[0]["text"] == "I rolled a natural twenty on the door."


async def test_truncated_response_missing_bracket_and_brace_is_recovered():
    raw = (
        '{"quotes": [{"speaker": "Alice", '
        '"quote": "We should not have opened that chest."}'
    )
    results = await _run(raw)
    assert len(results) == 1
    assert results[0]["text"] == "We should not have opened that chest."


async def test_response_with_one_extra_closing_brace_is_recovered():
    raw = (
        '{"quotes": [{"speaker": "Bob", '
        '"quote": "Then the whole tavern goes quiet."}], "moments": []}}'
    )
    results = await _run(raw)
    assert len(results) == 1
    assert results[0]["text"] == "Then the whole tavern goes quiet."


async def test_extract_highlights_drops_a_repaired_half_object():
    """Repair can leave an object missing the key that was being written.

    This is the documented contract of ``repair_json_object`` — the guarantee
    lives here, in the caller, which validates required fields rather than
    trusting shape. The complete leading quote survives; the half-built trailing
    one is dropped rather than written as a highlight with empty text.
    """
    raw = (
        '{"quotes": [{"speaker": "Alice", '
        '"quote": "I rolled a natural twenty on the door."}, '
        '{"speaker": "Bob", "quote": "Then the whole tav'
    )
    results = await _run(raw)
    assert [r["text"] for r in results] == ["I rolled a natural twenty on the door."]


async def test_parse_failure_is_logged_distinguishably_from_an_empty_result(caplog):
    """The bug that hid #279 for a release: a parse failure looked like success.

    A genuinely-empty extraction must stay quiet; an unparseable response must
    warn — and must never write the response itself to the log, since it
    contains table talk.
    """
    with caplog.at_level("WARNING"):
        assert await _run(json.dumps({"quotes": [], "moments": []})) == []
    assert "not parseable" not in caplog.text

    caplog.clear()
    with caplog.at_level("WARNING"):
        assert (
            await _run('{"quotes": [{"speaker": "Bob", "quote": "secret plot det') == []
        )
    assert "not parseable" in caplog.text or "structurally invalid" in caplog.text
    assert "secret plot det" not in caplog.text


async def test_json_fenced_response_is_parsed():
    inner = json.dumps(
        {
            "quotes": [
                {
                    "speaker": "Alice",
                    "quote": "We should not have opened that chest.",
                    "timestamp_ref": "[00:00:19]",
                }
            ],
            "moments": [],
        }
    )
    fenced = f"Here you go:\n```json\n{inner}\n```"
    results = await _run(fenced)
    assert len(results) == 1
    assert results[0]["text"] == "We should not have opened that chest."


async def test_max_quotes_cap_is_enforced():
    response = json.dumps(
        {
            "quotes": [
                {"speaker": "Alice", "quote": "I rolled a natural twenty on the door."},
                {"speaker": "Bob", "quote": "Then the whole tavern goes quiet."},
                {"speaker": "Alice", "quote": "We should not have opened that chest."},
            ],
            "moments": [],
        }
    )
    results = await _run(response, max_quotes=1)
    quotes = [r for r in results if r["kind"] == "quote"]
    assert len(quotes) == 1


async def test_llm_exception_returns_empty_list():
    async def _boom(*args, **kwargs):
        raise RuntimeError("endpoint down")

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _boom
    try:
        result = await highlight_finder.extract_highlights(
            _TRANSCRIPT, "C", None, _target("http://llm.local", api_key="", model="m")
        )
    finally:
        highlight_finder.generate_structured_text = orig
    assert result.highlights == []
    assert result.failed_windows == 1


# ── API: endpoints, visibility gate, approval flip, quote board ──────────────────
#
# Follows the test_loot.py convention: one client per test, seed rows the "other"
# actor would own directly via `db` (gm_client and player_client share
# app.dependency_overrides, so they can't co-exist in one test).


def _mk_highlight(
    session: Session,
    *,
    kind: HighlightKind = HighlightKind.quote,
    speaker: str | None = "Alice",
    text: str = "A memorable line.",
    approved: bool = False,
    timestamp_ref: str | None = None,
) -> SessionHighlight:
    return SessionHighlight(
        session_id=session.id,
        campaign_id=session.campaign_id,
        kind=kind,
        speaker=speaker,
        text=text,
        approved=approved,
        timestamp_ref=timestamp_ref,
    )


async def _mk_session(
    db: AsyncSession, campaign: Campaign, gm_id, title: str
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_id,
    )
    db.add(s)
    await db.flush()
    return s


async def test_gm_sees_all_highlights_including_unapproved(
    gm_client: AsyncClient, ready_audio_session: Session, db: AsyncSession
):
    db.add(_mk_highlight(ready_audio_session, text="Approved quote.", approved=True))
    db.add(_mk_highlight(ready_audio_session, text="Draft quote.", approved=False))
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}/highlights")
    assert resp.status_code == 200
    texts = {h["text"] for h in resp.json()}
    assert texts == {"Approved quote.", "Draft quote."}


async def test_player_sees_only_approved_highlights(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user,
    db: AsyncSession,
):
    session = await _mk_session(db, campaign_with_player, gm_user.id, "Player-visible")
    db.add(_mk_highlight(session, text="Approved quote.", approved=True))
    db.add(_mk_highlight(session, text="GM-only draft.", approved=False))
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{session.id}/highlights")
    assert resp.status_code == 200
    body = resp.json()
    assert [h["text"] for h in body] == ["Approved quote."]
    # The unapproved draft must not leak to a player.
    assert all(h["approved"] for h in body)


async def test_non_member_cannot_read_highlights(
    player_client: AsyncClient, ready_audio_session: Session
):
    # ready_audio_session belongs to the GM-only `campaign`; player is not a member.
    resp = await player_client.get(f"/api/sessions/{ready_audio_session.id}/highlights")
    assert resp.status_code == 403


async def test_gm_highlight_crud(gm_client: AsyncClient, ready_audio_session: Session):
    sid = ready_audio_session.id
    created = await gm_client.post(
        f"/api/sessions/{sid}/highlights",
        json={
            "kind": "quote",
            "speaker": "Bob",
            "text": "You can't kill me, I'm the GM.",
            "timestamp_ref": "[00:12:00]",
        },
    )
    assert created.status_code == 201
    hid = created.json()["id"]
    assert created.json()["approved"] is False

    listed = (await gm_client.get(f"/api/sessions/{sid}/highlights")).json()
    assert any(h["id"] == hid for h in listed)

    patched = await gm_client.patch(
        f"/api/sessions/{sid}/highlights/{hid}", json={"text": "Edited line."}
    )
    assert patched.status_code == 200
    assert patched.json()["text"] == "Edited line."

    deleted = await gm_client.delete(f"/api/sessions/{sid}/highlights/{hid}")
    assert deleted.status_code == 204
    listed = (await gm_client.get(f"/api/sessions/{sid}/highlights")).json()
    assert not any(h["id"] == hid for h in listed)


@patch("app.tasks.wiki_tasks.generate_session_title_suggestions")
@patch("app.tasks.wiki_tasks.generate_journal_entry")
async def test_approve_audio_flips_highlights_to_approved(
    _mock_journal,
    _mock_titles,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    h = _mk_highlight(ready_audio_session, text="Approved quote.", approved=False)
    db.add(h)
    await db.flush()

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/audio/approve")
    assert resp.status_code == 200

    refreshed = await db.scalar(
        select(SessionHighlight).where(SessionHighlight.id == h.id)
    )
    await db.refresh(refreshed)
    assert refreshed.approved is True


@patch("app.tasks.wiki_tasks.generate_session_title_suggestions")
@patch("app.tasks.wiki_tasks.generate_journal_entry")
async def test_a_highlight_added_after_approval_reaches_players(
    _mock_journal,
    _mock_titles,
    gm_client: AsyncClient,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """Approval is what flips highlights, so one a GM wrote afterwards stayed a
    draft that nothing would ever approve (#1641)."""
    sid = ready_audio_session.id
    assert (
        await gm_client.post(f"/api/sessions/{sid}/audio/approve")
    ).status_code == 200

    created = await gm_client.post(
        f"/api/sessions/{sid}/highlights",
        json={
            "kind": "quote",
            "speaker": "Bob",
            "text": "Added the morning after.",
            "timestamp_ref": "[00:12:00]",
        },
    )
    assert created.status_code == 201
    assert created.json()["approved"] is True


async def test_campaign_quote_board_lists_approved_quotes_with_speaker_filter(
    gm_client: AsyncClient, campaign: Campaign, gm_user, db: AsyncSession
):
    s1 = await _mk_session(db, campaign, gm_user.id, "Session One")
    s2 = await _mk_session(db, campaign, gm_user.id, "Session Two")
    db.add(
        _mk_highlight(s1, speaker="Alice", text="Alice approved quote.", approved=True)
    )
    db.add(_mk_highlight(s2, speaker="Bob", text="Bob approved quote.", approved=True))
    # Excluded: unapproved quote, and an approved *moment* (board is quotes only).
    db.add(_mk_highlight(s1, speaker="Carol", text="Unapproved quote.", approved=False))
    db.add(
        _mk_highlight(
            s2,
            kind=HighlightKind.moment,
            speaker=None,
            text="The keep fell.",
            approved=True,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/highlights")
    assert resp.status_code == 200
    board = resp.json()
    texts = {q["text"] for q in board}
    assert texts == {"Alice approved quote.", "Bob approved quote."}
    # Session linkage is present for the UI.
    assert all("session_id" in q and "session_title" in q for q in board)

    filtered = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/highlights?speaker=Alice")
    ).json()
    assert [q["text"] for q in filtered] == ["Alice approved quote."]


# ── A transcript too big for one prompt is windowed, not sent anyway (#575) ───
#
# This call read the whole compacted transcript in a single prompt whatever its
# size. A real session produced
#
#     llamacpp prompt is ~31348 tokens against a 22937-token budget
#     (32768-token window at 70%) — it will be sent anyway
#
# and a backend that front-truncates answered from whatever fitted: the system
# prompt gone, the front of the session gone, no error anywhere. Every other
# path in `audio_service` that reads a whole transcript splits it first.

_HIGHLIGHTS_WINDOW = 4096


def _long_transcript(lines: int = 400) -> str:
    return "\n".join(
        f"[{index // 3600:02d}:{index // 60 % 60:02d}:{index % 60:02d}] "
        f"Alice: line {index:03d} of a session that will not fit in one prompt."
        for index in range(lines)
    )


def _quotable(prompt: str) -> list[str]:
    """The lines this excerpt actually contains, as a model would copy them."""
    return re.findall(r"\] Alice: (.+)", prompt)


async def _run_windowed(*, max_quotes=5, fail_on=None, moments_per_call=1):
    """Run the real ``extract_highlights`` over a transcript that needs windows.

    The double answers from the excerpt it was given, which is what makes the
    assertions below mean anything: a quote that survives the substring check
    came from the window the model was actually shown.
    """
    transcript = _long_transcript()
    calls: list[str] = []

    async def _fake_generate(prompt, target, **kwargs):
        calls.append(prompt)
        if fail_on is not None and len(calls) == fail_on:
            raise RuntimeError("endpoint down")
        lines = _quotable(prompt)[:3]
        return json.dumps(
            {
                "quotes": [
                    {"speaker": "Alice", "quote": line, "timestamp_ref": None}
                    for line in lines
                ],
                "moments": [
                    f"moment {n} of call {len(calls)}" for n in range(moments_per_call)
                ],
            }
        )

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _fake_generate
    try:
        result = await highlight_finder.extract_highlights(
            transcript,
            "Test Campaign",
            "D&D 5e",
            _target(
                "http://llm.local",
                model="model",
                context_tokens=_HIGHLIGHTS_WINDOW,
            ),
            max_quotes=max_quotes,
        )
    finally:
        highlight_finder.generate_structured_text = orig
    return result.highlights, calls, transcript


async def test_an_oversized_transcript_becomes_several_in_budget_calls():
    """The fix, stated as the log line that reported the bug: no prompt this
    sends may be over the budget it is measured against."""
    _, calls, _ = await _run_windowed()

    assert len(calls) > 1
    budget = prompt_budget_tokens(_HIGHLIGHTS_WINDOW)
    for prompt in calls:
        estimated = estimate_tokens(prompt) + estimate_tokens(
            highlight_finder._HIGHLIGHTS_SYSTEM_PROMPT
        )
        assert estimated <= budget, f"{estimated} tokens against a {budget} budget"


async def test_a_transcript_that_fits_is_still_one_call():
    """Windowing is for the transcripts that need it. A session that fitted
    before must cost exactly what it cost before."""
    response = json.dumps(
        {
            "quotes": [
                {
                    "speaker": "Alice",
                    "quote": "I rolled a natural twenty on the door.",
                    "timestamp_ref": "[00:00:05]",
                }
            ],
            "moments": [],
        }
    )
    calls: list[str] = []

    async def _fake_generate(prompt, *args, **kwargs):
        calls.append(prompt)
        return response

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _fake_generate
    try:
        result = await highlight_finder.extract_highlights(
            _TRANSCRIPT,
            "Test Campaign",
            "D&D 5e",
            _target("http://llm.local", model="model"),
        )
    finally:
        highlight_finder.generate_structured_text = orig

    assert len(calls) == 1
    assert "Transcript:" in calls[0] and "excerpt" not in calls[0]
    assert len(result.highlights) == 1
    assert result.failed_windows == 0


async def test_the_quote_cap_is_the_session_s_not_each_call_s():
    """Every window is asked for quotes, so without a cap on the merge a
    four-window session returns four times what the GM asked for."""
    results, calls, _ = await _run_windowed(max_quotes=5)

    quotes = [r for r in results if r["kind"] == "quote"]
    assert len(calls) >= 3
    assert len(quotes) == 5


async def test_the_quotes_come_from_across_the_session_not_just_the_start():
    """Taking the first five would take five from the opening window — the same
    failure head-truncation has, arriving by a different route."""
    results, calls, _ = await _run_windowed(max_quotes=5)

    quotes = {r["text"] for r in results if r["kind"] == "quote"}
    first_window = set(_quotable(calls[0])[:3])
    last_window = set(_quotable(calls[-1])[:3])

    assert quotes & first_window
    assert quotes & last_window


async def test_moments_are_capped_for_the_session_too():
    """The model is asked for two or three moments per call. Once there are
    several calls, uncapped, a quote board stops being a selection."""
    results, calls, _ = await _run_windowed(max_quotes=5, moments_per_call=2)

    moments = [r for r in results if r["kind"] == "moment"]
    assert 2 * len(calls) > 5, "the double must produce more than the cap"
    assert len(moments) == 5


async def test_one_failed_window_does_not_lose_the_rest_of_the_board():
    """One window is not the session. Returning `[]` on any error was right
    when there was one call, and is not now."""
    results, calls, _ = await _run_windowed(fail_on=2)

    assert len(calls) > 2
    assert [r for r in results if r["kind"] == "quote"]


async def test_every_window_failing_still_returns_empty_rather_than_raising():
    transcript = _long_transcript()

    async def _boom(*args, **kwargs):
        raise RuntimeError("endpoint down")

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _boom
    try:
        result = await highlight_finder.extract_highlights(
            transcript,
            "C",
            None,
            _target("http://llm.local", model="m", context_tokens=_HIGHLIGHTS_WINDOW),
        )
    finally:
        highlight_finder.generate_structured_text = orig

    assert result.highlights == []
    # Every window failed, so the caller must be told the whole board is
    # missing, not just that nothing came back (#614).
    assert result.failed_windows > 0


async def test_a_single_line_bigger_than_the_budget_is_sampled_not_sent_anyway(caplog):
    """The one case windowing cannot fix: there is no boundary below a line.

    Sampling across the line beats handing it to a server that will drop the
    system prompt and answer from the tail — and either way it is now a decision
    with a log line of its own rather than the default.
    """
    transcript = "[00:00:01] Alice: " + ("a very long uninterrupted rant. " * 4000)
    calls: list[str] = []

    async def _fake_generate(prompt, *args, **kwargs):
        calls.append(prompt)
        return json.dumps({"quotes": [], "moments": []})

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _fake_generate
    try:
        with caplog.at_level("WARNING"):
            await highlight_finder.extract_highlights(
                transcript,
                "C",
                None,
                _target(
                    "http://llm.local", model="m", context_tokens=_HIGHLIGHTS_WINDOW
                ),
            )
    finally:
        highlight_finder.generate_structured_text = orig

    assert len(calls) == 1
    assert estimate_tokens(calls[0]) <= prompt_budget_tokens(_HIGHLIGHTS_WINDOW)
    assert any("sampling it to fit" in message for message in caplog.messages)
    # The transcript is never logged, sampled or not.
    assert "uninterrupted rant" not in caplog.text


# ── A window the endpoint itself rejects gets one retry, not a policy (#614) ──
#
# estimate_tokens under-counts a diarized transcript, so a window sized to fit
# the estimate can still be rejected by the real endpoint. These exercise the
# recovery: the ratio the endpoint just measured is recorded, the rejected
# window is re-split at the corrected size, and it is asked again exactly once.


def _rejection(prompt: str, *, n_ctx: int = 2048, n_prompt_tokens: int = 6000):
    return llm_service.ContextWindowExceededError(
        "too big",
        n_ctx=n_ctx,
        n_prompt_tokens=n_prompt_tokens,
        estimated_tokens=estimate_tokens(prompt),
        provider="llamacpp",
    )


async def test_a_rejected_window_is_resplit_and_retried_once_and_recovers():
    """The retry, doing its job: the window that would have been lost still
    contributes real, validated quotes."""
    transcript = _long_transcript()
    calls: list[str] = []
    rejected: set[int] = set()

    async def _fake_generate(prompt, *args, **kwargs):
        call_number = len(calls)
        calls.append(prompt)
        # Reject the very first excerpt exactly once — after the resplit, the
        # sub-excerpts sent for the same stretch of session must succeed.
        if call_number == 0:
            rejected.add(call_number)
            raise _rejection(prompt)
        lines = _quotable(prompt)[:3]
        return json.dumps(
            {
                "quotes": [
                    {"speaker": "Alice", "quote": line, "timestamp_ref": None}
                    for line in lines
                ],
                "moments": [],
            }
        )

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _fake_generate
    try:
        result = await highlight_finder.extract_highlights(
            transcript,
            "Test Campaign",
            "D&D 5e",
            _target(
                "http://llm.local", model="model", context_tokens=_HIGHLIGHTS_WINDOW
            ),
            max_quotes=5,
        )
    finally:
        highlight_finder.generate_structured_text = orig

    assert rejected  # the scripted rejection actually fired
    assert result.failed_windows == 0
    assert [r for r in result.highlights if r["kind"] == "quote"]
    # The resplit means more calls happened than there were original windows.
    original_windows = summary_writer.split_transcript_windows(
        transcript,
        prompt_budget_tokens(_HIGHLIGHTS_WINDOW)
        - estimate_tokens(
            "Campaign: Test Campaign (D&D 5e)\nReturn at most 5 quotes.\n\n"
        )
        - estimate_tokens(highlight_finder._HIGHLIGHTS_SYSTEM_PROMPT)
        - 512,
    )
    assert len(calls) > len(original_windows)


async def test_a_rejected_window_whose_retry_also_fails_counts_once():
    """One retry, not a loop: a window whose re-split also fails is counted
    as one failed window, and the rest of the board is still built.

    Every call tied to window 1 — the original attempt and every resplit
    sub-excerpt — is labelled "excerpt 1 of N" (the #614 fix keeps the
    original window's numbering across the retry, see the ``replace()`` in
    ``extract_highlights``), so rejecting on that substring rejects the whole
    window, retry included, without rejecting any other window.
    """
    transcript = _long_transcript()

    async def _fake_generate(prompt, *args, **kwargs):
        if "excerpt 1 of" in prompt:
            raise _rejection(prompt)
        lines = _quotable(prompt)[:3]
        return json.dumps(
            {
                "quotes": [
                    {"speaker": "Alice", "quote": line, "timestamp_ref": None}
                    for line in lines
                ],
                "moments": [],
            }
        )

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _fake_generate
    try:
        result = await highlight_finder.extract_highlights(
            transcript,
            "Test Campaign",
            "D&D 5e",
            _target(
                "http://llm.local", model="model", context_tokens=_HIGHLIGHTS_WINDOW
            ),
            max_quotes=5,
        )
    finally:
        highlight_finder.generate_structured_text = orig

    # Window 1's first call and every resplit retry all reject — one window
    # lost, not more, and the rest of the board (other windows) still exists.
    assert result.failed_windows == 1
    assert [r for r in result.highlights if r["kind"] == "quote"]


async def test_a_calibrated_endpoint_shrinks_windows_on_the_next_call():
    """The learned ratio persists process-wide (#613's calibration cache) with
    no settings write: a second, otherwise-identical call against the same
    endpoint gets smaller excerpts than an uncalibrated one would, without
    anything raising the second time.
    """
    transcript = _long_transcript()
    # Unique to this test so no other test's calibration can leak in via the
    # module-wide cache (the autouse fixture also clears it between tests).
    endpoint = "http://llm.local.614-calibration-test:9999"
    target = _target(endpoint, model="model", context_tokens=_HIGHLIGHTS_WINDOW)

    state = {"already_rejected": False}

    async def _reject_first_excerpt_once(prompt, *args, **kwargs):
        if "excerpt 1 of" in prompt and not state["already_rejected"]:
            state["already_rejected"] = True
            raise _rejection(prompt, n_ctx=4096, n_prompt_tokens=8000)
        return json.dumps({"quotes": [], "moments": []})

    orig = llm_service.generate_structured_text
    highlight_finder.generate_structured_text = _reject_first_excerpt_once
    try:
        first_result = await highlight_finder.extract_highlights(
            transcript, "Test Campaign", "D&D 5e", target, max_quotes=5
        )
    finally:
        highlight_finder.generate_structured_text = orig
    assert first_result.failed_windows == 0  # the retry recovered it

    # Second, independent call: nothing here ever raises, so any excerpt
    # smaller than the uncalibrated budget is smaller only because the ratio
    # learned above is still cached for this endpoint.
    second_calls: list[str] = []

    async def _fake_generate(prompt, *args, **kwargs):
        second_calls.append(prompt)
        return json.dumps({"quotes": [], "moments": []})

    highlight_finder.generate_structured_text = _fake_generate
    try:
        await highlight_finder.extract_highlights(
            transcript, "Test Campaign", "D&D 5e", target, max_quotes=5
        )
    finally:
        highlight_finder.generate_structured_text = orig

    uncalibrated_budget = prompt_budget_tokens(_HIGHLIGHTS_WINDOW)
    uncalibrated_windows = summary_writer.split_transcript_windows(
        transcript, uncalibrated_budget
    )
    # More, and therefore smaller, excerpts than an uncalibrated call over the
    # same transcript and window would produce — the only way that can happen
    # with no setting touched is the cached ratio narrowing the budget.
    assert len(second_calls) > len(uncalibrated_windows)
