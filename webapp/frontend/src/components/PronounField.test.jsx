/** The pronoun field (#1376): quick picks, and a set entered once in five forms. */

import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PronounField from "./PronounField.jsx";

function Harness({ start = "" }) {
  const [value, setValue] = useState(start);
  return <PronounField label="The character’s pronouns" value={value} onChange={setValue} />;
}

describe("PronounField", () => {
  it("fills the field from a quick pick, and the field stays free text", async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole("button", { name: "she/they" }));
    const field = screen.getByLabelText("The character’s pronouns");
    expect(field).toHaveValue("she/they");
    expect(screen.getByRole("button", { name: "she/they" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.clear(field);
    await userEvent.type(field, "any pronouns");
    expect(field).toHaveValue("any pronouns");
  });

  it("takes another set in all five forms and writes all five", async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole("button", { name: "Another set" }));
    const use = screen.getByRole("button", { name: "Use this set" });
    expect(use).toBeDisabled();
    for (const [label, form] of [
      ["They", "Xe"],
      ["Them", "xem"],
      ["Their", "xyr"],
      ["Theirs", "xyrs"],
    ]) {
      await userEvent.type(screen.getByLabelText(label), form);
    }
    expect(use).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Themselves"), "xemself");
    await userEvent.click(use);
    expect(screen.getByLabelText("The character’s pronouns")).toHaveValue("xe/xem/xyr/xyrs/xemself");
    expect(screen.queryByRole("button", { name: "Use this set" })).not.toBeInTheDocument();
  });

  it("offers nothing to pick when the field can't be edited", () => {
    render(<PronounField value="he/him" onChange={() => {}} disabled />);
    expect(screen.queryByRole("button", { name: "he/him" })).not.toBeInTheDocument();
  });
});
