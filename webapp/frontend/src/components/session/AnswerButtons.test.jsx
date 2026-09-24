/**
 * Yes, Maybe, No — the one answer control, wherever the question is asked
 * (#730).
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AnswerButtons from "./AnswerButtons.jsx";

it("is a named group of three, with the answer given pressed", () => {
  render(<AnswerButtons label="Could you make it?" pick="maybe" onPick={() => {}} />);
  const group = screen.getByRole("group", { name: "Could you make it?" });
  expect(group).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Maybe" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByRole("button", { name: "No" })).toHaveAttribute("aria-pressed", "false");
});

it("says which answer is being saved, and hands a press to the caller", async () => {
  const onPick = vi.fn();
  render(<AnswerButtons label="Are you in?" pick={null} saving="no" onPick={onPick} />);
  expect(screen.getByRole("button", { name: "No" })).toHaveAttribute("aria-busy", "true");
  await userEvent.click(screen.getByRole("button", { name: "Yes" }));
  expect(onPick).toHaveBeenCalledWith("yes");
});

it("takes a fuller name for each button where the label alone is ambiguous", () => {
  render(
    <AnswerButtons
      label="Your answer for Tue, Sep 23"
      pick="yes"
      onPick={() => {}}
      nameFor={(k) => `${k} for Tue, Sep 23`}
    />,
  );
  expect(screen.getByRole("button", { name: "yes for Tue, Sep 23" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});
