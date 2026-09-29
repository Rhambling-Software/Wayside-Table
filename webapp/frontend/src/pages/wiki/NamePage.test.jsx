/**
 * NamePage — the bare name, afterwards (D72, IS-399; lane 8 PR P3).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import NamePage from "./NamePage.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchLoreByName: vi.fn(),
  setLoreNameTarget: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const TWO = {
  name: "Kettlebridge",
  pages: [
    { id: "e-town", title: "Kettlebridge (town)", entry_type: "settlement", summary: "A river town on the coast road." },
    { id: "e-boat", title: "Kettlebridge (boat)", entry_type: "artifact", summary: "The barge the party bought." },
  ],
};

function renderAt(role = "gm") {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: role }]);
  render(
    <MemoryRouter initialEntries={["/campaigns/c1/wiki/name/Kettlebridge"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/name/:title" element={<NamePage />} />
        <Route path="/campaigns/:id/wiki/:entryId" element={<p>The page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("NamePage (D72)", () => {
  it("lists every page the name could mean, each with its kind", async () => {
    api.fetchLoreByName.mockResolvedValue(TWO);
    renderAt("player");
    expect(await screen.findByRole("heading", { name: "Kettlebridge" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Kettlebridge (town)" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-town");
    expect(screen.getByRole("link", { name: "Kettlebridge (boat)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /open this one/ })).not.toBeInTheDocument();
  });

  it("lets a GM point the bare name at one of them", async () => {
    api.fetchLoreByName.mockResolvedValue(TWO);
    api.setLoreNameTarget.mockResolvedValue({ name: "Kettlebridge", entry_id: "e-town" });
    renderAt("gm");
    const buttons = await screen.findAllByRole("button", { name: "Make “Kettlebridge” open this one" });
    await userEvent.click(buttons[0]);
    await waitFor(() => expect(api.setLoreNameTarget).toHaveBeenCalledWith("c1", "Kettlebridge", "e-town"));
    expect(await screen.findByText("“Kettlebridge” opens this page now.")).toBeInTheDocument();
  });

  it("opens the one page straight away when only one is this reader's", async () => {
    api.fetchLoreByName.mockResolvedValue({ name: "Kettlebridge", pages: [TWO.pages[0]] });
    renderAt("player");
    expect(await screen.findByText("The page")).toBeInTheDocument();
  });

  it("offers to start the page when the name means nothing yet", async () => {
    api.fetchLoreByName.mockRejectedValue(Object.assign(new Error("No page has that name."), { status: 404 }));
    renderAt("player");
    expect(await screen.findByRole("link", { name: "Start writing it" })).toHaveAttribute(
      "href",
      "/campaigns/c1/wiki/new?title=Kettlebridge",
    );
  });
});
