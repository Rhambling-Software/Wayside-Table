/**
 * Settings → Archive, export & delete (CAMP-17), with the server stubbed.
 *
 * The most destructive section in the product, so the tests lead with the
 * guard: the typed confirmation refuses a near miss and takes only the exact
 * name, and a delete that fails says so and leaves the page usable. Then who
 * sees what — the owner's parts are absent for a GM who is not the owner, and
 * the GM's export is absent for an owner who is not a GM — because the page
 * must agree with the endpoints' guards (`require_gm`, `require_owner`). Then
 * what it claims: the bin and its thirty days are the server's, not the
 * drawing's.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsArchive from "./CampaignSettingsArchive.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  archiveCampaign: vi.fn(),
  restoreCampaign: vi.fn(),
  deleteCampaign: vi.fn(),
  exportCampaign: vi.fn(),
  fetchCampaignSetup: vi.fn(),
}));
const auth = vi.hoisted(() => ({ user: { id: "u-dana", display_name: "Dana Whitlock", is_admin: false } }));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

const CAMPAIGN = "c1";
const NAME = "The Amberwake Accord";
const campaign = (over = {}) => ({
  id: CAMPAIGN,
  name: NAME,
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  is_owner: true,
  is_archived: false,
  archived_at: null,
  trash_retention_days: 30,
  ...over,
});
const broke = () => Object.assign(new Error("Internal Server Error: IntegrityError"), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/archive`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/archive" element={<CampaignSettingsArchive />} />
        <Route path="/dashboard" element={<p>Home</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
const asPlayer = () => api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);

async function openDelete() {
  await userEvent.click(await screen.findByRole("button", { name: "Delete the campaign…" }));
  return screen.getByRole("dialog", { name: `Delete ${NAME}?` });
}

beforeEach(() => {
  auth.user = { id: "u-dana", display_name: "Dana Whitlock", is_admin: false };
  asGm();
  api.fetchCampaign.mockResolvedValue(campaign());
  api.archiveCampaign.mockResolvedValue({
    ...campaign({ is_archived: true, archived_at: "2026-08-02T18:00:00Z" }),
    silenced_future_sessions: 2,
  });
  api.restoreCampaign.mockResolvedValue(campaign());
  api.deleteCampaign.mockResolvedValue(null);
  api.exportCampaign.mockResolvedValue(undefined);
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── Deleting (IS-012, CA-024, CA-198–CA-202) ─────────────────────────────── */

describe("Archive, export & delete · deleting takes the typed name", () => {
  it("says what goes, and what can be had back and for how long", async () => {
    renderPage();
    const dialog = await openDelete();
    expect(dialog).toHaveTextContent(
      "This takes every session with it, and their recordings, transcripts and summaries; every wiki article; every note; every loot and XP entry; and the campaign itself.",
    );
    // The server's bin (#405): trashed, not dropped, for its default thirty days.
    expect(dialog).toHaveTextContent(
      "You have 30 days to change your mind. Until then it stays in the trash on Home, and you can restore it. After that, Quest Board deletes it permanently.",
    );
    expect(dialog).toHaveTextContent(`Type ${NAME} to confirm`);
  });

  it("says what the server's grace period actually is, not a fixed thirty", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ trash_retention_days: 14 }));
    renderPage();
    const dialog = await openDelete();
    expect(dialog).toHaveTextContent("You have 14 days to change your mind.");
    expect(screen.getByText(/a deleted one is gone after 14 days/)).toBeInTheDocument();
  });

  it("refuses a near miss and takes the exact name", async () => {
    renderPage();
    const dialog = await openDelete();
    const del = () => within(dialog).getByRole("button", { name: /Delete campaign|Deleting…/ });
    const field = within(dialog).getByRole("textbox");

    for (const miss of ["The Amberwake", "the amberwake accord", "The Amberwake Accord.", "The  Amberwake Accord"]) {
      await userEvent.clear(field);
      await userEvent.type(field, miss);
      expect(del()).toHaveAttribute("aria-disabled", "true");
      await userEvent.click(del());
    }
    expect(api.deleteCampaign).not.toHaveBeenCalled();

    await userEvent.clear(field);
    await userEvent.type(field, NAME);
    expect(del()).not.toHaveAttribute("aria-disabled");
    await userEvent.click(del());

    expect(api.deleteCampaign).toHaveBeenCalledWith(CAMPAIGN, NAME);
    expect(await screen.findByText("Home")).toBeInTheDocument();
  });

  it("says so when the delete fails, changes nothing, and leaves the page usable", async () => {
    api.deleteCampaign.mockRejectedValue(broke());
    renderPage();
    const dialog = await openDelete();
    await userEvent.type(within(dialog).getByRole("textbox"), NAME);
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete campaign" }));

    expect(
      await within(dialog).findByText("Quest Board couldn’t delete the campaign: the server didn’t answer. Nothing changed. Try again."),
    ).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("IntegrityError");
    // Still on the page, and both ways out still work.
    expect(screen.queryByText("Home")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Delete campaign" })).not.toHaveAttribute("aria-disabled");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(dialog).not.toHaveAttribute("open"));
    expect(screen.getByRole("button", { name: "Archive campaign" })).toBeInTheDocument();
  });

  it("offers a copy inside the dialog, and Delete stays off while it is made (CA-200)", async () => {
    let done;
    api.exportCampaign.mockReturnValue(new Promise((r) => (done = r)));
    renderPage();
    const dialog = await openDelete();
    await userEvent.click(within(dialog).getByRole("button", { name: "Export the campaign" }));

    expect(within(dialog).getByRole("button", { name: "Exporting…" })).toHaveAttribute("aria-busy", "true");
    expect(within(dialog).getByRole("button", { name: "Delete campaign" })).toHaveAttribute("aria-disabled", "true");
    expect(api.exportCampaign).toHaveBeenCalledWith(CAMPAIGN, NAME);
    done();
    expect(await within(dialog).findByRole("button", { name: "Export the campaign" })).toBeInTheDocument();
  });

  it("forgets what was typed when it is closed and opened again", async () => {
    renderPage();
    let dialog = await openDelete();
    await userEvent.type(within(dialog).getByRole("textbox"), NAME);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    dialog = await openDelete();
    expect(within(dialog).getByRole("textbox")).toHaveValue("");
  });
});

/* ── Archiving (CA-023) ───────────────────────────────────────────────────── */

describe("Archive, export & delete · putting it away", () => {
  it("asks, saying what changes and that it can be undone, then says when it was put away", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Archive campaign" }));
    const dialog = screen.getByRole("dialog", { name: `Archive ${NAME}?` });
    expect(dialog).toHaveTextContent("Nothing is deleted, everyone can still read it, and you can restore it any time");
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive campaign" }));

    expect(api.archiveCampaign).toHaveBeenCalledWith(CAMPAIGN);
    expect(await screen.findByText(/^Archived on /)).toBeInTheDocument();
    // What archiving silenced, from the server's own count (#479).
    expect(screen.getByText(/The 2 sessions already on the calendar stay there/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive campaign" })).toBeNull();
    expect(screen.getByRole("button", { name: "Restore campaign" })).toBeInTheDocument();
  });

  it("says so when archiving fails, and nothing changes", async () => {
    api.archiveCampaign.mockRejectedValue(broke());
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Archive campaign" }));
    const dialog = screen.getByRole("dialog", { name: `Archive ${NAME}?` });
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive campaign" }));
    expect(await within(dialog).findByText("Quest Board couldn’t archive the campaign. Nothing changed. Try again.")).toBeInTheDocument();
  });

  it("brings an archived campaign back", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ is_archived: true, archived_at: "2026-08-02T18:00:00Z" }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Restore campaign" }));
    expect(api.restoreCampaign).toHaveBeenCalledWith(CAMPAIGN);
    expect(await screen.findByRole("button", { name: "Archive campaign" })).toBeInTheDocument();
  });
});

/* ── Exporting (CA-022) ───────────────────────────────────────────────────── */

describe("Archive, export & delete · a copy of everything", () => {
  it("makes the copy, and cannot be pressed twice while it does", async () => {
    let done;
    api.exportCampaign.mockReturnValue(new Promise((r) => (done = r)));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Export the campaign" }));
    const busy = screen.getByRole("button", { name: "Exporting…" });
    expect(busy).toHaveAttribute("aria-busy", "true");
    await userEvent.click(busy);
    expect(api.exportCampaign).toHaveBeenCalledTimes(1);
    done();
    expect(await screen.findByRole("button", { name: "Export the campaign" })).toBeInTheDocument();
  });

  it("says plainly what the copy leaves out", async () => {
    renderPage();
    expect(await screen.findByText(/Recordings and content packs aren’t in it\./)).toBeInTheDocument();
  });

  it("says so when the copy is not made, with Try again", async () => {
    api.exportCampaign.mockRejectedValueOnce(broke());
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Export the campaign" }));
    const err = await screen.findByText("Quest Board couldn’t export the campaign. Nothing changed.");
    expect(err.closest("p")).not.toHaveTextContent("IntegrityError");
    await userEvent.click(within(err.closest("p")).getByRole("button", { name: "Try again" }));
    expect(api.exportCampaign).toHaveBeenCalledTimes(2);
  });
});

/* ── Whose each part is (IS-199, #644) ────────────────────────────────────── */

describe("Archive, export & delete · whose each part is", () => {
  it("gives a GM who is not the owner the export, and says whose the rest is — nothing more", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false }));
    renderPage();

    expect(await screen.findByRole("button", { name: "Export the campaign" })).toBeInTheDocument();
    expect(
      screen.getByText(/Archiving and deleting the campaign are Dana Whitlock’s, as its owner\./),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive campaign" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete the campaign…" })).toBeNull();
    expect(screen.queryByText("End it")).toBeNull();
  });

  it("gives an owner who is not a GM archive and delete, and no export (#644)", async () => {
    asPlayer();
    renderPage();

    expect(await screen.findByRole("button", { name: "Archive campaign" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete the campaign…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Export the campaign" })).toBeNull();
  });

  it("lets an administrator who runs the table restore an archived campaign they do not own", async () => {
    auth.user = { ...auth.user, id: "u-priya", is_admin: true };
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false, is_archived: true }));
    renderPage();
    expect(await screen.findByRole("button", { name: "Restore campaign" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete the campaign…" })).toBeNull();
  });

  it("stops a player who owns nothing at the door", async () => {
    asPlayer();
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false }));
    renderPage();
    expect(await screen.findByText("Only the GM can open this section.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export|Archive|Delete/ })).toBeNull();
  });
});

describe("Archive · starting another from this one (#125)", () => {
  it("offers both ways to a GM, and both open the one dialog", async () => {
    api.fetchCampaignSetup.mockResolvedValue({
      source_name: NAME,
      groups: [],
      has_maps: false,
      map_count: 0,
      safety_entries: 0,
      packs: [],
      affirmation: { version: "v1", text: "x", text_sha256: "y" },
      members: { players: 0, gms: 0 },
    });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Save the setup as a file…" }));
    expect(await screen.findByRole("dialog", { name: "Save the setup as a file" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Start a new campaign from this one…" }));
    expect(await screen.findByRole("dialog", { name: "Start a new campaign from this one" })).toBeInTheDocument();
  });

  it("offers neither to an owner who does not run it", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
    renderPage();
    await screen.findByRole("button", { name: "Delete the campaign…" });
    expect(screen.queryByRole("button", { name: "Save the setup as a file…" })).toBeNull();
  });
});
