/**
 * Tests for the recurring session series API client (#98).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method/body.
 */

import { request } from "./client.js";
import {
  createSeries,
  deactivateSeries,
  detachSeriesFromSession,
  fetchCampaignSeries,
  updateSeries,
} from "./series.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("series API client", () => {
  it("fetches a campaign's series list", () => {
    fetchCampaignSeries("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/series", {});
  });

  it("creates a series with the given body", () => {
    const data = {
      cadence: "weekly",
      weekday: 1,
      time_of_day: "19:00",
      start_date: "2026-08-04",
      default_duration_minutes: 180,
    };
    createSeries("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/series", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("updates a series, defaulting scope handling to the caller's payload", () => {
    const data = { time_of_day: "20:00", scope: "future_all" };
    updateSeries("series-1", data);
    expect(request).toHaveBeenCalledWith("/api/series/series-1", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  });

  it("deactivates a series with cancel_future=true", () => {
    deactivateSeries("series-1", true);
    expect(request).toHaveBeenCalledWith("/api/series/series-1?cancel_future=true", {
      method: "DELETE",
    });
  });

  it("deactivates a series with cancel_future=false when not cancelling upcoming sessions", () => {
    deactivateSeries("series-1", false);
    expect(request).toHaveBeenCalledWith("/api/series/series-1?cancel_future=false", {
      method: "DELETE",
    });
  });

  it("detaches a session from its series", () => {
    detachSeriesFromSession("session-1");
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/detach-series", {
      method: "POST",
    });
  });
});
