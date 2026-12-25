/**
 * "Start a new campaign from this one" and "Save the setup as a file" (#125),
 * one dialog, with the server stubbed.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { CLONE_POLL_MS, StartFromThisDialog } from "./StartFromThisDialog.jsx";

const api = vi.hoisted(() => ({
  fetchCampaignSetup: vi.fn(),
  cloneCampaign: vi.fn(),
  saveSetupFile: vi.fn(),
  fetchImportJob: vi.fn(),
}));
vi.mock("../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const SETUP = {
  source_name: "The Amberwake Accord",
  groups: [
    {
      kind: "settlement",
      pages: [{ id: "p1", title: "Amberwake", kind: "settlement", audience: "table", default_ticked: true }],
    },
    {
      kind: "player_character",
      pages: [{ id: "p2", title: "Sera Vance", kind: "player_character", audience: "party", default_ticked: false }],
    },
  ],
  has_maps: true,
  map_count: 3,
  safety_entries: 2,
  packs: [{ id: "k1", name: "House rules" }],
  affirmation: { version: "v7", text: "I may copy these.", text_sha256: "abc" },
  members: { players: 4, gms: 1 },
};
const job = (status, more = {}) => ({ id: "job-1", kind: "clone", status, result: null, detail: null, ...more });

function renderDialog(mode = "clone") {
  const onClose = vi.fn();
  render(
    <MemoryRouter initialEntries={["/start"]}>
      <Routes>
        <Route
          path="/start"
          element={
            <StartFromThisDialog
              open
              campaign={{ id: "c1", name: "The Amberwake Accord" }}
              mode={mode}
              onClose={onClose}
            />
          }
        />
        <Route path="/campaigns/:id" element={<p>The new campaign</p>} />
      </Routes>
    </MemoryRouter>,
  );
  return { onClose };
}
const dialog = () => screen.findByRole("dialog", { name: /Start a new campaign from this one|Save the setup as a file/ });

beforeEach(() => {
  api.fetchCampaignSetup.mockResolvedValue(SETUP);
  api.cloneCampaign.mockResolvedValue(job("waiting"));
  api.saveSetupFile.mockResolvedValue(undefined);
});
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("Start from this one · what is ticked", () => {
  it("starts with the world ticked and the story so far not, in tick groups with legends", async () => {
    renderDialog();
    const d = await dialog();
    await within(d).findByRole("checkbox", { name: /Amberwake/ });
    expect(within(d).getByRole("checkbox", { name: "Amberwake" })).toBeChecked();
    expect(within(d).getByRole("checkbox", { name: "Sera Vance" })).not.toBeChecked();
    expect(within(d).getByRole("group", { name: "Settlements" })).toBeInTheDocument();
    expect(within(d).getByRole("group", { name: "Player Characters" })).toBeInTheDocument();
    expect(within(d).getByRole("checkbox", { name: "Maps (3)" })).not.toBeChecked();
  });

  it("ticks all and unticks all", async () => {
    renderDialog();
    const d = await dialog();
    await within(d).findByRole("checkbox", { name: "Amberwake" });
    await userEvent.click(within(d).getByRole("button", { name: "Tick all" }));
    expect(within(d).getByRole("checkbox", { name: "Sera Vance" })).toBeChecked();
    await userEvent.click(within(d).getByRole("button", { name: "Untick all" }));
    expect(within(d).getByRole("checkbox", { name: "Amberwake" })).not.toBeChecked();
    expect(within(d).getByRole("checkbox", { name: "Sera Vance" })).not.toBeChecked();
  });

  it("needs the affirmation before the packs go", async () => {
    renderDialog();
    const d = await dialog();
    await userEvent.type(await within(d).findByLabelText(/Name of the new campaign/), "Season two");
    expect(within(d).queryByText("I may copy these.")).toBeNull();
    await userEvent.click(within(d).getByRole("checkbox", { name: /content packs/ }));
    expect(within(d).getByText("I may copy these.")).toBeInTheDocument();
    const start = within(d).getByRole("button", { name: "Start the campaign" });
    expect(start).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(start);
    expect(api.cloneCampaign).not.toHaveBeenCalled();

    await userEvent.click(within(d).getByRole("checkbox", { name: "I affirm this" }));
    await userEvent.click(within(d).getByRole("button", { name: "Start the campaign" }));
    expect(api.cloneCampaign).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ include_packs: true, affirmed: true, affirmation_version: "v7" }),
    );
  });

  it("ticks Lines & Veils with Invite the same people, until the person chooses", async () => {
    renderDialog();
    const d = await dialog();
    const veils = await within(d).findByRole("checkbox", { name: "Lines & Veils (2 entries)" });
    const invite = within(d).getByRole("checkbox", { name: "Invite the same people (4 players, 1 GM)" });
    expect(veils).not.toBeChecked();
    await userEvent.click(invite);
    expect(veils).toBeChecked();
    await userEvent.click(invite);
    expect(veils).not.toBeChecked();
    // Chosen by hand, it stays as chosen.
    await userEvent.click(veils);
    await userEvent.click(invite);
    await userEvent.click(invite);
    expect(veils).toBeChecked();
  });

  it("leaves the clone-only choices out of the file", async () => {
    renderDialog("file");
    const d = await dialog();
    await within(d).findByRole("checkbox", { name: "Amberwake" });
    expect(within(d).queryByLabelText(/Name of the new campaign/)).toBeNull();
    expect(within(d).queryByRole("checkbox", { name: /content packs/ })).toBeNull();
    expect(within(d).queryByRole("checkbox", { name: /Invite the same people/ })).toBeNull();
    expect(within(d).getByRole("button", { name: "Save the file" })).toBeInTheDocument();
  });
});

describe("Start from this one · the footer", () => {
  it("keeps both buttons in one footer that stays in view, with the reason under them", async () => {
    renderDialog();
    const d = await dialog();
    await within(d).findByRole("checkbox", { name: /Amberwake/ });
    expect(d).toHaveClass("modal--foot");
    const foot = d.querySelector(".modal__acts");
    const cancel = within(foot).getByRole("button", { name: "Cancel" });
    const start = within(foot).getByRole("button", { name: "Start the campaign" });
    expect(cancel.compareDocumentPosition(start) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(foot).getByText("Give the new campaign a name.")).toBeInTheDocument();
  });
});

describe("Start from this one · going", () => {
  it("asks the server for the file with the ticked pages", async () => {
    const { onClose } = renderDialog("file");
    const d = await dialog();
    await within(d).findByRole("checkbox", { name: "Amberwake" });
    await userEvent.click(within(d).getByRole("checkbox", { name: "Maps (3)" }));
    await userEvent.click(within(d).getByRole("button", { name: "Save the file" }));
    await waitFor(() =>
      expect(api.saveSetupFile).toHaveBeenCalledWith(
        "c1",
        { pages: ["p1"], maps: true, include_safety: false },
        expect.stringMatching(/\.zip$/),
      ),
    );
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("shows the clone under way, then opens the new campaign", async () => {
    renderDialog();
    const d = await dialog();
    await userEvent.type(await within(d).findByLabelText(/Name of the new campaign/), "Season two");
    await userEvent.click(within(d).getByRole("button", { name: "Start the campaign" }));
    expect(api.cloneCampaign).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({
        name: "Season two",
        pages: ["p1"],
        maps: false,
        include_safety: false,
        invite_same_people: false,
      }),
    );
    expect(await within(d).findByText(/Waiting for its turn/)).toBeInTheDocument();

    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.fetchImportJob
      .mockResolvedValueOnce(job("working"))
      .mockResolvedValueOnce(job("done", { result: { id: "c9" } }));
    await act(async () => vi.advanceTimersByTimeAsync(CLONE_POLL_MS));
    expect(await screen.findByText(/Copying the setup/)).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(CLONE_POLL_MS));
    expect(await screen.findByText("The new campaign")).toBeInTheDocument();
  });

  async function cloneEnds(clone) {
    renderDialog();
    const d = await dialog();
    await userEvent.type(await within(d).findByLabelText(/Name of the new campaign/), "Season two");
    await userEvent.click(within(d).getByRole("button", { name: "Start the campaign" }));
    expect(await within(d).findByText(/Waiting for its turn/)).toBeInTheDocument();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.fetchImportJob.mockResolvedValueOnce(
      job("done", { result: { id: "c9", name: "Season two", clone } }),
    );
    await act(async () => vi.advanceTimersByTimeAsync(CLONE_POLL_MS));
  }

  it("says what did not come before it opens the new campaign", async () => {
    await cloneEnds({ packs_left_out: ["House rules"], invitations_failed: true });
    expect(await screen.findByText(/This content pack wasn’t copied: House rules/)).toBeInTheDocument();
    expect(screen.getByText(/The invitations weren’t made/)).toBeInTheDocument();
    expect(screen.queryByText("The new campaign")).not.toBeInTheDocument();
    vi.useRealTimers();
    await userEvent.click(screen.getByRole("button", { name: "Open the campaign" }));
    expect(await screen.findByText("The new campaign")).toBeInTheDocument();
  });

  it("opens the new campaign straight away when everything came", async () => {
    await cloneEnds({ packs_left_out: [], invitations_failed: false });
    expect(await screen.findByText("The new campaign")).toBeInTheDocument();
  });

  it("says plainly when another is under way", async () => {
    api.cloneCampaign.mockRejectedValue(Object.assign(new Error("busy"), { status: 429 }));
    renderDialog();
    const d = await dialog();
    await userEvent.type(await within(d).findByLabelText(/Name of the new campaign/), "Season two");
    await userEvent.click(within(d).getByRole("button", { name: "Start the campaign" }));
    expect(await within(d).findByText(/Another campaign is being copied or imported/)).toBeInTheDocument();
  });

  it("says why a clone that failed did, in the server's words", async () => {
    api.cloneCampaign.mockResolvedValue(job("working"));
    api.fetchImportJob.mockResolvedValue(job("failed", { detail: "The new campaign could not be made." }));
    renderDialog();
    const d = await dialog();
    await userEvent.type(await within(d).findByLabelText(/Name of the new campaign/), "Season two");
    await userEvent.click(within(d).getByRole("button", { name: "Start the campaign" }));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await act(async () => vi.advanceTimersByTimeAsync(CLONE_POLL_MS));
    expect(await within(d).findByText("The new campaign could not be made.")).toBeInTheDocument();
  });
});

it("shows a statement reworded since, unticked, and sends the new one (#1687)", async () => {
  const user = userEvent.setup();
  renderDialog();
  const box = await dialog();
  await user.type(await within(box).findByLabelText(/Name of the new campaign/), "Again");
  await user.click(within(box).getByLabelText(/content packs/));
  await user.click(within(box).getByLabelText("I affirm this"));
  api.cloneCampaign.mockRejectedValueOnce(
    Object.assign(new Error("Read it again."), { status: 422, body: { affirmation: { version: "v8", text: "New words." } } }),
  );
  await user.click(within(box).getByRole("button", { name: "Start the campaign" }));
  expect(await within(box).findByText("New words.")).toBeInTheDocument();
  expect(within(box).queryByText("I may copy these.")).toBeNull();
  expect(within(box).getByLabelText("I affirm this")).not.toBeChecked();
  await user.click(within(box).getByLabelText("I affirm this"));
  await user.click(within(box).getByRole("button", { name: "Start the campaign" }));
  await waitFor(() => expect(api.cloneCampaign).toHaveBeenCalledTimes(2));
  expect(api.cloneCampaign.mock.calls[1][1]).toMatchObject({ affirmed: true, affirmation_version: "v8" });
});
