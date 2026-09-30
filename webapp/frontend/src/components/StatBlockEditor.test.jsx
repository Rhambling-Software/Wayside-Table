import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import StatBlockEditor, {
  statFieldLabel,
  formatStatValue,
} from "./StatBlockEditor.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/campaigns.js", () => ({
  updateLoreEntry: vi.fn(),
}));

const SCHEMA = {
  system_id: "sys-1",
  system_key: "dnd5e",
  version: 2,
  status: "active",
  definition: {
    npc: {
      groups: [
        {
          key: "core",
          label: "Core",
          fields: [
            { key: "armor_class", label: "Armor Class", type: "int", min: 0, max: 40 },
            { key: "speed", label: "Speed", type: "str" },
            { key: "size", label: "Size", type: "enum", choices: ["Small", "Medium", "Large"] },
            { key: "legendary", label: "Legendary", type: "bool" },
            { key: "senses", label: "Senses", type: "list[str]" },
          ],
        },
      ],
    },
  },
};

const LINKED_CAMPAIGN = {
  id: "campaign-1",
  game_system_ref: { id: "sys-1", key: "dnd5e", name: "D&D 5e", short_name: "D&D 5e" },
};

function renderEditor({ entry = {}, campaign = LINKED_CAMPAIGN, schema = SCHEMA, onSaved } = {}) {
  const fullEntry = { id: "entry-1", entry_type: "npc", stats: null, ...entry };
  render(
    <StatBlockEditor
      campaignId="campaign-1"
      entryId="entry-1"
      entry={fullEntry}
      campaign={campaign}
      schema={schema}
      onSaved={onSaved ?? vi.fn()}
    />
  );
}

describe("StatBlockEditor (#140)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders a grouped form from the schema definition", () => {
    renderEditor();

    // Group legend + a field of each rendered type.
    expect(screen.getByText("Core")).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Armor Class" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Speed" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Size" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Legendary" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add Senses" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save stat block" })).toBeInTheDocument();
  });

  it("PATCHes the entry with values + visibility on save", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    const updated = { id: "entry-1", entry_type: "npc", stats: { system: "dnd5e", schema_version: 2, values: { armor_class: 15 }, visibility: "gm" } };
    campaignsApi.updateLoreEntry.mockResolvedValue(updated);

    renderEditor({ onSaved });

    await user.type(screen.getByRole("spinbutton", { name: "Armor Class" }), "15");
    await user.click(screen.getByRole("button", { name: "Save stat block" }));

    await waitFor(() =>
      expect(campaignsApi.updateLoreEntry).toHaveBeenCalledWith("campaign-1", "entry-1", {
        stats: { values: { armor_class: 15 }, visibility: "gm" },
      })
    );
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(updated));
  });

  it("edits a sheet's block through the projection's legacy copy (lane 11 PR 7)", async () => {
    const user = userEvent.setup();
    campaignsApi.updateLoreEntry.mockResolvedValue({ id: "entry-1" });
    renderEditor({
      entry: {
        stats: {
          kind: "sheet",
          system: "dnd5e",
          values: { ac: 14 },
          block: [],
          legacy: { system: "dnd5e", schema_version: 2, values: { armor_class: 14 }, visibility: "public" },
        },
      },
    });

    const ac = screen.getByRole("spinbutton", { name: "Armor Class" });
    expect(ac).toHaveValue(14);
    await user.clear(ac);
    await user.type(ac, "16");
    await user.click(screen.getByRole("button", { name: "Save stat block" }));

    await waitFor(() =>
      expect(campaignsApi.updateLoreEntry).toHaveBeenCalledWith("campaign-1", "entry-1", {
        stats: { values: { armor_class: 16 }, visibility: "public" },
      })
    );
  });

  it("surfaces a server validation error inline", async () => {
    const user = userEvent.setup();
    campaignsApi.updateLoreEntry.mockRejectedValue(new Error("'Armor Class' must be at most 40"));

    renderEditor();

    await user.type(screen.getByRole("spinbutton", { name: "Armor Class" }), "99");
    await user.click(screen.getByRole("button", { name: "Save stat block" }));

    await waitFor(() => expect(campaignsApi.updateLoreEntry).toHaveBeenCalled());
    expect(await screen.findByText("'Armor Class' must be at most 40")).toBeInTheDocument();
  });

  it("renders a version mismatch read-only until the GM opts to migrate", async () => {
    const user = userEvent.setup();
    renderEditor({
      entry: { stats: { system: "dnd5e", schema_version: 1, values: { armor_class: 12 }, visibility: "gm" } },
    });

    // Read-only: no editable form yet, but the stored value + migrate button show.
    expect(screen.queryByRole("button", { name: "Save stat block" })).not.toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    const updateBtn = screen.getByRole("button", { name: "Update to v2" });
    expect(updateBtn).toBeInTheDocument();

    // Confirming re-opens the editor against the current schema.
    await user.click(updateBtn);
    expect(screen.getByRole("button", { name: "Save stat block" })).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Armor Class" })).toHaveValue(12);
  });

  it("renders a system mismatch read-only with a badge and delete action", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    campaignsApi.updateLoreEntry.mockResolvedValue({ id: "entry-1", entry_type: "npc", stats: null });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    renderEditor({
      onSaved,
      entry: { stats: { system: "pf2e", schema_version: 1, values: { armor_class: 18 }, visibility: "gm" } },
    });

    expect(screen.queryByRole("button", { name: "Save stat block" })).not.toBeInTheDocument();
    expect(screen.getByText(/not the campaign's current system/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Delete stat block" }));

    await waitFor(() =>
      expect(campaignsApi.updateLoreEntry).toHaveBeenCalledWith("campaign-1", "entry-1", { stats: null })
    );
  });

  it("treats an unlinked campaign as a system mismatch", () => {
    renderEditor({
      campaign: { id: "campaign-1", game_system_ref: null },
      schema: null,
      entry: { stats: { system: "dnd5e", schema_version: 1, values: { armor_class: 10 }, visibility: "gm" } },
    });

    expect(screen.getByText(/not the campaign's current system/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete stat block" })).toBeInTheDocument();
  });

  it("renders nothing for non-npc/creature entries", () => {
    const { container } = render(
      <StatBlockEditor
        campaignId="campaign-1"
        entryId="entry-1"
        entry={{ id: "entry-1", entry_type: "settlement", stats: null }}
        campaign={LINKED_CAMPAIGN}
        schema={SCHEMA}
        onSaved={vi.fn()}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("StatBlockEditor helpers", () => {
  it("statFieldLabel resolves the schema label, falling back to the raw key", () => {
    expect(statFieldLabel(SCHEMA, "npc", "armor_class")).toBe("Armor Class");
    expect(statFieldLabel(SCHEMA, "npc", "unmapped_key")).toBe("unmapped_key");
    expect(statFieldLabel(null, "npc", "armor_class")).toBe("armor_class");
  });

  it("formatStatValue renders lists, booleans, and scalars", () => {
    expect(formatStatValue(["a", "b"])).toBe("a, b");
    expect(formatStatValue(true)).toBe("Yes");
    expect(formatStatValue(false)).toBe("No");
    expect(formatStatValue(15)).toBe("15");
  });
});
