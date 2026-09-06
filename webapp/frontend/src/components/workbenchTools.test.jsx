import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import GeneratorPanel from "./GeneratorPanel.jsx";
import {
  descriptionConfig,
  rumorConfig,
  randomTableConfig,
  lootParcelConfig,
  sessionPrepConfig,
  instantNpcConfig,
  npcVoiceConfig,
  seriesTitlesConfig,
  arcSuggesterConfig,
  WORKBENCH_TOOL_CONFIGS,
} from "./workbenchTools.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";
import * as planningApi from "../api/planning.js";
import * as lootApi from "../api/loot.js";
import * as sessionsApi from "../api/sessions.js";
import * as shelfApi from "../api/shelf.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
  fetchWorkbenchHistory: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
  drawWorkbenchItem: vi.fn(),
  triggerWorkbenchPrefetch: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
  createLoreEntry: vi.fn(),
  startAppendDraft: vi.fn(),
}));

vi.mock("../api/planning.js", () => ({
  createThread: vi.fn(),
  fetchBeatNotes: vi.fn(),
  updateBeatNotes: vi.fn(),
}));

vi.mock("../api/loot.js", () => ({
  createLoot: vi.fn(),
}));

vi.mock("../api/shelf.js", () => ({
  addShelfCard: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSession: vi.fn(),
  updateSession: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  workbenchApi.triggerWorkbenchPrefetch.mockResolvedValue({});
  // No stored runs unless a test says so (#304).
  workbenchApi.fetchWorkbenchHistory.mockResolvedValue([]);
});

// ── description ──────────────────────────────────────────────────────────────

describe("description", () => {
  function renderPanel() {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={descriptionConfig} campaignId="c1" />
      </MemoryRouter>,
    );
  }

  it("sends subject and tone params and renders the generated text", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: { one_liner: "A drowned bell tolls.", paragraph: "You step onto the pier." },
    });
    renderPanel();

    await user.type(screen.getByLabelText("Subject"), "a haunted pier");
    await user.selectOptions(screen.getByLabelText("Tone"), "grim horror");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "description", {
        subject: "a haunted pier",
        tone: "grim horror",
      }),
    );
    expect(await screen.findByText("A drowned bell tolls.")).toBeInTheDocument();
  });

  it("blocks generation with neither a subject nor an entry", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(
      await screen.findByText(/Enter a subject or pick a wiki article/),
    ).toBeInTheDocument();
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("sends entry_id (entry-only path) and wires Append to entry via WorkbenchResultActions", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([
      { id: "e1", title: "Saltmarsh", entry_type: "settlement" },
    ]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: { one_liner: "…", paragraph: "The paragraph text." },
    });
    campaignsApi.startAppendDraft.mockResolvedValue({ id: "d1", status: "ready" });
    renderPanel();

    // Drive the LorePicker: focus its search box, wait for the mocked result,
    // pick it (multiple: false for this field).
    await user.click(screen.getByLabelText("Describe an existing wiki entry (optional)"));
    await user.click(await screen.findByText("Saltmarsh"));
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "description", {
        entry_id: "e1",
      }),
    );

    await user.click(await screen.findByRole("button", { name: "Append to entry" }));
    await waitFor(() =>
      expect(campaignsApi.startAppendDraft).toHaveBeenCalledWith(
        "c1",
        "e1",
        "The paragraph text.",
      ),
    );
  });
});

// ── rumor ─────────────────────────────────────────────────────────────────────

describe("rumor", () => {
  const OUTPUT = {
    rumors: [
      { text: "The old mill is haunted by a drowned miller.", truth: "true" },
      { text: "The mayor is secretly a doppelganger.", truth: "distorted" },
    ],
  };

  function renderPanel() {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={rumorConfig} campaignId="c1" />
      </MemoryRouter>,
    );
  }

  it("generates with the default count", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "rumor", {
        count: 5,
      }),
    );
    expect(await screen.findByText(OUTPUT.rumors[0].text)).toBeInTheDocument();
  });

  it("sends entry_ids alongside count when a wiki article is picked", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([
      { id: "e1", title: "Saltmarsh", entry_type: "settlement" },
    ]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    renderPanel();

    await user.click(screen.getByLabelText("Ground in existing wiki articles (optional)"));
    await user.click(await screen.findByText("Saltmarsh"));
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "rumor", {
        count: 5,
        entry_ids: ["e1"],
      }),
    );
  });

  it("adds a rumor as a plot thread", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    planningApi.createThread.mockResolvedValue({ id: "t1", title: "The old mill…" });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    const firstRumorText = await screen.findByText(OUTPUT.rumors[0].text);
    const row = firstRumorText.closest("div").parentElement;

    await user.click(within(row).getByRole("button", { name: "Add as plot thread" }));

    await waitFor(() =>
      expect(planningApi.createThread).toHaveBeenCalledWith("c1", {
        title: OUTPUT.rumors[0].text,
        notes: `Rumor (true): ${OUTPUT.rumors[0].text}`,
        status: "rumored",
        player_visible: false,
      }),
    );
    expect(await within(row).findByText("Added as a plot thread.")).toBeInTheDocument();
  });

  it("copies a rumor's text to the clipboard", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
      writable: true,
    });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    const secondRumorText = await screen.findByText(OUTPUT.rumors[1].text);
    const row = secondRumorText.closest("div").parentElement;

    await user.click(within(row).getByRole("button", { name: "Copy" }));

    await waitFor(() => expect(writeText).toHaveBeenCalledWith(OUTPUT.rumors[1].text));
    expect(await within(row).findByText("Copied to clipboard.")).toBeInTheDocument();
  });
});

// ── random_table ──────────────────────────────────────────────────────────────

describe("random_table", () => {
  const OUTPUT = {
    die_size: 6,
    entries: [
      { roll: 1, text: "A cart overturns in the street." },
      { roll: 2, text: "A street performer draws a crowd." },
    ],
  };

  function renderPanel() {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={randomTableConfig} campaignId="c1" />
      </MemoryRouter>,
    );
  }

  it("sends prompt and die_size", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    renderPanel();

    await user.type(screen.getByLabelText("Prompt"), "urban encounters");
    await user.selectOptions(screen.getByLabelText("Die size"), "12");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "random_table", {
        prompt: "urban encounters",
        die_size: 12,
      }),
    );
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });

  it("blocks generation with an empty prompt", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText(/Enter a prompt/)).toBeInTheDocument();
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("saves the table as a wiki article with a markdown body and entry_type document", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e9", title: "urban encounters" });
    renderPanel();

    await user.type(screen.getByLabelText("Prompt"), "urban encounters");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    await screen.findByRole("table");

    await user.click(screen.getByRole("button", { name: "Save as wiki article" }));
    expect(await screen.findByLabelText("New entry title")).toHaveValue("urban encounters");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "document",
        title: "urban encounters",
        body:
          "| Roll | Result |\n| --- | --- |\n" +
          "| 1 | A cart overturns in the street. |\n" +
          "| 2 | A street performer draws a crowd. |",
      }),
    );
  });
});

// ── loot_parcel ───────────────────────────────────────────────────────────────

describe("loot_parcel", () => {
  const OUTPUT = {
    flavor: "A glittering hoard spills across the cave floor.",
    items: [
      {
        name: "Ring of Protection",
        qty: 1,
        est_value: "500",
        currency: "gp",
        notes: "Faintly warm to the touch.",
      },
      { name: "Gold coins", qty: 200, est_value: "1", currency: "gp", notes: null },
    ],
  };

  function renderPanel() {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={lootParcelConfig} campaignId="c1" />
      </MemoryRouter>,
    );
  }

  it("omits party_level when left blank", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a young red dragon's hoard");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "loot_parcel", {
        source: "a young red dragon's hoard",
      }),
    );
  });

  it("includes party_level when provided", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a merchant's stall");
    await user.type(
      screen.getByLabelText("Party level / size (optional)"),
      "4 players, level 6",
    );
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "loot_parcel", {
        source: "a merchant's stall",
        party_level: "4 players, level 6",
      }),
    );
  });

  it("saves an item as an artifact wiki article", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e1", title: "Ring of Protection" });
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a young red dragon's hoard");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    const itemCell = await screen.findByText("Ring of Protection");
    const row = itemCell.closest("tr");

    await user.click(within(row).getByRole("button", { name: "Save as artifact" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "artifact",
        title: "Ring of Protection",
        body: "Faintly warm to the touch.\n\nEstimated value: 500 gp",
      }),
    );
  });

  it("adds an item to the loot ledger", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ status: "ready", output: OUTPUT });
    lootApi.createLoot.mockResolvedValue({ id: "l1", name: "Gold coins" });
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a young red dragon's hoard");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    const itemCell = await screen.findByText("Gold coins");
    const row = itemCell.closest("tr");

    await user.click(within(row).getByRole("button", { name: "Add to ledger" }));

    await waitFor(() =>
      expect(lootApi.createLoot).toHaveBeenCalledWith("c1", {
        name: "Gold coins",
        qty: 200,
        est_value: "1",
        currency: "gp",
        notes: null,
      }),
    );
  });
});

// ── session_prep ──────────────────────────────────────────────────────────────

// Reimplemented verbatim from workbenchTools.jsx's private `formatPrepSheet`
// (not exported) — keep in sync manually if that helper's output shape
// changes, same caveat workbenchTools.jsx itself calls out for its own
// reimplementation from the now-retired SessionPrepGenerator.jsx.
function formatPrepSheet(output) {
  const sections = [`Strong start\n${output.strong_start || ""}`];
  if (output.scenes?.length) {
    sections.push(`Scenes\n${output.scenes.map((s, i) => `${i + 1}. ${s}`).join("\n")}`);
  }
  if (output.secrets_and_clues?.length) {
    sections.push(
      `Secrets & clues\n${output.secrets_and_clues.map((s) => `- ${s}`).join("\n")}`,
    );
  }
  if (output.npcs?.length) {
    sections.push(`NPCs\n${output.npcs.map((n) => `- ${n.name}: ${n.note}`).join("\n")}`);
  }
  if (output.loose_ends?.length) {
    sections.push(`Loose ends\n${output.loose_ends.map((s) => `- ${s}`).join("\n")}`);
  }
  return sections.join("\n\n");
}

describe("session_prep", () => {
  const SESSIONS = [
    { id: "s1", title: "The Salt Marsh Job", status: "confirmed", beat_notes: "" },
    { id: "s2", title: "Into the Vault", status: "proposed", beat_notes: null },
  ];

  const OUTPUT = {
    strong_start: "The party wakes chained in a flooding cellar.",
    scenes: ["Escape the cellar", "Confront the smuggler"],
    secrets_and_clues: ["The smuggler works for the mayor."],
    npcs: [
      { name: "Saltmarsh", note: "A wary dockhand who knows the tunnels." },
      { name: "Unknown Stranger", note: "Watches from the shadows." },
    ],
    loose_ends: ["Who hired the smuggler?"],
  };

  function renderPanel(sessions = SESSIONS) {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={sessionPrepConfig} campaignId="c1" sessions={sessions} />
      </MemoryRouter>,
    );
  }

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    // PrepResult reads the session's stored notes as soon as it mounts, so it
    // knows whether "Append" has anything safe to append to (#303).
    planningApi.fetchBeatNotes.mockResolvedValue({ beat_notes: null, updated_at: null });
  });

  afterEach(() => {
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  it("polls and renders the prep sheet's sections", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "session_prep", {
        session_id: "s1",
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });

    expect(await screen.findByText(OUTPUT.strong_start)).toBeInTheDocument();
    expect(screen.getByText(OUTPUT.scenes[0])).toBeInTheDocument();
  });

  // This test used to hand `PrepResult` a sessions array with `beat_notes` on
  // it and assert the append composed correctly. It passed for a year while
  // the feature was broken: the campaign session list has never returned that
  // field, so in production `current` was always "" and Append silently
  // replaced the GM's prep (#454). The composition logic was right; the test
  // fabricated a source shape that did not exist. Notes now come from the
  // GM-only beat-notes endpoint that mirrors the write (#303).
  it("appends to the prep notes the server actually holds", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    planningApi.fetchBeatNotes.mockResolvedValue({
      beat_notes: "Existing notes.",
      updated_at: "2026-05-02T15:30:00Z",
    });
    planningApi.updateBeatNotes.mockResolvedValue({});
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    await user.click(await screen.findByRole("button", { name: "Save to this session" }));

    const formatted = formatPrepSheet(OUTPUT);
    await waitFor(() =>
      expect(planningApi.updateBeatNotes).toHaveBeenCalledWith(
        "c1",
        "s1",
        "Existing notes." + "\n\n" + formatted,
        "2026-05-02T15:30:00Z",
      ),
    );
    expect(
      await screen.findByText(/Added to The Salt Marsh Job's prep notes/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the session/ })).toHaveAttribute(
      "href",
      "/sessions/s1",
    );
  });

  it("reads the notes again at the moment of the append, not when the sheet arrived", async () => {
    // The window that matters: the GM generates a sheet, edits their notes in
    // another tab, then clicks Append. Composing against the copy fetched when
    // the panel opened would drop the newer edit.
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    planningApi.fetchBeatNotes
      .mockResolvedValueOnce({ beat_notes: "Old.", updated_at: "2026-05-02T15:30:00Z" })
      .mockResolvedValue({ beat_notes: "Newer.", updated_at: "2026-05-02T16:00:00Z" });
    planningApi.updateBeatNotes.mockResolvedValue({});
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    await user.click(await screen.findByRole("button", { name: "Save to this session" }));

    const formatted = formatPrepSheet(OUTPUT);
    await waitFor(() =>
      expect(planningApi.updateBeatNotes).toHaveBeenCalledWith(
        "c1",
        "s1",
        "Newer." + "\n\n" + formatted,
        "2026-05-02T16:00:00Z",
      ),
    );
  });

  it("will not offer Append at all when the current notes cannot be read", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    planningApi.fetchBeatNotes.mockRejectedValue(new Error("Network error"));
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    // Failing closed is the point. A button offering to add to a value it
    // cannot read is precisely how "Append" came to mean "replace".
    const save = await screen.findByRole("button", { name: "Save to this session" });
    await waitFor(() => expect(save).toBeDisabled());
    await user.click(save);
    expect(planningApi.updateBeatNotes).not.toHaveBeenCalled();
  });

  // #374 — "Replace prep notes" is gone. It sat next to "Append to prep
  // notes", wrote the same field destructively, and named no destination; the
  // two are now one primary "Save to this session" and one secondary shelf
  // action, each of which says where its output went and links there.
  it("adds the sheet to this session's shelf, and links to it", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    shelfApi.addShelfCard.mockResolvedValue({ id: "card1" });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    await user.click(screen.getByRole("button", { name: "Add to shelf" }));

    // This session's shelf — not a picker asking which, when the sheet is
    // already about one session.
    await waitFor(() =>
      expect(shelfApi.addShelfCard).toHaveBeenCalledWith("s1", {
        card_kind: "generation",
        generation_result_id: "r1",
      }),
    );
    expect(
      await screen.findByText(/Added to The Salt Marsh Job's shelf/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the shelf/ })).toHaveAttribute(
      "href",
      "/sessions/s1/shelf",
    );
  });

  it("there is exactly one shelf control, not two", () => {
    // The generic AddToShelf picker used to render underneath these buttons as
    // well, so a GM was offered "add to shelf" twice with different semantics.
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={sessionPrepConfig}
          campaignId="c1"
          sessions={SESSIONS}
          initialRun={{ id: "r7", params: { session_id: "s1" }, output: OUTPUT }}
        />
      </MemoryRouter>,
    );

    expect(screen.queryByLabelText("Session shelf")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Add to shelf" })).toHaveLength(1);
  });

  // ── the forward-looking inputs (#305) ─────────────────────────────────────

  it("puts the selected session's stored notes in the panel, editable", async () => {
    planningApi.fetchBeatNotes.mockResolvedValue({
      beat_notes: "They are heading for the vault.",
      updated_at: "t0",
    });
    renderPanel();

    expect(
      await screen.findByDisplayValue("They are heading for the vault."),
    ).toBeInTheDocument();
    expect(planningApi.fetchBeatNotes).toHaveBeenCalledWith("c1", "s1");
  });

  it("sends the one-shot steer as `direction`, and omits it when blank", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    // Resolve inline so the panel is not left polling between the two clicks.
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenLastCalledWith(
        "c1",
        "session_prep",
        { session_id: "s1" },
      ),
    );

    await user.type(
      screen.getByLabelText("What I want from this session (this sheet only)"),
      "  They finally meet the Duchess.  ",
    );
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenLastCalledWith(
        "c1",
        "session_prep",
        { session_id: "s1", direction: "They finally meet the Duchess." },
      ),
    );
  });

  it("re-reads the notes box after the sheet writes to it", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    planningApi.fetchBeatNotes.mockResolvedValue({ beat_notes: "Before.", updated_at: "t0" });
    planningApi.updateBeatNotes.mockResolvedValue({});
    renderPanel();

    await screen.findByDisplayValue("Before.");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    // (One line, no newlines: findByDisplayValue normalises whitespace, so a
    // multi-line expectation could never match.)
    planningApi.fetchBeatNotes.mockResolvedValue({
      beat_notes: "Before. And the sheet.",
      updated_at: "t1",
    });
    await user.click(await screen.findByRole("button", { name: "Save to this session" }));

    // The box the GM is looking at must show what was just written to it.
    expect(
      await screen.findByDisplayValue("Before. And the sheet."),
    ).toBeInTheDocument();
  });

  it("re-opens a stored run onto its own session, sheet and all (#304)", async () => {
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={sessionPrepConfig}
          campaignId="c1"
          sessions={SESSIONS}
          initialRun={{ id: "r7", params: { session_id: "s2" }, output: OUTPUT }}
        />
      </MemoryRouter>,
    );

    expect(screen.getByLabelText("Session")).toHaveValue("s2");
    expect(screen.getByText(OUTPUT.strong_start)).toBeInTheDocument();
    // Let the sheet's own beat-notes probe settle before the test ends.
    await screen.findByRole("button", { name: "Save to this session" });
  });

  it("refuses to re-open a run whose session is no longer upcoming", async () => {
    // Every action on a prep sheet writes to the session it names. Showing one
    // against a session that has been played is worse than showing nothing.
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={sessionPrepConfig}
          campaignId="c1"
          sessions={[...SESSIONS, { id: "s3", title: "Last week", status: "completed" }]}
          initialRun={{ id: "r7", params: { session_id: "s3" }, output: OUTPUT }}
        />
      </MemoryRouter>,
    );

    await waitFor(() =>
      expect(screen.queryByText(OUTPUT.strong_start)).not.toBeInTheDocument(),
    );
    expect(screen.getByLabelText("Session")).toHaveValue("s1");
  });

  it("does not resurrect the last run when it was for another session", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      { id: "r7", status: "ready", params: { session_id: "s2" }, output: OUTPUT },
    ]);
    renderPanel();

    await waitFor(() => expect(workbenchApi.fetchWorkbenchHistory).toHaveBeenCalled());
    expect(screen.queryByText(OUTPUT.strong_start)).not.toBeInTheDocument();
  });

  it("links an NPC whose name matches an existing wiki article", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    campaignsApi.fetchLoreEntries.mockResolvedValue([{ id: "e1", title: "Saltmarsh" }]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "ready",
      output: OUTPUT,
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    const link = screen.getByRole("link", { name: "Saltmarsh" });
    expect(link).toHaveAttribute("href", "/campaigns/c1/wiki/e1");
    expect(screen.getByText("Unknown Stranger")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Unknown Stranger" })).not.toBeInTheDocument();
  });
});

// ── instant_npc ───────────────────────────────────────────────────────────────

describe("instant_npc", () => {
  const NPC = {
    name: "Corin Blackwater",
    pronouns: "he/him",
    occupation: "Dockside fixer",
    want: "To buy his way off the docks",
    secret: "Owes the Blacktide Guild a debt he can't repay",
    voice_cue: "Speaks in clipped, transactional sentences",
  };

  function renderPanel() {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={instantNpcConfig} campaignId="c1" />
      </MemoryRouter>,
    );
  }

  it("triggers a background prefetch on mount", async () => {
    renderPanel();

    await waitFor(() =>
      expect(workbenchApi.triggerWorkbenchPrefetch).toHaveBeenCalledWith("c1", "instant_npc"),
    );
  });

  it("draws and renders an NPC, then relabels the button to Conjure another", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem
      .mockResolvedValueOnce({ item: NPC, cached: true })
      .mockResolvedValueOnce({ item: { ...NPC, name: "Sela Ironwood" }, cached: true });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));

    await waitFor(() =>
      expect(workbenchApi.drawWorkbenchItem).toHaveBeenCalledWith("c1", "instant_npc"),
    );
    expect(await screen.findByText(NPC.name)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Conjure another" }));

    expect(await screen.findByText("Sela Ironwood")).toBeInTheDocument();
    expect(screen.queryByText(NPC.name)).not.toBeInTheDocument();
  });

  it("saves the drawn NPC as a wiki article", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: NPC, cached: true });
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e1", title: NPC.name });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));
    await screen.findByText(NPC.name);

    await user.click(screen.getByRole("button", { name: "Save as wiki article" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "npc",
        title: NPC.name,
        body: expect.stringContaining("Wants: " + NPC.want),
      }),
    );
    expect(await screen.findByText(`Saved "${NPC.name}" to the wiki.`)).toBeInTheDocument();
  });
});

// ── npc_voice ─────────────────────────────────────────────────────────────────

describe("npc_voice", () => {
  function renderPanel() {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={npcVoiceConfig} campaignId="c1" />
      </MemoryRouter>,
    );
  }

  it("picks an npc-typed wiki article via LorePicker and sends its entry_id", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([
      { id: "npc-1", title: "Corin Blackwater", entry_type: "npc" },
    ]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: {
        cues: [
          "Speaks in clipped, transactional sentences",
          "Taps two fingers on the table when impatient",
        ],
      },
    });
    renderPanel();

    await user.click(screen.getByLabelText("NPC"));
    await user.click(await screen.findByText("Corin Blackwater"));
    await user.click(screen.getByRole("button", { name: "Generate cues" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "npc_voice", {
        entry_id: "npc-1",
      }),
    );
    // The field is configured with entryType: "npc" — confirm it's forwarded
    // to the server-side search/filter.
    expect(campaignsApi.fetchLoreEntries).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ entryType: "npc" }),
    );

    expect(
      await screen.findByText("Speaks in clipped, transactional sentences"),
    ).toBeInTheDocument();
    expect(screen.getByText("Taps two fingers on the table when impatient")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save as wiki article" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Append to entry" })).toBeInTheDocument();
  });
});

// ── series_titles ─────────────────────────────────────────────────────────────

describe("series_titles", () => {
  const SESSIONS = [
    {
      id: "s1",
      title: "Weekly Game",
      status: "confirmed",
      series_id: "series-1",
      series_occurrence_date: "2026-01-14",
    },
  ];

  function renderPanel(sessions = SESSIONS) {
    return render(
      <MemoryRouter>
        <GeneratorPanel config={seriesTitlesConfig} campaignId="c1" sessions={sessions} />
      </MemoryRouter>,
    );
  }

  it("suggests titles for the auto-selected occurrence", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: {
        suggestions: [
          {
            title: "The Harvest Festival Turns Grim",
            description: "Last week's harvest celebration ended with the mayor missing.",
          },
        ],
      },
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "series_titles", {
        session_id: "s1",
      }),
    );
    expect(await screen.findByText("The Harvest Festival Turns Grim")).toBeInTheDocument();
  });

  it("uses a suggested title to update the session", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: {
        suggestions: [{ title: "The Harvest Festival Turns Grim", description: "Desc." }],
      },
    });
    sessionsApi.updateSession.mockResolvedValue({});
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));
    await screen.findByText("The Harvest Festival Turns Grim");

    await user.click(screen.getByRole("button", { name: "Use this title" }));

    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s1", {
        title: "The Harvest Festival Turns Grim",
        description: "Desc.",
      }),
    );
    expect(
      await screen.findByText("Titled this session The Harvest Festival Turns Grim."),
    ).toBeInTheDocument();
  });

  it("saves a manually entered title via the always-rendered manual form", async () => {
    const user = userEvent.setup();
    sessionsApi.updateSession.mockResolvedValue({});
    renderPanel();

    await user.type(screen.getByLabelText("Manual title"), "The Fog Rolls In");
    await user.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s1", {
        title: "The Fog Rolls In",
        description: "",
      }),
    );
    expect(
      await screen.findByText("Titled this session The Fog Rolls In."),
    ).toBeInTheDocument();
  });

  it("shows the no-suggestions-yet message (not an error) when output.suggestions is empty", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: { suggestions: [] },
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));

    // status: "ready" (not "failed"), so this text comes from
    // SeriesSuggestionsResult's own empty-state branch inside renderResult —
    // GeneratorPanel's red error banner never renders here.
    expect(
      await screen.findByText(
        "No suggestions yet — needs a previous summarised session. Enter a title manually below.",
      ),
    ).toBeInTheDocument();
  });
});

// ── arc_suggester ─────────────────────────────────────────────────────────────

describe("arc_suggester config", () => {
  it("is registered in WORKBENCH_TOOL_CONFIGS", () => {
    expect(WORKBENCH_TOOL_CONFIGS.arc_suggester).toBe(arcSuggesterConfig);
  });

  it("coerces the count input to a number", () => {
    expect(arcSuggesterConfig.buildParams({ count: "4" })).toEqual({ count: 4 });
  });
});
