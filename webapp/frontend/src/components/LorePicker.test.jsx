import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LorePicker from "./LorePicker.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
}));

const DEFAULT_LABEL = "Ground in existing wiki articles (optional)";

// LorePicker is fully controlled (value/onChange), so tests drive it through a
// tiny stateful harness that mirrors what GeneratorPanel's <Field> does — the
// harness's own onChange records every call via onChangeSpy *and* commits the
// next value, so multi-step interactions (pick, then reopen and pick again)
// see a consistent, up-to-date `value` prop.
function ControlledLorePicker({
  multiple = true,
  entryType = null,
  suggestedEntries = [],
  onChangeSpy,
  label,
}) {
  const [value, setValue] = useState(multiple ? [] : null);
  const handleChange = (v) => {
    onChangeSpy(v);
    setValue(v);
  };
  return (
    <LorePicker
      campaignId="c1"
      value={value}
      onChange={handleChange}
      multiple={multiple}
      entryType={entryType}
      suggestedEntries={suggestedEntries}
      {...(label ? { label } : {})}
    />
  );
}

describe("LorePicker", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  });

  it("fetches on search-input focus and renders results grouped by entry type", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([
      { id: "npc-1", title: "Corin Blackwater", entry_type: "npc" },
      { id: "npc-2", title: "Sela Ironwood", entry_type: "npc" },
      { id: "loc-1", title: "The Drowned Docks", entry_type: "settlement" },
    ]);
    const onChangeSpy = vi.fn();
    render(<ControlledLorePicker onChangeSpy={onChangeSpy} />);

    await user.click(screen.getByLabelText(DEFAULT_LABEL));

    // Fires on the trailing edge of the 200ms debounce; findBy* below polls
    // with real timers (no fake-timer plumbing needed for this component).
    await waitFor(() =>
      expect(campaignsApi.fetchLoreEntries).toHaveBeenCalledWith("c1", {
        search: undefined,
        entryType: undefined,
      }),
    );

    expect(await screen.findByText("NPCs")).toBeInTheDocument();
    expect(screen.getByText("Settlements")).toBeInTheDocument();
    expect(screen.getByText("Corin Blackwater")).toBeInTheDocument();
    expect(screen.getByText("Sela Ironwood")).toBeInTheDocument();
    expect(screen.getByText("The Drowned Docks")).toBeInTheDocument();
  });

  it("clicking a result calls onChange with the entry object and renders a chip", async () => {
    const user = userEvent.setup();
    const entry = { id: "npc-1", title: "Corin Blackwater", entry_type: "npc" };
    campaignsApi.fetchLoreEntries.mockResolvedValue([entry]);
    const onChangeSpy = vi.fn();
    render(<ControlledLorePicker onChangeSpy={onChangeSpy} />);

    await user.click(screen.getByLabelText(DEFAULT_LABEL));
    await user.click(await screen.findByText("Corin Blackwater"));

    expect(onChangeSpy).toHaveBeenCalledWith([entry]);
    // The chip's own text node ("Corin Blackwater×") isn't an exact getByText
    // match once the remove button sits alongside it, so assert via the
    // chip's accessible remove control instead.
    expect(
      await screen.findByRole("button", { name: "Remove Corin Blackwater" }),
    ).toBeInTheDocument();
  });

  it("removes a selected entry via its ✕ button", async () => {
    const user = userEvent.setup();
    const entry = { id: "npc-1", title: "Corin Blackwater", entry_type: "npc" };
    campaignsApi.fetchLoreEntries.mockResolvedValue([entry]);
    const onChangeSpy = vi.fn();
    render(<ControlledLorePicker onChangeSpy={onChangeSpy} />);

    await user.click(screen.getByLabelText(DEFAULT_LABEL));
    await user.click(await screen.findByText("Corin Blackwater"));
    await user.click(screen.getByRole("button", { name: "Remove Corin Blackwater" }));

    expect(onChangeSpy).toHaveBeenLastCalledWith([]);
    expect(
      screen.queryByRole("button", { name: "Remove Corin Blackwater" }),
    ).not.toBeInTheDocument();
  });

  it("multiple:false replaces the selection and closes the dropdown", async () => {
    const user = userEvent.setup();
    const entryA = { id: "npc-1", title: "Corin Blackwater", entry_type: "npc" };
    const entryB = { id: "npc-2", title: "Sela Ironwood", entry_type: "npc" };
    campaignsApi.fetchLoreEntries.mockResolvedValue([entryA, entryB]);
    const onChangeSpy = vi.fn();
    render(<ControlledLorePicker multiple={false} onChangeSpy={onChangeSpy} />);

    const input = screen.getByLabelText(DEFAULT_LABEL);
    await user.click(input);
    await user.click(await screen.findByText("Corin Blackwater"));

    expect(onChangeSpy).toHaveBeenLastCalledWith(entryA);
    // Picking closes the dropdown — the other result is no longer rendered.
    expect(screen.queryByText("Sela Ironwood")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Corin Blackwater" })).toBeInTheDocument();

    // Reopen and pick a different entry — replaces rather than adds a second.
    await user.click(input);
    await user.click(await screen.findByText("Sela Ironwood"));

    expect(onChangeSpy).toHaveBeenLastCalledWith(entryB);
    expect(
      screen.queryByRole("button", { name: "Remove Corin Blackwater" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Sela Ironwood" })).toBeInTheDocument();
  });

  it("shows a suggested quick-add row and adds from it without opening the search dropdown", async () => {
    const user = userEvent.setup();
    const suggested = { id: "npc-9", title: "Quick NPC", entry_type: "npc" };
    const onChangeSpy = vi.fn();
    render(<ControlledLorePicker onChangeSpy={onChangeSpy} suggestedEntries={[suggested]} />);

    expect(screen.getByText("Suggested")).toBeInTheDocument();
    const quickAdd = screen.getByRole("button", { name: "+ Quick NPC" });

    await user.click(quickAdd);

    expect(onChangeSpy).toHaveBeenCalledWith([suggested]);
    // Once something is selected the suggested row hides itself.
    expect(screen.queryByText("Suggested")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Quick NPC" })).toBeInTheDocument();
  });
});
