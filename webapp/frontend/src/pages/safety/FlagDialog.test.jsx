import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FlagDialog } from "./FlagDialog.jsx";

describe("FlagDialog", () => {
  it("ties what went wrong to the box, beside what the box is for (#1754)", async () => {
    render(<FlagDialog open onClose={() => {}} campaignId="c1" gmNames={["Dana"]} />);
    const box = screen.getByRole("textbox", { name: "What you want to flag" });
    expect(box).toHaveAccessibleDescription(/^No name is stored with it\./);
    await userEvent.click(screen.getByRole("button", { name: "Send it" }));
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveAccessibleDescription(/^No name is stored with it\..*Write what you want to flag first\.$/);
  });
});
