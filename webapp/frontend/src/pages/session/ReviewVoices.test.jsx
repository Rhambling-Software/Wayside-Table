/**
 * Naming the voices (#1541; lane 3 `voices`): a card per voice, the picker, the
 * joined note, the unnamed question, Write the summary, Save for later, and
 * "Name the voices again". Also the lines of a "More than one person" voice.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/roomRecording.js";
import ReviewVoices from "./ReviewVoices.jsx";
import ReviewTranscript from "./ReviewTranscript.jsx";
import { joinedNote, talkTime, unnamedQuestion, whoOptions } from "./voices.js";
import { transcriptState, waitingForVoices } from "./read.js";
import { checklistRows } from "./checklist.js";

vi.mock("../../api/roomRecording.js", () => ({
  fetchVoices: vi.fn(),
  saveVoices: vi.fn(),
  writeSummaryFromVoices: vi.fn(),
  fetchVoiceSegments: vi.fn(),
  nameSegment: vi.fn(),
  voiceClipUrl: (s, n, i) => `/api/sessions/${s}/voices/${n}/clips/${i}`,
}));

const MEMBERS = [
  { user_id: "u-dana", role: "gm", display_name: "Dana Reyes" },
  { user_id: "u-priya", role: "player", display_name: "Priya", character_name: "Wren" },
  { user_id: "u-tomas", role: "player", display_name: "Tomás", character_name: "Bastian" },
  { user_id: "u-ines", role: "player", display_name: "Ines" },
];

const SESSION = {
  id: "s-14",
  number: 14,
  recording_source: "room",
  audio_processing_status: "ready",
  transcript: "[0:12:40] Voice 1: Okay.\n[0:51:20] Voice 3: Nix throws the flask.",
  transcript_updated_at: "2026-12-15T06:40:00Z",
  summary: "",
  voices_named_at: null,
};

const voice = (number, extra = {}) => ({
  number,
  seconds: 2400,
  turns: 20,
  may_be_several: false,
  clips: [
    { start: 760, end: 768, text: `Line A of ${number}` },
    { start: 3735, end: 3743, text: `Line B of ${number}` },
  ],
  assignment: null,
  user_id: null,
  ...extra,
});

const VOICES = {
  voices: [voice(1, { seconds: 4680 }), voice(2), voice(3, { may_be_several: true, seconds: 60 })],
  named_at: null,
  can_write: true,
};

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchVoices.mockResolvedValue(VOICES);
  api.saveVoices.mockResolvedValue(VOICES);
  api.writeSummaryFromVoices.mockResolvedValue({ status: "summarising" });
  api.fetchVoiceSegments.mockResolvedValue({ segments: [] });
  window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue();
  window.HTMLMediaElement.prototype.pause = vi.fn();
});

const pick = async (n, label) => userEvent.selectOptions(await screen.findByRole("combobox", { name: `Who is Voice ${n}?` }), label);

describe("the naming panel", () => {
  it("draws a card per voice with its time, its flag and its two clips", async () => {
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    expect(await screen.findByText("Voice 1")).toBeInTheDocument();
    expect(screen.getByText("1 h 18 m of talking")).toBeInTheDocument();
    expect(screen.getByText("May be 2 people")).toBeInTheDocument();
    expect(screen.getByText("0 of 3 named")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Play Voice 1 at 0:12:40" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Play Voice 1 at 1:02:15" })).toBeInTheDocument();
    expect(screen.getByText("Line A of 1")).toBeInTheDocument();
  });

  it("lists the GM as (GM), a player with their character, and the three other answers", async () => {
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    const box = await screen.findByRole("combobox", { name: "Who is Voice 1?" });
    expect([...box.options].map((o) => o.textContent)).toEqual([
      "Who is this?",
      "Dana Reyes (GM)",
      "Priya (Wren)",
      "Tomás (Bastian)",
      "Ines",
      "A guest",
      "More than one person",
      "Not a voice",
    ]);
  });

  it("plays a clip from one shared audio element, and the button becomes Stop", async () => {
    const { container } = render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    await userEvent.click(await screen.findByRole("button", { name: "Play Voice 1 at 0:12:40" }));
    const audio = container.querySelector("audio");
    expect(audio.getAttribute("src")).toBe("/api/sessions/s-14/voices/1/clips/0");
    expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Stop Voice 1 at 0:12:40" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Play Voice 2 at 1:02:15" }));
    expect(audio.getAttribute("src")).toBe("/api/sessions/s-14/voices/2/clips/1");
    expect(container.querySelectorAll("audio")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Stop Voice 2 at 1:02:15" }));
    expect(window.HTMLMediaElement.prototype.pause).toHaveBeenCalled();
  });

  it("joins a second voice named the same person, and counts the named", async () => {
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    await pick(1, "Tomás (Bastian)");
    await pick(2, "Tomás (Bastian)");
    expect(screen.getByText("Voice 1 is Tomás too. Their lines are joined.")).toBeInTheDocument();
    expect(screen.getByText("2 of 3 named")).toBeInTheDocument();
  });

  it("says a mixed voice's lines are named in the transcript", async () => {
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    await pick(3, "More than one person");
    expect(screen.getByText("You name its lines in the transcript. Lines you don’t name stay “Voice 3”.")).toBeInTheDocument();
  });

  it("asks before writing with a voice unnamed, and writes on the second yes", async () => {
    const onChanged = vi.fn();
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={onChanged} />);
    await pick(1, "Dana Reyes (GM)");
    await pick(2, "Priya (Wren)");
    await userEvent.click(screen.getByRole("button", { name: "Write the summary" }));
    const dialog = await screen.findByRole("dialog", { name: "Write the summary with 1 voice unnamed?" });
    expect(within(dialog).getByText(/summarizes Voice 3’s lines as “someone”/)).toBeInTheDocument();
    expect(api.writeSummaryFromVoices).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Write the summary" }));
    await waitFor(() =>
      expect(api.writeSummaryFromVoices).toHaveBeenCalledWith("s-14", [
        { number: 1, assignment: "member", user_id: "u-dana" },
        { number: 2, assignment: "member", user_id: "u-priya" },
        { number: 3, assignment: null, user_id: null },
      ]),
    );
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("writes straight away when every voice is named", async () => {
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    await pick(1, "A guest");
    await pick(2, "Not a voice");
    await pick(3, "Ines");
    await userEvent.click(screen.getByRole("button", { name: "Write the summary" }));
    await waitFor(() => expect(api.writeSummaryFromVoices).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("saves for later without writing", async () => {
    render(<ReviewVoices session={SESSION} members={MEMBERS} onChanged={vi.fn()} />);
    await pick(1, "A guest");
    await userEvent.click(screen.getByRole("button", { name: "Save for later" }));
    await waitFor(() =>
      expect(api.saveVoices).toHaveBeenCalledWith("s-14", [
        { number: 1, assignment: "guest", user_id: null },
        { number: 2, assignment: null, user_id: null },
        { number: 3, assignment: null, user_id: null },
      ]),
    );
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(api.writeSummaryFromVoices).not.toHaveBeenCalled();
  });

  it("offers Name the voices again once the summary is written, behind a question", async () => {
    const session = { ...SESSION, voices_named_at: "2026-12-15T07:00:00Z", summary: "A summary." };
    render(<ReviewVoices session={session} members={MEMBERS} onChanged={vi.fn()} />);
    expect(screen.queryByText("Name the voices")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Name the voices again" }));
    const dialog = await screen.findByRole("dialog", { name: "Name the voices again?" });
    expect(within(dialog).getByText(/The current summary stays in Versions/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Name the voices again" }));
    expect(await screen.findByText("Name the voices")).toBeInTheDocument();
  });

  it("shows nothing for a Discord recording, or once approved", () => {
    const { container, rerender } = render(<ReviewVoices session={{ ...SESSION, recording_source: null }} members={MEMBERS} />);
    expect(container).toBeEmptyDOMElement();
    rerender(
      <ReviewVoices
        session={{ ...SESSION, voices_named_at: "x", summary: "s", content_approved_at: "2026-12-16T00:00:00Z" }}
        members={MEMBERS}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the words", () => {
  it("times a voice, and words the unnamed question for one or several", () => {
    expect(talkTime(60)).toBe("1 m");
    expect(talkTime(2040)).toBe("34 m");
    expect(unnamedQuestion([{ number: 1, assignment: "guest" }])).toBeNull();
    expect(unnamedQuestion([{ number: 2 }, { number: 6 }]).title).toBe("Write the summary with 2 voices unnamed?");
    expect(unnamedQuestion([{ number: 2 }, { number: 6 }]).body).toContain("Voice 2 and Voice 6 as “someone”");
    expect(whoOptions(MEMBERS)[1].label).toBe("Dana Reyes (GM)");
    const voices = [
      { number: 4, assignment: "member", user_id: "u-tomas" },
      { number: 5, assignment: "member", user_id: "u-tomas" },
    ];
    expect(joinedNote(voices[0], voices, MEMBERS)).toBeNull();
    expect(joinedNote(voices[1], voices, MEMBERS)).toBe("Voice 4 is Tomás too. Their lines are joined.");
  });

  it("says the GM is waiting to name the voices, and not for a player", () => {
    const s = transcriptState(SESSION, { isGm: true, members: MEMBERS, now: Date.parse("2026-12-15T12:00:00Z") });
    expect(s.key).toBe("naming");
    expect(s.title).toBe("Waiting for Dana to name the voices");
    expect(s.body).toMatch(/Wayside Table writes the summary once the voices are named\.$/);
    expect(transcriptState(SESSION, { isGm: false, members: MEMBERS, now: Date.now() })?.key).not.toBe("naming");
    expect(waitingForVoices({ ...SESSION, voices_named_at: "x" })).toBe(false);
    expect(waitingForVoices({ ...SESSION, summary: "s" })).toBe(false);
    const row = checklistRows(SESSION, { now: Date.now() }).find((r) => r.id === "summary");
    expect(row.note).toBe("Waiting for you to name the voices");
    expect(row.todo).toBe(true);
  });
});

describe("naming the lines of a voice that is several people", () => {
  const session = {
    ...SESSION,
    voices_named_at: "2026-12-15T07:00:00Z",
    summary: "s",
    transcript: "[0:51:20] Voice 3: Nix throws the flask.\n[0:51:26] Voice 3: It catches.\n[0:12:40] Dana: Okay.",
  };

  beforeEach(() => {
    api.fetchVoices.mockResolvedValue({
      voices: [voice(3, { assignment: "several" })],
      named_at: "x",
      can_write: true,
    });
    api.fetchVoiceSegments.mockResolvedValue({
      segments: [
        { seq: 7, start: 3080.4, text: "Nix throws the flask.", assignment: null, user_id: null },
        { seq: 8, start: 3086.1, text: "It catches.", assignment: null, user_id: null },
      ],
    });
    api.nameSegment.mockResolvedValue({});
  });

  it("puts a picker on those lines only, and PATCHes the segment", async () => {
    const onSaved = vi.fn();
    const { container } = render(
      <ReviewTranscript session={session} members={MEMBERS} canEdit canName draft={null} setDraft={vi.fn()} onSaved={onSaved} />,
    );
    container.querySelector("details").open = true;
    const first = await screen.findByRole("combobox", { name: "Who said this at 0:51:20?" });
    expect(screen.getAllByRole("combobox")).toHaveLength(2);
    expect(within(first).getByRole("option", { name: "Voice 3" })).toBeInTheDocument();
    await userEvent.selectOptions(first, "Priya (Wren)");
    await waitFor(() => expect(api.nameSegment).toHaveBeenCalledWith("s-14", 7, { assignment: "member", user_id: "u-priya" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(screen.getByRole("combobox", { name: "Who said this at 0:51:20?" })).toHaveValue("member:u-priya");
  });

  it("puts no picker anywhere when no voice is several", async () => {
    api.fetchVoices.mockResolvedValue({ voices: [voice(3, { assignment: "guest" })], named_at: "x", can_write: true });
    render(<ReviewTranscript session={session} members={MEMBERS} canEdit canName draft={null} setDraft={vi.fn()} />);
    await waitFor(() => expect(api.fetchVoices).toHaveBeenCalled());
    expect(screen.queryAllByRole("combobox")).toHaveLength(0);
  });
});
