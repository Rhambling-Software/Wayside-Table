/**
 * `/campaigns/:id/prep`: the next session's sheet, or "No session to prep"
 * (PR-026).
 */

import { render, screen } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import NextSheet from "./NextSheet.jsx";
import * as campaignsApi from "../../api/campaigns.js";
import * as sessionsApi from "../../api/sessions.js";

vi.mock("../../api/campaigns.js", () => ({ fetchCampaigns: vi.fn() }));
vi.mock("../../api/sessions.js", () => ({ fetchSessions: vi.fn() }));

const CAMPAIGN = { id: "c-1", name: "The Amberwake Accord", my_role: "gm", prep_session: null };

function renderAt(path = "/campaigns/c-1/prep") {
  const router = createMemoryRouter(
    [
      { path: "/campaigns/:id/prep", element: <NextSheet /> },
      { path: "/sessions/:id/prep", element: <p>The sheet</p> },
      { path: "/campaigns/:id/sessions/new", element: <p>New session</p> },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionsApi.fetchSessions.mockResolvedValue([
    { id: "s-12", number: 12, status: "completed" },
    { id: "s-13", number: 13, status: "completed" },
  ]);
});

it("goes to the next session's sheet", async () => {
  campaignsApi.fetchCampaigns.mockResolvedValue([
    { ...CAMPAIGN, prep_session: { id: "s-14", number: 14, title: null } },
  ]);
  const router = renderAt();
  expect(await screen.findByText("The sheet")).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/sessions/s-14/prep");
});

it("says there is no session to prep, and offers to propose one (PR-026)", async () => {
  campaignsApi.fetchCampaigns.mockResolvedValue([CAMPAIGN]);
  renderAt();
  expect(await screen.findByRole("heading", { name: "No session to prep" })).toBeInTheDocument();
  expect(screen.getByText("Nothing is on the calendar after Session 13.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Propose the next session/ })).toHaveAttribute(
    "href",
    "/campaigns/c-1/sessions/new",
  );
  // IS-354: Planning's For later, where the tools keep what they make.
  expect(screen.getByRole("link", { name: "Plan without a date" })).toHaveAttribute(
    "href",
    "/campaigns/c-1/planning#later",
  );
});

it("stops a player who followed a link (D65)", async () => {
  campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "player" }]);
  renderAt();
  expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
  expect(screen.getByText(/it is where a GM gets each session ready\./)).toBeInTheDocument();
  expect(sessionsApi.fetchSessions).not.toHaveBeenCalled();
});
