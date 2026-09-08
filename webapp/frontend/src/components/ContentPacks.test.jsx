/**
 * ContentPacks — the properties that make this screen safe to ship (#553).
 *
 * The affirmation is the point of most of these. Quest Board holds no game
 * content of its own; every pack exists because a person said they were
 * allowed to load it, so the tests below pin the three ways that can go wrong:
 * the text must be the server's (never a copy in the bundle), the box must gate
 * the button, and a wording change mid-page must re-arm the box with the *new*
 * text rather than silently accepting agreement to the old one.
 *
 * The wire shapes — multipart for a file, JSON for a URL — are covered in
 * `src/api/contentPacks.test.js`, where the client is what's under test; here
 * we check the component hands the api module the right arguments, the
 * affirmation version among them.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import ContentPacks from "./ContentPacks.jsx";
import * as packsApi from "../api/contentPacks.js";
import * as systemsApi from "../api/gameSystems.js";

vi.mock("../api/contentPacks.js", () => ({
  affirmationFromError: vi.fn(),
  deletePack: vi.fn(),
  disablePack: vi.fn(),
  enablePack: vi.fn(),
  exportPackUrl: vi.fn(),
  fetchAffirmation: vi.fn(),
  fetchFormats: vi.fn(),
  getPack: vi.fn(),
  importCampaignPack: vi.fn(),
  importInstancePack: vi.fn(),
  importStarter: vi.fn(),
  listPacks: vi.fn(),
  listStarters: vi.fn(),
}));

vi.mock("../api/gameSystems.js", () => ({ fetchGameSystems: vi.fn() }));

const AFFIRMATION = {
  version: "2026-09",
  text: "I confirm that I am allowed to load this content into Quest Board.",
  text_sha256: "abc",
};

function buildPack(overrides = {}) {
  return {
    id: "pack-1",
    scope: "instance",
    campaign_id: null,
    system_id: "sys-1",
    system_key: "dnd5e",
    key: "emberhollow-bestiary",
    name: "Emberhollow Bestiary",
    version: "1.0",
    publisher: null,
    description: null,
    language: "en",
    format: "questboard",
    source: { filename: "emberhollow.qbpack", sha256: "…", bytes: 2048 },
    licence: {
      id: "cc-by-4.0",
      name: "CC BY 4.0",
      url: "https://example.com/licence",
      notice: "Emberhollow is shared under the Emberhollow Open Terms.",
      redistributable: true,
    },
    counts: { records: 142, by_kind: { creature: 120, spell: 22 }, warnings: 0 },
    status: "active",
    status_detail: null,
    default_visibility: "members",
    affirmation: { version: "2026-09" },
    imported_by: "user-1",
    imported_at: "2026-09-05T12:00:00Z",
    created_at: "2026-09-05T12:00:00Z",
    updated_at: "2026-09-05T12:00:00Z",
    disabled_at: null,
    disabled_by: null,
    ...overrides,
  };
}

/** A 422 shaped as the backend sends it: `detail` is an object, not a string. */
function affirmationError(text, version = "2027-01") {
  const err = Object.assign(new Error("[object Object]"), {
    status: 422,
    body: {
      detail: {
        message: "The affirmation has changed since this page was loaded.",
        affirmation_version: version,
        affirmation_text: text,
      },
    },
  });
  packsApi.affirmationFromError.mockImplementation((thrown) =>
    thrown === err
      ? {
          version,
          text,
          message: "The affirmation has changed since this page was loaded.",
        }
      : null,
  );
  return err;
}

beforeEach(() => {
  vi.clearAllMocks();
  packsApi.affirmationFromError.mockReturnValue(null);
  packsApi.fetchAffirmation.mockResolvedValue(AFFIRMATION);
  packsApi.fetchFormats.mockResolvedValue([
    { id: "questboard", name: "Quest Board pack", extensions: [".qbpack"] },
  ]);
  packsApi.listPacks.mockResolvedValue([]);
  packsApi.listStarters.mockResolvedValue([]);
  packsApi.exportPackUrl.mockImplementation(
    (packId) => `/api/admin/content-packs/${packId}/export`,
  );
  systemsApi.fetchGameSystems.mockResolvedValue([
    { id: "sys-1", key: "dnd5e", name: "Dungeons & Dragons 5e", short_name: "D&D 5e" },
  ]);
});

/** Render and wait for the affirmation, which every import path needs. */
async function renderPacks(props = {}) {
  const view = render(<ContentPacks scope="instance" isAdmin {...props} />);
  // findAll, not find: the starters section carries its own copy of the same
  // text, so a screen with starters on it has two.
  await screen.findAllByTestId("affirmation-text");
  return view;
}

// ── The affirmation ───────────────────────────────────────────────────────────

describe("the affirmation", () => {
  it("shows the server's text, verbatim, and gates Import on the box", async () => {
    const user = userEvent.setup();
    await renderPacks();

    // Not a copy in the bundle: what is read has to be what the server hashes.
    expect(screen.getByTestId("affirmation-text")).toHaveTextContent(AFFIRMATION.text);
    expect(packsApi.fetchAffirmation).toHaveBeenCalled();

    const submit = screen.getByRole("button", { name: "Import pack" });
    const box = screen.getByLabelText(/I affirm the statement above/);
    expect(submit).toBeDisabled();

    await user.upload(
      screen.getByLabelText("Pack file"),
      new File(["{}"], "bestiary.qbpack"),
    );
    // A file is not enough — the claim is the gate.
    expect(submit).toBeDisabled();

    await user.click(box);
    expect(submit).toBeEnabled();
  });

  it("re-arms the box with the new wording when the server answers 422", async () => {
    const user = userEvent.setup();
    await renderPacks();
    const err = affirmationError("Newly reworded affirmation.");
    packsApi.importInstancePack.mockRejectedValue(err);

    await user.upload(
      screen.getByLabelText("Pack file"),
      new File(["{}"], "bestiary.qbpack"),
    );
    await user.click(screen.getByLabelText(/I affirm the statement above/));
    await user.click(screen.getByRole("button", { name: "Import pack" }));

    // The new text, from the refusal — nobody had to reload and guess.
    await waitFor(() =>
      expect(screen.getByTestId("affirmation-text")).toHaveTextContent(
        "Newly reworded affirmation.",
      ),
    );
    expect(screen.getByLabelText(/I affirm the statement above/)).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Import pack" })).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The affirmation has changed since this page was loaded.",
    );
    // The file is still selected: a refused import stays on the form.
    expect(screen.getByLabelText("Pack file").files[0].name).toBe("bestiary.qbpack");
  });
});

// ── Importing ─────────────────────────────────────────────────────────────────

describe("importing", () => {
  it("sends the file and the affirmation version, then shows the warnings", async () => {
    const user = userEvent.setup();
    await renderPacks();
    const file = new File(["{}"], "bestiary.qbpack");
    packsApi.importInstancePack.mockResolvedValue({
      pack: buildPack(),
      warnings: ["Hollow King: 'Armor Class' must be at most 40"],
      mode: "sync",
    });

    await user.upload(screen.getByLabelText("Pack file"), file);
    await user.selectOptions(
      screen.getByLabelText("Game system for this pack"),
      "dnd5e",
    );
    await user.click(screen.getByLabelText(/I affirm the statement above/));
    await user.click(screen.getByRole("button", { name: "Import pack" }));

    await waitFor(() => expect(packsApi.importInstancePack).toHaveBeenCalled());
    expect(packsApi.importInstancePack).toHaveBeenCalledWith({
      file,
      url: null,
      systemKey: "dnd5e",
      format: "",
      defaultVisibility: "",
      affirmed: true,
      affirmationVersion: "2026-09",
    });

    expect(
      await screen.findByText("Imported Emberhollow Bestiary."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Hollow King: 'Armor Class' must be at most 40/),
    ).toBeInTheDocument();
    // Affirming is per import, not per visit.
    expect(screen.getByLabelText(/I affirm the statement above/)).not.toBeChecked();
  });

  it("imports a URL through the campaign's own route when scoped to one", async () => {
    const user = userEvent.setup();
    packsApi.importCampaignPack.mockResolvedValue({
      pack: buildPack({ name: "House Rules" }),
      warnings: [],
      mode: "queued",
    });
    await renderPacks({ scope: "campaign", campaignId: "camp-1", isAdmin: false });

    await user.click(screen.getByLabelText("From a URL"));
    await user.type(
      screen.getByLabelText("Pack URL"),
      "https://example.com/pack.qbpack",
    );
    await user.click(screen.getByLabelText(/I affirm the statement above/));
    await user.click(screen.getByRole("button", { name: "Import pack" }));

    await waitFor(() => expect(packsApi.importCampaignPack).toHaveBeenCalled());
    expect(packsApi.importCampaignPack).toHaveBeenCalledWith("camp-1", {
      file: null,
      url: "https://example.com/pack.qbpack",
      systemKey: "",
      format: "",
      defaultVisibility: "",
      affirmed: true,
      affirmationVersion: "2026-09",
    });
    // A queued import says so, because there is nothing in the list yet.
    expect(
      await screen.findByText(/House Rules is importing in the background/),
    ).toBeInTheDocument();
  });

  it("keeps a failed import on the form, with the reason", async () => {
    const user = userEvent.setup();
    await renderPacks();
    packsApi.importInstancePack.mockRejectedValue(
      Object.assign(new Error("That file is not a pack Quest Board can read."), {
        status: 400,
      }),
    );

    await user.upload(
      screen.getByLabelText("Pack file"),
      new File(["nope"], "notes.txt"),
    );
    await user.click(screen.getByLabelText(/I affirm the statement above/));
    await user.click(screen.getByRole("button", { name: "Import pack" }));

    expect(
      await screen.findByText("That file is not a pack Quest Board can read."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Pack file").files[0].name).toBe("notes.txt");
    expect(screen.getByLabelText(/I affirm the statement above/)).toBeChecked();
  });
});

// ── The list ──────────────────────────────────────────────────────────────────

describe("the pack list", () => {
  it("says what a pack is, who imported it, and offers its licence notice", async () => {
    packsApi.listPacks.mockResolvedValue([buildPack()]);
    await renderPacks({ importerNames: { "user-1": "Ada" } });

    const row = await screen.findByTestId("content-pack-row");
    expect(within(row).getByText("Emberhollow Bestiary")).toBeInTheDocument();
    expect(
      within(row).getByText(/dnd5e · questboard · 142 records · 120 creature, 22 spell/),
    ).toBeInTheDocument();
    expect(within(row).getByText("Active")).toBeInTheDocument();
    expect(within(row).getByText(/Licence: CC BY 4.0/)).toBeInTheDocument();
    expect(within(row).getByText(/Imported by Ada/)).toBeInTheDocument();
    // The notice is attribution the licence requires be carried — behind a
    // disclosure, but present.
    expect(
      within(row).getByText(/shared under the Emberhollow Open Terms/),
    ).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Export" })).toHaveAttribute(
      "href",
      "/api/admin/content-packs/pack-1/export",
    );
  });

  it("asks for a reason before disabling, and sends it", async () => {
    const user = userEvent.setup();
    packsApi.listPacks.mockResolvedValue([buildPack()]);
    packsApi.disablePack.mockResolvedValue(buildPack({ status: "disabled" }));
    await renderPacks();

    await user.click(await screen.findByRole("button", { name: "Disable" }));
    // Nothing is disabled by the click alone: the reason is the audit record.
    expect(packsApi.disablePack).not.toHaveBeenCalled();
    const disableNow = screen.getByRole("button", { name: "Disable pack" });
    expect(disableNow).toBeDisabled();

    await user.type(
      screen.getByLabelText(/Why is this being disabled/),
      "Notice received.",
    );
    await user.click(disableNow);

    await waitFor(() =>
      expect(packsApi.disablePack).toHaveBeenCalledWith("pack-1", "Notice received."),
    );
  });

  it("removes only after a confirmation naming the pack and its records", async () => {
    const user = userEvent.setup();
    packsApi.listPacks.mockResolvedValue([buildPack()]);
    packsApi.deletePack.mockResolvedValue(null);
    await renderPacks();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    await user.click(await screen.findByRole("button", { name: "Remove" }));

    expect(confirmSpy).toHaveBeenCalledWith(
      'Remove "Emberhollow Bestiary" and its 142 records? This cannot be undone.',
    );
    expect(packsApi.deletePack).not.toHaveBeenCalled();

    confirmSpy.mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() =>
      expect(packsApi.deletePack).toHaveBeenCalledWith("pack-1", { campaignId: null }),
    );
    confirmSpy.mockRestore();
  });

  it("offers Enable, not Disable, once a pack is disabled — and says why", async () => {
    packsApi.listPacks.mockResolvedValue([
      buildPack({ status: "disabled", status_detail: "Notice from the author." }),
    ]);
    await renderPacks();

    expect(await screen.findByRole("button", { name: "Enable" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
    expect(screen.getByText("Notice from the author.")).toBeInTheDocument();
  });

  it("does not offer disable or enable to a GM who is not an admin", async () => {
    packsApi.listPacks.mockResolvedValue([buildPack({ scope: "campaign" })]);
    await renderPacks({ scope: "campaign", campaignId: "camp-1", isAdmin: false });

    await screen.findByTestId("content-pack-row");
    // Disabling is the answer to a rightsholder's notice; the host answers it.
    expect(screen.queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
    // The GM still owns their own pack.
    expect(screen.getByRole("button", { name: "Remove" })).toBeInTheDocument();
  });

  it("polls an importing pack every 3 s, with a clock, until it is active", async () => {
    vi.useFakeTimers();
    try {
      packsApi.listPacks.mockResolvedValue([
        buildPack({ status: "importing", counts: {}, imported_at: "2026-09-05T12:00:00Z" }),
      ]);
      packsApi.getPack
        .mockResolvedValueOnce(buildPack({ status: "importing", counts: {} }))
        .mockResolvedValue(buildPack({ status: "active" }));
      vi.setSystemTime(new Date("2026-09-05T12:00:30Z"));

      render(<ContentPacks scope="instance" isAdmin />);
      await act(async () => {});
      screen.getByTestId("content-pack-row");

      // A spinner with no elapsed time is indistinguishable from a hang (#381).
      expect(screen.getByTestId("elapsed-timer")).toHaveTextContent(
        "Importing for 30s",
      );
      expect(packsApi.getPack).not.toHaveBeenCalled();

      await act(() => vi.advanceTimersByTimeAsync(3000));
      expect(packsApi.getPack).toHaveBeenCalledWith("pack-1", { campaignId: null });
      expect(screen.getByText("Importing")).toBeInTheDocument();

      await act(() => vi.advanceTimersByTimeAsync(3000));
      expect(screen.getByText("Active")).toBeInTheDocument();

      // Active is not polled: the interval stops with the status.
      const callsSoFar = packsApi.getPack.mock.calls.length;
      await act(() => vi.advanceTimersByTimeAsync(6000));
      expect(packsApi.getPack.mock.calls).toHaveLength(callsSoFar);
      expect(screen.queryByTestId("elapsed-timer")).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("surfaces a failed list read with a way to retry it", async () => {
    const user = userEvent.setup();
    packsApi.listPacks.mockRejectedValueOnce(new Error("network down"));
    packsApi.listPacks.mockResolvedValue([buildPack()]);
    render(<ContentPacks scope="instance" isAdmin />);

    expect(await screen.findByText("network down")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Emberhollow Bestiary")).toBeInTheDocument();
  });
});

// ── Starters ──────────────────────────────────────────────────────────────────

describe("starter packs", () => {
  it("says plainly that there are none, rather than showing nothing", async () => {
    await renderPacks();

    expect(await screen.findByText("No starter packs are available yet.")).toBeInTheDocument();
  });

  it("requires the same affirmation before adding one", async () => {
    const user = userEvent.setup();
    packsApi.listStarters.mockResolvedValue([
      {
        key: "emberhollow-srd",
        name: "Emberhollow SRD",
        system_key: "dnd5e",
        licence: { name: "CC BY 4.0" },
        url: "https://example.com/emberhollow.qbpack",
        description: null,
      },
    ]);
    packsApi.importStarter.mockResolvedValue({
      pack: buildPack({ name: "Emberhollow SRD" }),
      warnings: [],
      mode: "sync",
    });
    await renderPacks();

    const add = await screen.findByRole("button", { name: "Add" });
    expect(add).toBeDisabled();

    const boxes = screen.getAllByLabelText(/I affirm the statement above/);
    await user.click(boxes[boxes.length - 1]);
    expect(add).toBeEnabled();
    await user.click(add);

    await waitFor(() =>
      expect(packsApi.importStarter).toHaveBeenCalledWith("emberhollow-srd", {
        affirmed: true,
        affirmationVersion: "2026-09",
      }),
    );
  });

  it("is not on a campaign's panel — starters are an instance action", async () => {
    await renderPacks({ scope: "campaign", campaignId: "camp-1", isAdmin: false });

    expect(screen.queryByText("Starter packs")).not.toBeInTheDocument();
    expect(packsApi.listStarters).not.toHaveBeenCalled();
  });
});
