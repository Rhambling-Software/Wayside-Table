/**
 * Tests for the availability API client (#104).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method/body.
 */

import { request } from "./client.js";
import {
  createMyAbsence,
  deleteMyAbsence,
  fetchCampaignAvailability,
  fetchMyAbsences,
  fetchMyAvailability,
  replaceMyAvailability,
} from "./availability.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("availability API client", () => {
  it("fetches the caller's weekly availability", () => {
    fetchMyAvailability();
    expect(request).toHaveBeenCalledWith("/api/me/availability", {});
  });

  it("replaces the caller's weekly availability with the full window set", () => {
    const windows = [
      { weekday: 0, start_time: "18:00", end_time: "22:00" },
      { weekday: 2, start_time: "19:00", end_time: "23:00" },
    ];
    replaceMyAvailability(windows);
    expect(request).toHaveBeenCalledWith("/api/me/availability", {
      method: "PUT",
      body: JSON.stringify({ windows }),
    });
  });

  it("fetches the caller's absences", () => {
    fetchMyAbsences();
    expect(request).toHaveBeenCalledWith("/api/me/absences", {});
  });

  it("creates an absence with the given body", () => {
    const data = { start_date: "2026-08-01", end_date: "2026-08-10", note: "Vacation" };
    createMyAbsence(data);
    expect(request).toHaveBeenCalledWith("/api/me/absences", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("deletes an absence by id", () => {
    deleteMyAbsence("absence-1");
    expect(request).toHaveBeenCalledWith("/api/me/absences/absence-1", {
      method: "DELETE",
    });
  });

  it("fetches campaign availability with repeated times params", () => {
    fetchCampaignAvailability("campaign-1", [
      "2026-08-04T19:00:00.000Z",
      "2026-08-05T19:00:00.000Z",
    ]);
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/availability?times=2026-08-04T19%3A00%3A00.000Z&times=2026-08-05T19%3A00%3A00.000Z",
      {}
    );
  });

  it("passes through options (e.g. AbortSignal) on campaign availability", () => {
    const controller = new AbortController();
    fetchCampaignAvailability("campaign-1", ["2026-08-04T19:00:00.000Z"], {
      signal: controller.signal,
    });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/availability?times=2026-08-04T19%3A00%3A00.000Z",
      { signal: controller.signal }
    );
  });
});
