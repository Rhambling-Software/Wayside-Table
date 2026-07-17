/**
 * Tests for the calendar feed API client (issue #107 Phase A).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method.
 */

import { request } from "./client.js";
import {
  fetchMyCalendarFeed,
  generateMyCalendarFeed,
  revokeMyCalendarFeed,
} from "./calendar.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("calendar feed API client", () => {
  it("fetches the caller's current calendar feed state", () => {
    fetchMyCalendarFeed();
    expect(request).toHaveBeenCalledWith("/api/me/calendar-feed");
  });

  it("generates (or rotates) the calendar feed token via POST", () => {
    generateMyCalendarFeed();
    expect(request).toHaveBeenCalledWith("/api/me/calendar-feed", {
      method: "POST",
    });
  });

  it("revokes the calendar feed via DELETE", () => {
    revokeMyCalendarFeed();
    expect(request).toHaveBeenCalledWith("/api/me/calendar-feed", {
      method: "DELETE",
    });
  });
});
