import { act, render, screen, waitFor } from "@testing-library/react";
import VotingGrid from "./VotingGrid.jsx";
import * as availabilityApi from "../api/availability.js";

vi.mock("../api/sessions.js", () => ({
  deleteVote: vi.fn(),
  submitVote: vi.fn(),
}));

vi.mock("../api/availability.js", () => ({
  fetchCampaignAvailability: vi.fn(),
}));

function buildSession(overrides = {}) {
  return {
    id: "session-1",
    time_slots: [
      { id: "slot-1", proposed_time: "2026-08-04T19:00:00.000Z" },
      { id: "slot-2", proposed_time: "2026-08-05T19:00:00.000Z" },
    ],
    ...overrides,
  };
}

const members = [
  { user_id: "user-1", display_name: "Alice", role: "player" },
  { user_id: "user-2", display_name: "Bob", role: "player" },
];

const currentUser = { id: "user-1", display_name: "Alice" };

describe("VotingGrid — standing-availability overlay (#104)", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("does not call fetchCampaignAvailability when no campaignId is given", async () => {
    await act(async () => {
      render(
        <VotingGrid
          session={buildSession()}
          members={members}
          currentUser={currentUser}
          initialVotes={[]}
        />
      );
    });

    expect(availabilityApi.fetchCampaignAvailability).not.toHaveBeenCalled();
  });

  it("fetches campaign availability for each slot's proposed_time", async () => {
    availabilityApi.fetchCampaignAvailability.mockResolvedValue({
      times: [],
      members: [],
    });

    await act(async () => {
      render(
        <VotingGrid
          session={buildSession()}
          members={members}
          currentUser={currentUser}
          initialVotes={[]}
          campaignId="campaign-1"
        />
      );
    });

    await waitFor(() => {
      expect(availabilityApi.fetchCampaignAvailability).toHaveBeenCalledWith(
        "campaign-1",
        ["2026-08-04T19:00:00.000Z", "2026-08-05T19:00:00.000Z"],
        expect.objectContaining({ signal: expect.any(AbortSignal) })
      );
    });
  });

  it("shows a conflict indicator for a slot with an absent/unavailable member", async () => {
    availabilityApi.fetchCampaignAvailability.mockResolvedValue({
      times: ["2026-08-04T19:00:00.000Z", "2026-08-05T19:00:00.000Z"],
      members: [
        { user_id: "user-2", display_name: "Bob", verdicts: ["absent", "available"] },
      ],
    });

    render(
      <VotingGrid
        session={buildSession()}
        members={members}
        currentUser={currentUser}
        initialVotes={[]}
        campaignId="campaign-1"
      />
    );

    expect(await screen.findByText("⚠ 1 unavailable")).toBeInTheDocument();
  });

  it("does not show a conflict indicator for a slot with only available/unknown verdicts", async () => {
    availabilityApi.fetchCampaignAvailability.mockResolvedValue({
      times: ["2026-08-04T19:00:00.000Z", "2026-08-05T19:00:00.000Z"],
      members: [
        { user_id: "user-2", display_name: "Bob", verdicts: ["available", "unknown"] },
      ],
    });

    render(
      <VotingGrid
        session={buildSession()}
        members={members}
        currentUser={currentUser}
        initialVotes={[]}
        campaignId="campaign-1"
      />
    );

    // Let the effect settle before asserting the negative.
    await waitFor(() => expect(availabilityApi.fetchCampaignAvailability).toHaveBeenCalled());
    expect(screen.queryByText(/unavailable/)).not.toBeInTheDocument();
  });

  it("silently ignores a failed availability fetch (voting still renders)", async () => {
    availabilityApi.fetchCampaignAvailability.mockRejectedValue(new Error("boom"));

    await act(async () => {
      render(
        <VotingGrid
          session={buildSession()}
          members={members}
          currentUser={currentUser}
          initialVotes={[]}
          campaignId="campaign-1"
        />
      );
    });

    expect(screen.queryByText(/unavailable/)).not.toBeInTheDocument();
  });
});
