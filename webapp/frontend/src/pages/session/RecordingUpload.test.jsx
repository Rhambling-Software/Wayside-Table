/**
 * A played session whose microphone recording was never finished (#1727): it
 * is said, it can be ended, and adding or cancelling a file leaves it alone.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/roomRecording.js";
import RecordingUpload from "./RecordingUpload.jsx";
import { writeMark } from "./recordingMark.js";

vi.mock("../../api/roomRecording.js", () => ({
  fetchRoomRecording: vi.fn(),
  createRoomPart: vi.fn(),
  putRoomPart: vi.fn(),
  closeRoomPart: vi.fn(),
  finishRoomRecording: vi.fn(),
  deleteRoomPart: vi.fn(),
}));

const PLAYED = { id: "s-1", status: "completed", campaign_id: "c-1", number: 14 };
const MIC = { seq: 1, kind: "mic", bytes_received: 5000000, closed_at: null };
const room = (parts, open_seq) => ({ open_seq, total_seconds: 7200, chunk_bytes: 10, parts });

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  api.fetchRoomRecording.mockResolvedValue(room([MIC], 1));
  api.createRoomPart.mockResolvedValue({ seq: 2 });
  api.closeRoomPart.mockResolvedValue({});
  api.finishRoomRecording.mockResolvedValue({ status: "processing" });
  api.deleteRoomPart.mockResolvedValue(null);
});

describe("RecordingUpload over an unfinished microphone recording", () => {
  it("says it is there, ends it, and offers no more recording", async () => {
    writeMark("s-1", 1, false);
    const onChanged = vi.fn();
    render(<RecordingUpload session={PLAYED} onChanged={onChanged} />);
    expect(await screen.findByText("The recording on this device stopped at 2:00:00")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Record the rest|Start recording/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Record the rest adds/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "End the recording here" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.finishRoomRecording).toHaveBeenCalledWith("s-1", { endSession: false });
  });

  it("leaves a recording that is still running on another device alone (#1728)", async () => {
    api.fetchRoomRecording.mockResolvedValue({ ...room([MIC], 1), live: true });
    render(<RecordingUpload session={PLAYED} onChanged={vi.fn()} />);
    expect(await screen.findByText("Recording on another device")).toBeInTheDocument();
    expect(screen.getByText("Stop the recording on the other device")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "End the recording here" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Choose a recording")).not.toBeInTheDocument();
  });

  it("cancels an added file without touching the microphone's part", async () => {
    api.putRoomPart.mockReturnValue(new Promise(() => {}));
    render(<RecordingUpload session={PLAYED} onChanged={vi.fn()} />);
    expect(await screen.findByText(/It goes after what the microphone recorded/)).toBeInTheDocument();
    await userEvent.upload(
      screen.getByLabelText("Choose a recording"),
      new File([new Uint8Array(25)], "phone.m4a", { type: "audio/mp4" }),
    );
    await waitFor(() => expect(api.putRoomPart).toHaveBeenCalled());
    await userEvent.click(screen.getByRole("button", { name: "Cancel upload" }));
    await waitFor(() => expect(api.deleteRoomPart).toHaveBeenCalled());
    expect(api.deleteRoomPart.mock.calls).toEqual([["s-1", 2]]);
    expect(await screen.findByRole("button", { name: "End the recording here" })).toBeInTheDocument();
  });

  it("cancels a file an earlier page left half-sent", async () => {
    const part = { seq: 2, kind: "file", filename: "heist.m4a", bytes_received: 12, size: 25, closed_at: null };
    api.fetchRoomRecording.mockResolvedValue(room([MIC, part], 2));
    render(<RecordingUpload session={PLAYED} onChanged={vi.fn()} />);
    await userEvent.click(await screen.findByRole("button", { name: "Cancel upload" }));
    await waitFor(() => expect(api.deleteRoomPart).toHaveBeenCalledWith("s-1", 2));
  });
});
