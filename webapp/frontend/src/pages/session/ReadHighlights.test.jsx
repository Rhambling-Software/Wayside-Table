/**
 * Highlights as everybody reads them (SE-104, SE-105, SE-111, #730), on its
 * own: a quote and who said it, a moment and when, a GM's draft marked, and
 * the loading and failure lines.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ReadHighlights from "./ReadHighlights.jsx";
import { HIGHLIGHTS } from "./testData.js";

const done = (result) => ({ status: "done", result });

it("gives a quote its speaker and a moment its place on the clock", () => {
  render(<ReadHighlights read={done(HIGHLIGHTS)} />);
  expect(screen.getByText(/filing system/).closest("blockquote")).toHaveTextContent("— Nix Tallow");
  expect(screen.getByText(/The whole table went quiet/)).toHaveTextContent("at 2:41");
  expect(screen.queryByText(/Draft/)).not.toBeInTheDocument();
});

it("marks a draft the table cannot see yet", () => {
  render(<ReadHighlights read={done([{ ...HIGHLIGHTS[0], approved: false }])} />);
  expect(screen.getByText("Draft until a GM approves the summary")).toBeInTheDocument();
});

it("says it is loading", () => {
  render(<ReadHighlights read={{ status: "busy" }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading highlights…");
});

it("says when they wouldn’t load, that the rest is fine, and tries again", async () => {
  const retry = vi.fn();
  render(<ReadHighlights read={{ status: "failed", retry }} />);
  expect(screen.getByRole("alert")).toHaveTextContent("Wayside Table couldn’t load the highlightsThe rest of the page is fine.");
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalled();
});
