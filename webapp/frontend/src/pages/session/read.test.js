/**
 * A played session, read one way (SESS-3, #730): the nine states of "is it
 * ready?", the lead, what is still to do, and which headings there are. The
 * reader's zone is Chicago, which is also the table's.
 */

import {
  attendanceRoster,
  clockOf,
  queuedWords,
  ranFor,
  readLead,
  readSections,
  signedAmount,
  stillToDo,
  thereWords,
  toDoCount,
  transcriptState,
} from "./read.js";
import { ATTENDANCE, LATER, MEMBERS, NO_ATTENDANCE, playedSession } from "./testData.js";

process.env.TZ = "America/Chicago";

const asPlayer = { isGm: false, members: MEMBERS, now: LATER };
const asGm = { isGm: true, members: MEMBERS, now: LATER };
const state = (o, who = asPlayer) => transcriptState(playedSession(o), who);

describe("is it ready? — the nine states", () => {
  it("Ready: approved by the GM, on the day", () => {
    const s = state();
    expect(s.title).toBe("Ready");
    expect(s.body).toBe("Approved by Dana on September 8.");
    expect(s.look).toBe("ready");
  });

  it("Ready to look over, for the GM only, saying what is true (L2)", () => {
    const s = state({ content_approved_at: null, content_approved_by_id: null }, asGm);
    expect(s.title).toBe("Ready for you to look over");
    expect(s.body).toBe(
      "Transcribed and summarized Tuesday, 12:40 AM CDT. Players can read it now; approving posts it to Discord and publishes the highlights.",
    );
    expect(s.body).not.toMatch(/once it is approved/);
  });

  it("tells a player the summary is theirs to read before it is approved (D96)", () => {
    const s = state({ content_approved_at: null, content_approved_by_id: null });
    expect(s.title).toBe("Ready");
    expect(s.body).toMatch(/Dana hasn’t approved it yet\.$/);
  });

  it("Still working: how long so far, how long it usually takes, and that you can leave", () => {
    const s = state({
      audio_processing_status: "processing",
      audio_processing_started_at: "2026-09-10T16:54:00Z",
      content_approved_at: null,
    });
    expect(s.title).toBe("Still working");
    expect(s.busy.text).toBe("Transcribing and summarizing");
    expect(s.busy.since).toBe(Date.parse("2026-09-10T16:54:00Z"));
    expect(s.busy.usually).toBe("a 3-hour session usually takes 2 to 5 minutes");
    expect(s.body).toBe("You can leave this page.");
  });

  it("Waiting its turn: where it is in the queue, roughly how long, and not to retry", () => {
    const s = state({
      audio_processing_status: "processing",
      processing_wait: { kind: "asr", position: 3, estimated_seconds: 1500, since: null },
    });
    expect(s.title).toBe("Waiting its turn");
    expect(s.body).toBe(
      "Queued behind 2 other sessions, about 25 minutes. Nothing is stuck, and you don’t need to try again.",
    );
  });

  it("waits for a transcription server that is off, and says the recording is safe", () => {
    const s = state({
      audio_processing_status: "processing",
      processing_wait: { kind: "asr", position: 1, estimated_seconds: 0, since: null, unanswered: true },
    });
    expect(s.title).toBe("Waiting for the transcription server");
    expect(s.body).toMatch(/The recording is safe/);
    expect(s.body).not.toMatch(/queue/);
  });

  it("Wayside Table couldn’t transcribe the recording: the reason, and who can try again", () => {
    const failed = {
      audio_processing_status: "failed",
      audio_processing_error: "The transcriber refused four of Ade’s spans",
      summary: null,
      content_approved_at: null,
    };
    expect(state(failed).title).toBe("Wayside Table couldn’t transcribe the recording");
    expect(state(failed).body).toBe("The transcriber refused four of Ade’s spans. Dana can try again.");
    expect(state(failed, asGm).body).toBe(
      "The transcriber refused four of Ade’s spans. The recording is safe; try again, or ask an admin to look at the transcriber.",
    );
  });

  it("Approved, the recording in the bin: the date it goes, and who can stop it", () => {
    const s = state({
      audio_processing_status: "trashed",
      audio_permanent_deletion_at: "2026-09-21T15:00:00Z",
    });
    expect(s.title).toBe("Approved. The recording is in the trash");
    // Approved on Tuesday, two days ago: the weekday is how a person says it.
    expect(s.body).toBe(
      "Approved by Dana on Tuesday. The audio is deleted permanently on Mon, Sep 21; an admin can restore it before then.",
    );
  });

  it("Failed, the recording in the bin: the extra clause, that it is the only copy", () => {
    const s = state({
      audio_processing_status: "trashed",
      audio_processing_error: "The transcriber did not answer",
      summary: null,
      content_approved_at: null,
      audio_permanent_deletion_at: "2026-09-21T15:00:00Z",
    });
    expect(s.title).toBe("Wayside Table couldn’t transcribe it. The recording is in the trash");
    expect(s.body).toBe(
      "It’s deleted permanently on Mon, Sep 21, and it’s the only copy of what was said. An admin can restore it before then.",
    );
    expect(s.look).toBe("failed");
  });

  it("Recording deleted: named with its date and the window, and final", () => {
    const s = state({
      audio_processing_status: "approved",
      audio_deleted_at: "2026-06-12T15:00:00Z",
      audio_retention_days: 90,
    });
    expect(s.title).toBe("Recording deleted");
    expect(s.body).toBe(
      "Deleted on June 12, after the 90 days this campaign keeps recordings. The transcript and summary stay.",
    );
    expect(s.look).toBe("gone");
  });

  it("Recording deleted before the date was kept: the window without a date", () => {
    const s = state({ audio_processing_status: "approved", audio_retention_days: 90 });
    expect(s.body).toBe(
      "Deleted after the 90 days this campaign keeps recordings. The transcript and summary stay.",
    );
  });

  it("Recording deleted for another reason: the date, and no window it did not keep", () => {
    const s = state({ audio_processing_status: "approved", audio_deleted_at: "2026-06-12T15:00:00Z" });
    expect(s.body).toBe("Deleted on June 12. The transcript and summary stay.");
  });

  it("Recorded before a timeline fix: also final", () => {
    const s = state({ pre_timeline_fix: true, audio_processing_status: "approved" });
    expect(s.title).toBe("Recorded before a timeline fix");
    expect(s.body).toBe(
      "Some lines may be slightly out of order. The audio is deleted, so Wayside Table can’t transcribe it again.",
    );
  });

  it("says nothing for a session with no recording and no summary", () => {
    expect(state({ summary: null, content_approved_at: null })).toBeNull();
  });
});

describe("the lead", () => {
  it("says when, how long it ran and how many were there", () => {
    const roster = attendanceRoster(MEMBERS, ATTENDANCE);
    expect(readLead(playedSession(), roster)).toBe("Mon, Sep 7, 8:00 PM CDT · ran 3h 42m · 4 of 5 there.");
  });

  it("leaves out how long it ran when nobody knows", () => {
    expect(readLead(playedSession({ recorded_seconds: null }), null)).toBe("Mon, Sep 7, 8:00 PM CDT.");
  });

  it("counts who was there from attendance, and not at all when it was never taken", () => {
    expect(thereWords(attendanceRoster(MEMBERS, NO_ATTENDANCE))).toBeNull();
    const all = attendanceRoster(
      MEMBERS,
      MEMBERS.map((m) => ({ user_id: m.user_id, attended: true })),
    );
    expect(thereWords(all)).toBe("all 5 there");
  });

  it("names the table's day beside the reader's only when it is another day (D17)", () => {
    const s = playedSession({ campaign_timezone: "Asia/Tokyo" });
    // A zone marker for the reader's zone, and the table's own day beside it.
    expect(readLead(s, null)).toMatch(/^Mon, Sep 7, 8:00 PM \S+ \(Tuesday for the table\) · ran 3h 42m\.$/);
    expect(readLead(s, null)).not.toMatch(/GMT\+9|JST/);
  });
});

describe("small words", () => {
  it("says a running time the way the drawing does", () => {
    expect(ranFor(3 * 3600 + 42 * 60)).toBe("3h 42m");
    expect(ranFor(48 * 60)).toBe("48m");
    expect(ranFor(2 * 3600)).toBe("2h");
    expect(ranFor(null)).toBeNull();
  });

  it("reads the transcript's clock as hours and minutes", () => {
    expect(clockOf("02:41:07")).toBe("2:41");
    expect(clockOf("00:45:30")).toBe("0:45");
    expect(clockOf("nonsense")).toBeNull();
  });

  it("says where a recording is in the queue", () => {
    expect(queuedWords({ position: 2, estimated_seconds: 60 })).toBe("Queued behind 1 other session, about 1 minute");
    expect(queuedWords({ position: 1, estimated_seconds: 0 })).toBe("Next in the queue");
  });

  it("carries the sign of an amount as a word, with a true minus", () => {
    expect(signedAmount("1250.00", "sp")).toBe("+1,250 sp");
    expect(signedAmount("0.00", "sp")).toBe("0 sp");
    expect(signedAmount("-12.00", "sp")).toBe("−12 sp");
  });
});

describe("what is still to do (D28, for the Review tab's count)", () => {
  it("counts an unapproved summary and every unfinished task, and no journal", () => {
    const s = playedSession({
      content_approved_at: null,
      lore_generation_status: "failed",
      post_session_tasks: {
        campaign_storyline: { status: "succeeded" },
        journal_entry: { status: "queued" },
        title_suggestions: { status: "queued" },
        recap_email: { status: "failed" },
      },
    });
    expect(stillToDo(s).map((r) => r.label)).toEqual([
      "Transcript & summary",
      "Suggested wiki updates",
      "Next-session titles",
      "Recap email",
    ]);
    expect(toDoCount(s)).toBe("4 to do");
  });

  it("has nothing to count once it is all done", () => {
    const s = playedSession({
      lore_generation_status: "ready",
      post_session_tasks: { recap_email: { status: "succeeded" } },
    });
    expect(stillToDo(s)).toEqual([]);
    expect(toDoCount(s)).toBeNull();
  });
});

describe("the headings", () => {
  const done = (result) => ({ status: "done", result });
  const LEDGER = { loot: [], xp: [], gold: [] };

  it("lists every section there is something for", () => {
    const ids = readSections({
      reveals: done([{ id: "r" }]),
      highlights: done([{ id: "h" }]),
      ledger: done({ ...LEDGER, xp: [{ id: "x" }] }),
    }).map((s) => s.label);
    expect(ids).toEqual([
      "What happened",
      "Shown at the table",
      "Highlights",
      "Loot & XP",
      "Who was there",
      "Notes",
    ]);
  });

  it("leaves out what the page leaves out — Highlights for a player with none approved (SE-113)", () => {
    const ids = readSections({
      reveals: done([]),
      highlights: done([]),
      ledger: done(LEDGER),
    }).map((s) => s.id);
    expect(ids).toEqual(["summary", "who", "notes"]);
  });

  it("keeps Highlights while they load, and to say they would not", () => {
    expect(readSections({ highlights: { status: "busy" } }).map((s) => s.id)).toContain("highlights");
    expect(readSections({ highlights: { status: "failed" } }).map((s) => s.id)).toContain("highlights");
  });
});
