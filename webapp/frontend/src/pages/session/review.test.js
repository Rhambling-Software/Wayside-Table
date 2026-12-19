/**
 * The GM's Review tab, said one way (SESS-4): the one approval (D95), the
 * table's tally (D96), the saved corrections (D31, D104), a rewrite, the
 * versions (D51), who the recording heard (API-025) and the transcript.
 */

import {
  approvalPlace,
  approvalQuestion,
  madeWhen,
  memberFor,
  pendingWords,
  putBackTitle,
  reviewSections,
  rewriteState,
  speakerRows,
  speakersSub,
  talkingFor,
  tallyParts,
  transcriptLines,
  versionWhat,
} from "./review.js";
import { LATER, MEMBERS, SPEAKERS, VERSIONS, reviewSession } from "./testData.js";

process.env.TZ = "America/Chicago";

describe("the headings", () => {
  it("are the tab's three, then the three the old page still draws", () => {
    expect(reviewSections().map((s) => [s.id, s.label])).toEqual([
      ["todo", "Still to do"],
      ["recording", "The recording"],
      ["summary", "The summary"],
      ["events", "The events it was built from"],
      ["who", "Who was there"],
      ["highlights", "Highlights"],
      ["feedback", "Stars and wishes"],
    ]);
  });
});

describe("one approval (D95)", () => {
  it("sits under the recording while approving would bin the audio, and under the summary otherwise", () => {
    expect(approvalPlace(reviewSession())).toBe("recording");
    expect(approvalPlace(reviewSession({ audio_processing_status: "trashed" }))).toBe("summary");
    expect(approvalPlace(reviewSession({ audio_processing_status: null }))).toBe("summary");
    expect(approvalPlace(reviewSession({ content_approved_at: "2026-09-09T14:00:00Z" }))).toBeNull();
    expect(approvalPlace(reviewSession({ audio_processing_status: "processing" }))).toBeNull();
    expect(approvalPlace(reviewSession({ audio_processing_status: null, summary: "" }))).toBeNull();
  });

  it("names every consequence, in the session's own numbers", () => {
    const q = approvalQuestion(reviewSession(), { drafts: 3 });
    expect(q.title).toBe("Approve this session?");
    expect(q.lines).toEqual([
      "The audio moves to the bin; it can be restored for seven days, then it is deleted for good. The transcript and the summary stay.",
      "The summary is posted to Discord and its three highlights are published to the players.",
      "Players are no longer asked whether it looks right.",
    ]);
    expect(q.confirm).toBe("Approve and post");
  });

  it("says nothing it would not do", () => {
    const q = approvalQuestion(
      reviewSession({
        audio_processing_status: "trashed",
        posts_to_discord: false,
        lore_generation_status: null,
      }),
      { drafts: 1 },
    );
    expect(q.lines).toEqual([
      "Its one highlight is published to the players.",
      "Quest Board starts looking for suggested wiki updates from it.",
      "Players are no longer asked whether it looks right.",
    ]);
    expect(q.confirm).toBe("Approve session");
    expect(approvalQuestion(reviewSession({ audio_bin_days: 14 })).lines[0]).toContain("restored for 14 days");
  });
});

describe("what the table said (D96)", () => {
  it("counts each answer in words", () => {
    expect(tallyParts({ accurate: 3, issues: 1, wrong: 0 }).map((p) => p.text)).toEqual([
      "3 say it looks right",
      "1 flagged a problem",
    ]);
    expect(tallyParts({ accurate: 1, issues: 0, wrong: 2 }).map((p) => p.text)).toEqual([
      "1 says it looks right",
      "2 say it is wrong",
    ]);
    expect(tallyParts({ accurate: 0, issues: 0, wrong: 0 })).toEqual([]);
  });
});

describe("saved corrections (D31, D104)", () => {
  it("says when they were made, as a person would", () => {
    expect(madeWhen("2026-09-10T14:30:00Z", LATER)).toBe("this morning");
    expect(madeWhen("2026-09-10T16:30:00Z", LATER)).toBe("this morning");
    // Thursday, 7:30 PM, read at ten that night.
    expect(madeWhen("2026-09-11T00:30:00Z", Date.parse("2026-09-11T03:00:00Z"))).toBe("this evening");
    expect(madeWhen("2026-09-09T23:00:00Z", LATER)).toBe("yesterday"); // Wed, 6 PM
    expect(madeWhen("2026-09-09T02:00:00Z", LATER)).toBe("on Tuesday"); // Tue, 9 PM
    expect(madeWhen("2026-09-07T15:00:00Z", LATER)).toBe("on Monday");
    expect(madeWhen("2026-08-30T15:00:00Z", LATER)).toBe("on August 30");
  });

  it("are waiting to be applied, saved as you made them", () => {
    const w = pendingWords({ count: 3, fresh: true, now: LATER });
    expect(w.title).toBe("Three changes waiting to be applied");
    expect(w.body).toBe(
      "Saved as you made them — they will still be here if you close this. Nothing changes in the summary until you rewrite it.",
    );
    expect(w.discard).toBe("Discard the three");
  });

  it("say when, and who, for a set found on arrival", () => {
    expect(pendingWords({ count: 3, updatedAt: "2026-09-10T14:30:00Z", now: LATER }).body).toBe(
      "Made this morning. Nothing changes in the summary until you rewrite it.",
    );
    const one = pendingWords({ count: 1, updatedAt: "2026-09-10T14:30:00Z", by: "Marcus", now: LATER });
    expect(one.title).toBe("One change waiting to be applied");
    expect(one.body).toBe("Made by Marcus this morning. Nothing changes in the summary until you rewrite it.");
    expect(one.discard).toBe("Discard it");
  });

  it("can only be discarded once the summary changed underneath them", () => {
    const w = pendingWords({ count: 2, stale: true, now: LATER });
    expect(w.title).toBe("Two changes were made to an older summary");
    expect(w.body).toBe("The summary was written again since, so they can no longer be applied.");
  });
});

describe("a rewrite", () => {
  it("is running, stuck, failed or done", () => {
    expect(rewriteState({ status: "pending", stale: false })).toBe("running");
    expect(rewriteState({ status: "pending", stale: true })).toBe("stale");
    expect(rewriteState({ status: "failed" })).toBe("failed");
    expect(rewriteState({ status: "done" })).toBe("done");
    expect(rewriteState({ status: null })).toBeNull();
    expect(rewriteState(undefined)).toBeNull();
  });
});

describe("versions (D51)", () => {
  it("say what made each", () => {
    expect(VERSIONS.map((v) => versionWhat(v, "u-dana"))).toEqual([
      "Rewritten after two corrections",
      "Your edit",
      "From the recording",
    ]);
    expect(versionWhat(VERSIONS[1], "u-marcus")).toBe("Dana’s edit");
    expect(versionWhat({ source: "put_back", created_by: { id: "u-dana", name: "Dana Whitlock" } }, "u-dana")).toBe(
      "Put back by you",
    );
    expect(versionWhat({ source: "rewrite", correction_count: 0 }, "u-dana")).toBe("Rewritten from the events");
    expect(versionWhat({ source: "legacy" }, "u-dana")).toBe("From before Quest Board kept versions");
  });

  it("are named in the question that puts one back", () => {
    expect(putBackTitle(VERSIONS[1], "u-dana", LATER)).toBe("Put back your edit from Wednesday?");
    expect(putBackTitle(VERSIONS[2], "u-dana", LATER)).toBe(
      "Put back the version from the recording from Tuesday?",
    );
  });
});

describe("who the recording heard (API-025)", () => {
  it("says how long each talked", () => {
    expect(talkingFor(4860)).toBe("1 h 21 m");
    expect(talkingFor(2280)).toBe("38 m");
    expect(talkingFor(90)).toBe("1 m 30 s");
    expect(talkingFor(45)).toBe("45 s");
    expect(talkingFor(3600)).toBe("1 h");
  });

  it("marks a voice whose lines are far fewer than its talking suggests", () => {
    const rows = speakerRows(SPEAKERS, MEMBERS);
    expect(rows.filter((r) => r.thin).map((r) => r.who)).toEqual(["Ines"]);
    expect(speakersSub(rows)).toBe("6 voices · one looks thin");
    // A member's label carries their pronouns (IS-233); a stranger's none.
    expect(rows.find((r) => r.who === "Dana").pronouns).toBe("she/her");
    expect(rows.find((r) => r.who === "Speaker A").pronouns).toBeNull();
  });

  it("finds a member by name, first name or character", () => {
    expect(memberFor("Priya", MEMBERS)?.user_id).toBe("u-priya");
    expect(memberFor("Ossian Vale", MEMBERS)?.user_id).toBe("u-priya");
    expect(memberFor("Dana Whitlock", MEMBERS)?.user_id).toBe("u-dana");
    expect(memberFor("Speaker A", MEMBERS)).toBeNull();
  });
});

describe("the transcript", () => {
  it("reads each line as time, who and what was said — a range by its start", () => {
    expect(
      transcriptLines("[00:38:12] Priya: I go for the ledge.\n\n[00:38:31-00:38:36] Speaker A: The heron?"),
    ).toEqual([
      { t: "00:38:12", who: "Priya", said: "I go for the ledge." },
      { t: "00:38:31", who: "Speaker A", said: "The heron?" },
    ]);
  });

  it("keeps a hand-edited line's words, with nobody named", () => {
    expect(transcriptLines("A note Dana added by hand")).toEqual([
      { t: null, who: null, said: "A note Dana added by hand" },
    ]);
  });
});
