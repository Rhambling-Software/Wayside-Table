/**
 * The GM's checklist (D28, SESS-4's `Still to do`): every word a row can say,
 * and the one source the Read tab's "3 to do" is counted from.
 */

import { CHECK_WORDS } from "../../vocabulary.js";
import { checklistRows, loreStuckFor, stillToDo, toDoCount } from "./checklist.js";
import { LATER, playedSession, reviewSession } from "./testData.js";

process.env.TZ = "America/Chicago";

const row = (session, id, now = LATER) => checklistRows(session, { now }).find((r) => r.id === id);
const says = (r) => [CHECK_WORDS[r.pill], r.note];

describe("the five rows", () => {
  it("are the transcript, the wiki, the storyline, the titles and the email — and no journal (D47, D98)", () => {
    const rows = checklistRows(
      reviewSession({ post_session_tasks: { journal_entry: { status: "queued" } } }),
      { now: LATER },
    );
    expect(rows.map((r) => r.label)).toEqual([
      "Transcript & summary",
      "Suggested wiki updates",
      "Campaign storyline",
      "Next-session titles",
      "Recap email",
    ]);
  });

  it("reads as the drawing's, once the night's work is done", () => {
    const s = reviewSession({ content_approved_at: "2026-09-09T14:00:00Z" });
    expect(says(row(s, "summary"))).toEqual(["Close", "Approved September 9"]);
    expect(says(row(s, "lore"))).toEqual(["Close", "3 suggested wiki updates ready"]);
    expect(row(s, "lore").action).toEqual({ kind: "review", label: "Review the updates" });
    expect(says(row(s, "campaign_storyline"))).toEqual(["Close", "Updated September 8"]);
    expect(says(row(s, "title_suggestions"))).toEqual(["Queued", "Waiting its turn"]);
    // SE-101: the email is Sent, and to how many.
    expect(says(row(s, "recap_email"))).toEqual(["Sent", "To four people, September 8"]);
  });
});

describe("the transcript and the summary", () => {
  it("waits for the GM until it is approved", () => {
    const r = row(reviewSession(), "summary");
    expect(says(r)).toEqual(["Waiting for you", "Ready for you to look over"]);
    expect(r.todo).toBe(true);
  });

  it("is running, queued or failed on its way there", () => {
    expect(says(row(reviewSession({ audio_processing_status: "processing", summary: null }), "summary"))).toEqual([
      "Running…",
      "Transcribing and summarizing",
    ]);
    expect(
      says(row(reviewSession({ audio_processing_status: "processing", processing_wait: { position: 2 } }), "summary")),
    ).toEqual(["Queued", "Waiting its turn"]);
    // SE-103: a failure says why, under the row.
    expect(
      says(row(reviewSession({ audio_processing_status: "failed", audio_processing_error: "Whisper endpoint unreachable" }), "summary")),
    ).toEqual(["Failed", "Whisper endpoint unreachable."]);
  });

  it("has no record when nothing was recorded", () => {
    const s = playedSession({ summary: null, content_approved_at: null, audio_processing_status: null });
    expect(says(row(s, "summary"))).toEqual(["No record", "Nothing was recorded"]);
  });
});

describe("the wiki-updates row, in each of its states (SE-053, SE-055, SE-063)", () => {
  const at = (o) => row(reviewSession(o), "lore");

  it("reads the transcript, then matches against the wiki", () => {
    expect(says(at({ lore_generation_status: "extracting", lore_generation_progress_at: "2026-09-10T16:55:00Z" }))).toEqual([
      "Running…",
      "Reading the transcript…",
    ]);
    expect(says(at({ lore_generation_status: "matching", lore_generation_progress_at: "2026-09-10T16:55:00Z" }))).toEqual([
      "Running…",
      "Matching against the wiki…",
    ]);
  });

  it("offers to review what is ready, with how many", () => {
    expect(says(at({ wiki_suggestion_count: 1 }))).toEqual(["Close", "1 suggested wiki update ready"]);
    expect(says(at({ wiki_suggestion_count: 0 }))).toEqual(["Close", "None left to review"]);
    expect(at({ wiki_suggestion_count: 0 }).action).toBeNull();
  });

  it("says the model did not answer, and offers to look again", () => {
    const r = at({ lore_generation_status: "failed", lore_generation_error: null });
    expect(says(r)).toEqual(["Failed", "The model didn’t answer."]);
    expect(r.action.label).toBe("Look for wiki updates again");
  });

  it("says a run that has shown nothing for forty minutes looks stuck", () => {
    const r = at({ lore_generation_status: "matching", lore_generation_progress_at: "2026-09-10T16:20:00Z" });
    expect(says(r)).toEqual(["Running…", "No progress for 40 minutes"]);
    expect(r.action.label).toBe("Look for wiki updates again");
    expect(loreStuckFor(reviewSession({ lore_generation_status: "matching", lore_generation_progress_at: "2026-09-10T16:50:00Z" }), LATER)).toBeNull();
  });

  it("has not been looked for yet, and can be", () => {
    const r = at({ lore_generation_status: null });
    expect(says(r)).toEqual(["No record", "Not looked for yet"]);
    expect(r.action.label).toBe("Suggest wiki updates");
  });
});

describe("the tasks", () => {
  const task = (entry) => row(reviewSession({ post_session_tasks: { recap_email: entry } }), "recap_email");

  it("says why a skip or a failure happened (SE-103)", () => {
    expect(says(task({ status: "skipped", error: "Recap emails are turned off for this campaign." }))).toEqual([
      "Skipped",
      "Recap emails are turned off for this campaign.",
    ]);
    expect(says(task({ status: "failed", error: "The mail server refused it — relay access denied" }))).toEqual([
      "Failed",
      "The mail server refused it — relay access denied.",
    ]);
    expect(says(task({ status: "running" }))).toEqual(["Running…", "Sending…"]);
  });

  it("says a partial send in its own words, and one to a single person", () => {
    expect(says(task({ status: "succeeded", error: "Sent to 3 of 4 recipients.", at: "2026-09-08T05:45:00Z", sent: 3 }))).toEqual([
      "Sent",
      "Sent to 3 of 4 recipients.",
    ]);
    expect(says(task({ status: "succeeded", error: null, at: "2026-09-08T05:45:00Z", sent: 1 }))).toEqual([
      "Sent",
      "To one person, September 8",
    ]);
  });

  it("has no record for a task the night never asked for", () => {
    expect(says(row(reviewSession({ post_session_tasks: null }), "campaign_storyline"))).toEqual(["No record", null]);
  });
});

describe("the recap email before it has a record (D162, #871)", () => {
  const NO_RECAP_TASKS = {
    campaign_storyline: { status: "succeeded", error: null, at: "2026-09-08T05:50:00Z" },
    title_suggestions: { status: "queued", error: null, at: "2026-09-08T05:41:00Z" },
  };
  const before = (forecast) =>
    row(
      reviewSession({ post_session_tasks: NO_RECAP_TASKS, recap_email_forecast: forecast }),
      "recap_email",
    );

  it("says who it will reach once the GM approves, not that there is no record", () => {
    const r = before({ skip_reason: null, recipient_count: 4 });
    expect(says(r)).toEqual(["Waiting for you", "To four people, once you approve"]);
    expect(r.todo).toBe(false);
  });

  it("says 'once you approve' even for a single recipient", () => {
    expect(says(before({ skip_reason: null, recipient_count: 1 }))).toEqual([
      "Waiting for you",
      "To one person, once you approve",
    ]);
  });

  it("says Skipped, with why, when the campaign has recaps off or nobody would get one", () => {
    expect(says(before({ skip_reason: "Recap emails are turned off for this campaign.", recipient_count: null }))).toEqual([
      "Skipped",
      "Recap emails are turned off for this campaign.",
    ]);
    expect(says(before({ skip_reason: "Nobody on the attendance list has opted in to recap emails.", recipient_count: null }))).toEqual([
      "Skipped",
      "Nobody on the attendance list has opted in to recap emails.",
    ]);
  });

  it("falls back to No record when the server has not sent a forecast", () => {
    expect(says(row(reviewSession({ post_session_tasks: NO_RECAP_TASKS }), "recap_email"))).toEqual([
      "No record",
      null,
    ]);
  });
});

describe("what is still to do (one source with the rows)", () => {
  it("is every row not finished, counted", () => {
    const s = reviewSession({ lore_generation_status: "failed" });
    expect(stillToDo(s).map((r) => r.label)).toEqual([
      "Transcript & summary",
      "Suggested wiki updates",
      "Next-session titles",
    ]);
    expect(toDoCount(s)).toBe("3 to do");
  });
});
