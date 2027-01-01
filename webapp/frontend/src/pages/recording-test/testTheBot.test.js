import { describe, expect, it } from "vitest";
import {
  BOT_TOO_OLD_TEXT,
  clock,
  failureAdminLink,
  failureSentence,
  failureTitle,
  heardSentence,
  isServerMatter,
  outcomeChip,
  outcomeDetail,
  outcomeWord,
  stageDuration,
  stageState,
} from "./testTheBot.js";

describe("stageState", () => {
  it("marks the current stage of a running test", () => {
    expect(stageState("recording", "recording", null)).toBe("now");
    expect(stageState("recording", "handing_over", null)).toBe("wait");
    expect(stageState("transcribing", "recording", null)).toBe("done");
  });

  it("marks every stage done on a plain finish", () => {
    for (const key of ["recording", "handing_over", "transcribing", "summarising"]) {
      expect(stageState("done", key, null)).toBe("done");
    }
  });

  it("marks the failed stage, and skips what never ran", () => {
    expect(stageState("failed", "recording", "transcribing")).toBe("done");
    expect(stageState("failed", "transcribing", "transcribing")).toBe("fail");
    expect(stageState("failed", "summarising", "transcribing")).toBe("skip");
  });

  it("a stopped test finished recording and skipped the rest", () => {
    expect(stageState("stopped", "recording", null)).toBe("done");
    expect(stageState("stopped", "handing_over", null)).toBe("skip");
  });
});

describe("clock", () => {
  it("formats whole seconds as m:ss", () => {
    expect(clock(18)).toBe("0:18");
    expect(clock(90)).toBe("1:30");
    expect(clock(-4)).toBe("0:00");
  });
});

describe("stageDuration", () => {
  it("reads a finished stage's own span", () => {
    const stages = { handing_over: { started_at: "2026-09-27T20:00:00Z", finished_at: "2026-09-27T20:00:02Z" } };
    expect(stageDuration(stages, "handing_over")).toBe("2 s");
  });

  it("is null while a stage has not finished, or is missing", () => {
    expect(stageDuration({ recording: { started_at: "2026-09-27T20:00:00Z" } }, "recording")).toBeNull();
    expect(stageDuration({}, "recording")).toBeNull();
  });
});

describe("heardSentence", () => {
  it("names who spoke, who was silent, and counts who is not linked", () => {
    const heard = { speakers: [{ name: "Dana" }, { name: "Priya" }], silent: ["Marcus"], unlinked: 1 };
    expect(heardSentence(heard, { verb: "Hears" })).toBe(
      "Hears Dana and Priya · Marcus is in the channel but silent · someone not linked to Wayside Table",
    );
  });

  it("is null when nothing has been heard at all", () => {
    expect(heardSentence({ speakers: [], silent: [], unlinked: 0 })).toBeNull();
    expect(heardSentence(null)).toBeNull();
  });
});

describe("failureSentence and failureTitle", () => {
  it("gives the server's own sentence, which says who can fix it, and adds nothing", () => {
    const error = "The server's summary model didn't answer properly. The server's administrator can check it.";
    expect(failureSentence("summarising", error)).toBe(error);
    expect(failureSentence("transcribing", null)).toBe("Something went wrong.");
    expect(failureTitle("transcribing")).toBe("Stopped at transcription");
    expect(failureTitle("summarising")).toBe("Stopped at the summary");
  });

  it("says nothing was heard, rather than 'stopped at recording'", () => {
    expect(failureTitle("recording")).toBe("Nothing heard");
  });
});

describe("D223: an administrator's way in", () => {
  it("links only the transcriber failure into Admin", () => {
    expect(failureAdminLink("transcribing")).toEqual({ href: "/admin/ai", label: "Admin → AI" });
    expect(failureAdminLink("summarising")).toBeNull();
    expect(failureAdminLink("recording")).toBeNull();
  });

  it("tells a server matter (503, or the bot-too-old 409) apart from the moment's (any other 409)", () => {
    expect(isServerMatter(503, "anything")).toBe(true);
    expect(isServerMatter(409, BOT_TOO_OLD_TEXT)).toBe(true);
    expect(isServerMatter(409, "The bot is busy elsewhere.")).toBe(false);
    expect(isServerMatter(400, "No Discord server is set up.")).toBe(false);
  });
});

describe("outcomeWord, outcomeDetail and outcomeChip", () => {
  it("says what a kept run's row reads", () => {
    expect(outcomeWord({ status: "done" })).toBe("Worked");
    expect(outcomeWord({ status: "stopped" })).toBe("Stopped");
    expect(outcomeWord({ status: "failed", failed_stage: "transcribing" })).toBe("Stopped");
    expect(outcomeChip({ status: "done" })).toBe("on");
    expect(outcomeChip({ status: "failed" })).toBe("warn");
  });

  it("names how many voices a worked run heard, and where a stopped one got to", () => {
    expect(outcomeDetail({ status: "done", heard: { speakers: [{ name: "Dana" }, { name: "Priya" }] } })).toBe(
      "2 voices",
    );
    expect(outcomeDetail({ status: "done" })).toBe("worked");
    expect(outcomeDetail({ status: "failed", failed_stage: "transcribing" })).toBe("stopped at transcription");
    expect(outcomeDetail({ status: "stopped" })).toBe("stopped");
  });
});
