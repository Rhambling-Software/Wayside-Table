/**
 * Does this look right? (D96, #810's endpoints, #730), on its own: three
 * answers, the one given pressed, pressing it again takes it back, and a
 * question closed by the GM's approval reads the page again.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LooksRight from "./LooksRight.jsx";
import * as sessionsApi from "../../api/sessions.js";
import { ApiError } from "../../api/client.js";
import { playedSession } from "./testData.js";

vi.mock("../../api/sessions.js", () => ({
  setMyTranscriptFeedback: vi.fn(),
  clearMyTranscriptFeedback: vi.fn(),
}));

const session = (o = {}) => playedSession({ content_approved_at: null, ...o });

beforeEach(() => {
  vi.clearAllMocks();
});

it("asks with three answers, as pressed buttons in a named group", () => {
  render(<LooksRight session={session()} gmName="Dana" />);
  const group = screen.getByRole("group", { name: "Does this look right?" });
  expect(within(group).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "Accurate",
    "Some issues",
    "Wrong",
  ]);
  for (const b of within(group).getAllByRole("button")) expect(b).toHaveAttribute("aria-pressed", "false");
});

it("sends an answer, presses it, and says who reads it", async () => {
  sessionsApi.setMyTranscriptFeedback.mockResolvedValue({ rating: "wrong" });
  render(<LooksRight session={session()} gmName="Dana" />);
  await userEvent.click(screen.getByRole("button", { name: "Wrong" }));
  expect(sessionsApi.setMyTranscriptFeedback).toHaveBeenCalledWith("s-13", "wrong");
  await waitFor(() => expect(screen.getByRole("button", { name: "Wrong" })).toHaveAttribute("aria-pressed", "true"));
  expect(screen.getByText(/Answer saved\. Dana sees it before approving\./)).toBeInTheDocument();
});

it("takes an answer back when it is pressed again", async () => {
  sessionsApi.clearMyTranscriptFeedback.mockResolvedValue(null);
  render(<LooksRight session={session({ my_feedback: "accurate" })} gmName="Dana" />);
  await userEvent.click(screen.getByRole("button", { name: "Accurate" }));
  expect(sessionsApi.clearMyTranscriptFeedback).toHaveBeenCalledWith("s-13");
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Accurate" })).toHaveAttribute("aria-pressed", "false"),
  );
  expect(screen.queryByText(/Noted/)).not.toBeInTheDocument();
});

it("reads the page again when the question has closed", async () => {
  const onChanged = vi.fn(async () => {});
  sessionsApi.setMyTranscriptFeedback.mockRejectedValue(new ApiError("Approved", 409));
  render(<LooksRight session={session()} gmName="Dana" onChanged={onChanged} />);
  await userEvent.click(screen.getByRole("button", { name: "Accurate" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalled());
  expect(screen.queryByText("Wayside Table couldn’t save your answer")).not.toBeInTheDocument();
});
