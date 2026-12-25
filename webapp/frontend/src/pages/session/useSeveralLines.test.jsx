/** Which segment a transcript line is, when two people speak in one second (#1733). */

import { act, renderHook, waitFor } from "@testing-library/react";
import { useSeveralLines } from "./useSeveralLines.js";
import * as api from "../../api/roomRecording.js";

vi.mock("../../api/roomRecording.js", () => ({ fetchVoices: vi.fn(), fetchVoiceSegments: vi.fn(), nameSegment: vi.fn() }));

const TRANSCRIPT = [
  "[00:00:05] Voice 1: Over here.",
  "[00:00:05] Voice 2: Wait for me.",
  "[00:00:09] Voice 1: Edited since.",
].join("\n");
const SESSION = { id: "s-13", recording_source: "room", transcript: TRANSCRIPT, voices_named_at: null };
const line = (t, said) => ({ t, said });

beforeEach(() => {
  vi.resetAllMocks();
  api.fetchVoices.mockResolvedValue({ voices: [{ number: 1, assignment: "several" }] });
  api.fetchVoiceSegments.mockResolvedValue({
    segments: [
      { seq: 0, start: 5.2, text: " Over  here." },
      { seq: 2, start: 5.8, text: "This way." },
      { seq: 3, start: 9.1, text: "As it was heard." },
    ],
  });
});

const ready = async () => {
  const { result } = renderHook(() => useSeveralLines(SESSION));
  await waitFor(() => expect(result.current.several).toBe(true));
  return result;
};

it("finds a line by its time and its words, and never someone else's at that second", async () => {
  const hook = await ready();
  expect(hook.current.segmentFor(line("00:00:05", "Over here."))?.seq).toBe(0);
  expect(hook.current.segmentFor(line("00:00:05", "This way."))?.seq).toBe(2);
  expect(hook.current.segmentFor(line("00:00:05", "Wait for me."))).toBeNull();
});

it("finds a line whose words were edited when it is alone at that second", async () => {
  const hook = await ready();
  expect(hook.current.segmentFor(line("00:00:09", "Edited since."))?.seq).toBe(3);
});

it("names only the line it was asked to", async () => {
  api.nameSegment.mockResolvedValue({});
  const hook = await ready();
  await act(() => hook.current.name(hook.current.segmentFor(line("00:00:05", "Over here.")), { assignment: "member", user_id: "u-priya" }));
  expect(api.nameSegment).toHaveBeenCalledWith("s-13", 0, { assignment: "member", user_id: "u-priya" });
  expect(hook.current.segmentFor(line("00:00:05", "Over here."))).toMatchObject({ user_id: "u-priya" });
  expect(hook.current.segmentFor(line("00:00:05", "This way."))?.user_id).toBeUndefined();
});
