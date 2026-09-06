import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SessionRsvp from "./SessionRsvp.jsx";
import * as sessionsApi from "../api/sessions.js";

vi.mock("../api/sessions.js", () => ({
  fetchRsvps: vi.fn(),
  setMyRsvp: vi.fn(),
}));

function buildSession(overrides = {}) {
  return {
    id: "session-1",
    status: "confirmed",
    scheduling_mode: "direct",
    ...overrides,
  };
}

const ROSTER = [
  { user_id: "user-1", display_name: "Ada", status: null, responded_at: null },
  { user_id: "user-2", display_name: "Brin", status: "yes", responded_at: "2026-09-01T10:00:00Z" },
  { user_id: "user-3", display_name: "Cass", status: "no", responded_at: "2026-09-01T11:00:00Z" },
];

describe("SessionRsvp", () => {
  beforeEach(() => {
    sessionsApi.fetchRsvps.mockResolvedValue(ROSTER);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders on a confirmed session", async () => {
    render(<SessionRsvp session={buildSession()} currentUserId="user-1" />);

    expect(await screen.findByRole("heading", { name: "Are you in?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Yes" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Maybe" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No" })).toBeInTheDocument();
  });

  it("renders on a tentative session that is still proposed", async () => {
    render(
      <SessionRsvp
        session={buildSession({ status: "proposed", scheduling_mode: "tentative" })}
        currentUserId="user-1"
      />,
    );

    expect(await screen.findByRole("heading", { name: "Are you in?" })).toBeInTheDocument();
  });

  it.each([
    ["a vote-mode proposed session", { status: "proposed", scheduling_mode: "vote" }],
    ["a completed session", { status: "completed" }],
    ["a cancelled session", { status: "cancelled" }],
  ])("renders nothing for %s", (_name, overrides) => {
    const { container } = render(
      <SessionRsvp session={buildSession(overrides)} currentUserId="user-1" />,
    );

    expect(container).toBeEmptyDOMElement();
    expect(sessionsApi.fetchRsvps).not.toHaveBeenCalled();
  });

  it("shows the party's roster, including who has not answered", async () => {
    render(<SessionRsvp session={buildSession()} currentUserId="user-1" />);

    expect(await screen.findByText("Ada")).toBeInTheDocument();
    expect(screen.getByText("No answer")).toBeInTheDocument();
    expect(screen.getByText("Brin")).toBeInTheDocument();
    expect(screen.getByText("Cass")).toBeInTheDocument();
    expect(screen.getByText("2 of 3 answered")).toBeInTheDocument();
  });

  it("marks the signed-in member's own answer as selected", async () => {
    render(<SessionRsvp session={buildSession()} currentUserId="user-2" />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true");
    });
    expect(screen.getByRole("button", { name: "No" })).toHaveAttribute("aria-pressed", "false");
  });

  it("saves an RSVP and confirms inline without an alert", async () => {
    sessionsApi.setMyRsvp.mockResolvedValue({
      user_id: "user-1",
      display_name: "Ada",
      status: "yes",
      responded_at: "2026-09-02T10:00:00Z",
    });
    render(<SessionRsvp session={buildSession()} currentUserId="user-1" />);

    await userEvent.click(await screen.findByRole("button", { name: "Yes" }));

    await waitFor(() => {
      expect(sessionsApi.setMyRsvp).toHaveBeenCalledWith("session-1", "yes");
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Saved — you're in.");
    // The roster updates in place, so the answered tally moves too.
    expect(screen.getByText("3 of 3 answered")).toBeInTheDocument();
  });

  it("surfaces a save failure instead of claiming it saved", async () => {
    sessionsApi.setMyRsvp.mockRejectedValue(new Error("RSVPs are only open on confirmed or tentative sessions"));
    render(<SessionRsvp session={buildSession()} currentUserId="user-1" />);

    await userEvent.click(await screen.findByRole("button", { name: "Maybe" }));

    expect(
      await screen.findByText("RSVPs are only open on confirmed or tentative sessions"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
