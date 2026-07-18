/**
 * Tests for the attendance auto-fill proposals API client (#114).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method/body. Other `sessions.js`
 * exports predate this file and aren't retroactively covered here.
 */

import { request } from "./client.js";
import {
  applyAttendanceProposals,
  dismissAttendanceProposals,
  fetchAttendanceProposals,
} from "./sessions.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
  requestList: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("sessions API client — attendance auto-fill proposals (#114)", () => {
  it("fetches attendance proposals for a session", () => {
    fetchAttendanceProposals("session-1");
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals",
      {}
    );
  });

  it("passes an abort signal through to fetchAttendanceProposals", () => {
    const signal = new AbortController().signal;
    fetchAttendanceProposals("session-1", { signal });
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals",
      { signal }
    );
  });

  it("applies attendance proposals with a POST", () => {
    applyAttendanceProposals("session-1");
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals/apply",
      { method: "POST" }
    );
  });

  it("dismisses attendance proposals with a DELETE", () => {
    dismissAttendanceProposals("session-1");
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals",
      { method: "DELETE" }
    );
  });
});
