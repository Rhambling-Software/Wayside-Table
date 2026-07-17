import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SeriesManager from "./SeriesManager.jsx";
import * as seriesApi from "../api/series.js";

vi.mock("../api/series.js", () => ({
  fetchCampaignSeries: vi.fn(),
  updateSeries: vi.fn(),
  deactivateSeries: vi.fn(),
}));

function buildSeries(overrides = {}) {
  return {
    id: "series-1",
    campaign_id: "campaign-1",
    cadence: "weekly",
    weekday: 1, // Tuesday
    time_of_day: "19:00",
    start_date: "2026-08-04",
    until_date: null,
    count: null,
    default_duration_minutes: 180,
    title_template: null,
    active: true,
    ...overrides,
  };
}

describe("SeriesManager", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders nothing for non-GMs", () => {
    const { container } = render(
      <SeriesManager campaignId="campaign-1" isGm={false} timezone="America/Chicago" />
    );
    expect(container).toBeEmptyDOMElement();
    expect(seriesApi.fetchCampaignSeries).not.toHaveBeenCalled();
  });

  it("shows a human-readable summary of each series, with an inactive badge when deactivated", async () => {
    seriesApi.fetchCampaignSeries.mockResolvedValue([
      buildSeries(),
      buildSeries({ id: "series-2", active: false, cadence: "biweekly", weekday: 4, count: 6, until_date: null }),
    ]);

    render(<SeriesManager campaignId="campaign-1" isGm={true} timezone="America/Chicago" />);

    expect(
      await screen.findByText("Weekly on Tuesdays at 7:00 PM, 3h — open-ended")
    ).toBeInTheDocument();
    expect(
      screen.getByText("Every other week on Fridays at 7:00 PM, 3h — for 6 occurrences")
    ).toBeInTheDocument();
    expect(screen.getByText("inactive")).toBeInTheDocument();
  });

  it("shows an empty state when the campaign has no series", async () => {
    seriesApi.fetchCampaignSeries.mockResolvedValue([]);

    render(<SeriesManager campaignId="campaign-1" isGm={true} timezone="America/Chicago" />);

    expect(await screen.findByText(/No recurring series yet/)).toBeInTheDocument();
  });

  it("saves an edit with the selected scope", async () => {
    const user = userEvent.setup();
    seriesApi.fetchCampaignSeries.mockResolvedValue([buildSeries()]);
    seriesApi.updateSeries.mockResolvedValue(buildSeries({ default_duration_minutes: 240 }));

    render(<SeriesManager campaignId="campaign-1" isGm={true} timezone="America/Chicago" />);

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const durationInput = screen.getByLabelText("Duration (minutes)");
    await user.clear(durationInput);
    await user.type(durationInput, "240");

    await user.selectOptions(
      screen.getByLabelText("Apply to"),
      "future_all"
    );

    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(seriesApi.updateSeries).toHaveBeenCalledWith("series-1", expect.objectContaining({
      default_duration_minutes: 240,
      scope: "future_all",
      until_date: null,
      count: null,
    }));
  });

  it("deactivates a series and refreshes the list", async () => {
    const user = userEvent.setup();
    seriesApi.fetchCampaignSeries
      .mockResolvedValueOnce([buildSeries()])
      .mockResolvedValueOnce([buildSeries({ active: false })]);
    seriesApi.deactivateSeries.mockResolvedValue(null);

    render(<SeriesManager campaignId="campaign-1" isGm={true} timezone="America/Chicago" />);

    await user.click(await screen.findByRole("button", { name: "Deactivate" }));
    await user.click(screen.getByLabelText("Also cancel upcoming sessions"));
    await user.click(screen.getByRole("button", { name: "Confirm Deactivate" }));

    expect(seriesApi.deactivateSeries).toHaveBeenCalledWith("series-1", true);
    expect(await screen.findByText("inactive")).toBeInTheDocument();
  });
});
