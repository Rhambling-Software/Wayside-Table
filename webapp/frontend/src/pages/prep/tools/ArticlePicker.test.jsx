/** A search that failed is not one that found nothing (#1753). */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ArticlePicker } from "./ArticlePicker.jsx";
import { fetchLoreEntries } from "../../../api/campaigns.js";

vi.mock("../../../api/campaigns.js", () => ({ fetchLoreEntries: vi.fn() }));

it("says the search didn't answer, and asks again", async () => {
  fetchLoreEntries.mockRejectedValueOnce(new Error("network down")).mockResolvedValue([]);
  render(<ArticlePicker campaignId="c-1" label="About" value={null} onChange={() => {}} />);
  await userEvent.type(screen.getByRole("searchbox"), "tide");
  expect(await screen.findByRole("alert")).toHaveTextContent("The search didn’t answer.");
  expect(screen.queryByText(/No article matches/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText(/No article matches/)).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
