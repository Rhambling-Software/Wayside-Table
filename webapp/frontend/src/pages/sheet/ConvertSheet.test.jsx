/**
 * Convert a sheet saved for another game (#958, IS-424): the notice, the
 * draft's review, and what it posts. The server's answers are faked; the
 * server's own checks are the backend's tests.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConvertDraft, ConvertNotice } from "./ConvertSheet.jsx";
import { Versions } from "./Versions.jsx";

const sheets = vi.hoisted(() => ({
  fetchSheetConvertOffer: vi.fn(),
  draftSheetConversion: vi.fn(),
  applySheetConversion: vi.fn(),
  fetchSheetVersions: vi.fn(),
}));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));

const OFFER = {
  offered: true,
  ai_configured: true,
  detail: null,
  from: { key: "dnd5e", short_name: "D&D 5e" },
  to: { key: "pf2e", short_name: "PF2e" },
};
const SHEET = { id: "sheet-1", other_system: { campaign_system: { key: "pf2e" } } };

const DRAFT = {
  version: 7,
  report: {
    converted: [
      {
        path: "level",
        label: "Level",
        value: 5,
        display: 5,
        spec: { type: "int" },
        confidence: "high",
        note: "Same level.",
        from: ["Level"],
        from_keys: ["level"],
      },
      {
        path: "speed.base",
        label: "Speed (base)",
        value: 25,
        display: 25,
        spec: { type: "quantity" },
        confidence: "low",
        note: "PF2e's usual.",
        from: ["Speed"],
      },
      {
        path: "alignment",
        label: "Alignment",
        value: "Neutral",
        display: "Neutral",
        spec: { type: "enum", choices: ["Lawful", "Neutral"] },
        confidence: "medium",
        note: null,
        from: [],
      },
    ],
    kept: [{ path: "name", label: "Name", value: "Ossian Vale" }],
    not_converted: [
      { source: "Constitution", value: 12, reason: "Doesn't fit: is at most 7." },
      { source: "Intelligence", value: 12, reason: "Nothing on the PF2e sheet took this." },
    ],
    entries: [
      {
        field: "feats",
        label: "Feats",
        kind: "feat",
        name: "Toughness",
        fields: {},
        status: "matched",
        match: { name: "Toughness", pack_name: "Test rules" },
        confidence: "medium",
        note: "Nearest to Alert.",
        from: ["Alert"],
        from_keys: ["feats"],
      },
      {
        field: "spells",
        label: "Spells",
        kind: "spell",
        name: "Shadow Step",
        fields: {},
        status: "text",
        match: null,
        confidence: "low",
        note: "",
        from: [],
      },
    ],
    warnings: [],
    counts: {},
    locks: { lost: [], blocked: false, detail: null },
  },
  usage: { calls: 1 },
};

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
});

describe("the notice", () => {
  it("names the other game and offers the conversion or keeping it", async () => {
    const onConvert = vi.fn();
    render(<ConvertNotice sheet={SHEET} offer={OFFER} onConvert={onConvert} />);
    expect(screen.getByText("This sheet is for D&D 5e")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Convert into PF2e, as a draft" }));
    expect(onConvert).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Keep it as it is" }));
    expect(screen.queryByText("This sheet is for D&D 5e")).toBeNull();
    expect(window.localStorage.getItem("qb.convert.keep.sheet-1")).toBe("1");
  });

  it("stays away once it was kept on this device, and with no offer", () => {
    window.localStorage.setItem("qb.convert.keep.sheet-1", "1");
    const { container } = render(<ConvertNotice sheet={SHEET} offer={OFFER} onConvert={() => {}} />);
    expect(container).toBeEmptyDOMElement();
    const again = render(<ConvertNotice sheet={{ id: "other" }} offer={null} onConvert={() => {}} />);
    expect(again.container).toBeEmptyDOMElement();
  });

  it("says AI is needed when the campaign has none, and cannot be pressed", async () => {
    const onConvert = vi.fn();
    const detail = "Converting a sheet needs the campaign's AI, and none is set up.";
    render(<ConvertNotice sheet={SHEET} offer={{ ...OFFER, ai_configured: false, detail }} onConvert={onConvert} />);
    expect(screen.getByText(detail)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Convert into PF2e, as a draft" }));
    expect(onConvert).not.toHaveBeenCalled();
  });
});

function draft(props = {}) {
  const onConverted = vi.fn();
  const onClose = vi.fn();
  render(
    <ConvertDraft
      campaignId="c-1"
      entryId="e-1"
      name="Ossian Vale"
      offer={OFFER}
      flush={async () => ({ status: "saved", version: 7 })}
      onConverted={onConverted}
      onClose={onClose}
      {...props}
    />,
  );
  return { onConverted, onClose };
}

describe("the draft", () => {
  it("asks for the draft when it opens and shows what came of it, saving nothing", async () => {
    sheets.draftSheetConversion.mockResolvedValue(DRAFT);
    draft();
    expect(screen.getByText("Asking the AI to convert the sheet…")).toBeInTheDocument();
    await screen.findByRole("heading", { name: "Converted (3)" });
    expect(sheets.draftSheetConversion).toHaveBeenCalledWith("c-1", "e-1");
    expect(sheets.applySheetConversion).not.toHaveBeenCalled();
    expect(
      screen.getByText("Converting replaces this page’s D&D 5e sheet with a PF2e one. The D&D 5e sheet stays in its history, but you can’t put it back onto the new one."),
    ).toBeInTheDocument();
    // How sure, and why where it was not sure.
    expect(screen.getAllByText("a guess", { selector: ".chip" })).toHaveLength(2);
    expect(screen.getByText(/PF2e's usual/)).toBeInTheDocument();
    expect(screen.queryByText(/Same level/)).toBeNull();
    // Entries: matched to the rules, or kept as text.
    expect(screen.getByText("in the rules: Test rules")).toBeInTheDocument();
    expect(screen.getByText("kept as text")).toBeInTheDocument();
    // What the lock kept, and what did not convert, with the reason.
    expect(screen.getByRole("heading", { name: "Kept as the GM locked it" })).toBeInTheDocument();
    await userEvent.click(screen.getByText("Not converted (2)"));
    expect(screen.getByText("Doesn't fit: is at most 7.")).toBeInTheDocument();
    expect(screen.getByText("Nothing on the PF2e sheet took this.")).toBeInTheDocument();
  });

  it("posts the draft as it was left: an edit taken, a line left out", async () => {
    sheets.draftSheetConversion.mockResolvedValue(DRAFT);
    sheets.applySheetConversion.mockResolvedValue({ committed: true, sheet: { id: "sheet-1" } });
    const { onConverted } = draft();
    await screen.findByRole("heading", { name: "Converted (3)" });
    const speed = screen.getByRole("spinbutton", { name: "Speed (base)" });
    await userEvent.clear(speed);
    await userEvent.type(speed, "30");
    await userEvent.click(screen.getByRole("checkbox", { name: "Leave out: Alignment" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Leave out: Shadow Step" }));
    await userEvent.click(screen.getByRole("button", { name: "Convert the sheet" }));
    await waitFor(() => expect(onConverted).toHaveBeenCalled());
    expect(sheets.applySheetConversion).toHaveBeenCalledWith("c-1", "e-1", {
      data: { level: 5, "speed.base": 30 },
      sources: { level: ["level"], "speed.base": [] },
      entries: [{ field: "feats", kind: "feat", name: "Toughness", fields: {}, from_keys: ["feats"] }],
      expected_version: 7,
      replace: true,
    });
    expect(sheets.draftSheetConversion).toHaveBeenCalledTimes(1);
  });

  it("names what stays hidden, and says nothing when nothing was", async () => {
    sheets.draftSheetConversion.mockResolvedValue({ ...DRAFT, report: { ...DRAFT.report, hidden: ["Age", "Notes"] } });
    draft();
    expect(await screen.findByText("Players who couldn’t see what these came from won’t see them either: Age, Notes.")).toBeInTheDocument();
  });

  it("says why it cannot be converted when a GM lock would be lost", async () => {
    const locks = { lost: ["Dexterity"], blocked: true, detail: "A GM locked parts of this sheet (Dexterity) that a PF2e sheet can't keep. Ask your GM to convert it." };
    sheets.draftSheetConversion.mockResolvedValue({ ...DRAFT, report: { ...DRAFT.report, locks } });
    draft();
    await screen.findByRole("heading", { name: "Converted (3)" });
    expect(screen.getAllByText(locks.detail).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Convert the sheet" }));
    expect(sheets.applySheetConversion).not.toHaveBeenCalled();
  });

  it("says plainly when the AI could not, and what the server refuses on apply", async () => {
    sheets.draftSheetConversion.mockRejectedValueOnce(
      Object.assign(new Error("The AI could not convert this sheet. Nothing has changed. Try again."), { status: 503 }),
    );
    draft();
    expect(await screen.findByText(/The AI could not convert this sheet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Convert the sheet" })).toHaveAttribute("aria-disabled", "true");
  });

  it("keeps the dialog and the reason when the apply is refused", async () => {
    sheets.draftSheetConversion.mockResolvedValue(DRAFT);
    sheets.applySheetConversion.mockRejectedValue(Object.assign(new Error("That sheet has changed."), { status: 409 }));
    const { onConverted } = draft();
    await screen.findByRole("heading", { name: "Converted (3)" });
    await userEvent.click(screen.getByRole("button", { name: "Convert the sheet" }));
    expect(await screen.findByText("That sheet has changed.")).toBeInTheDocument();
    expect(onConverted).not.toHaveBeenCalled();
  });

  it("will not convert nothing", async () => {
    sheets.draftSheetConversion.mockResolvedValue({
      ...DRAFT,
      report: { ...DRAFT.report, converted: [], entries: [] },
    });
    draft();
    expect(await screen.findAllByText("Nothing from the old sheet fit, so there’s nothing to convert.")).not.toHaveLength(0);
  });
});

describe("versions written for the other game", () => {
  it("are listed and kept, with no Put back", async () => {
    sheets.fetchSheetVersions.mockResolvedValue([
      { id: "v3", number: 3, kind: "conversion", summary: "Converted from D&D 5e", created_at: "2026-11-07T10:00:00Z", author: { name: "Priya" }, system: null, restorable: true },
      { id: "v2", number: 2, kind: "conversion", summary: "Before converting to PF2e", created_at: "2026-11-07T10:00:00Z", author: { name: "Priya" }, system: { short_name: "D&D 5e" }, restorable: false },
      { id: "v1", number: 1, kind: "save", summary: "", created_at: "2026-11-06T10:00:00Z", author: { name: "Priya" }, system: null, restorable: true },
    ]);
    render(<Versions campaignId="c-1" sheetId="s-1" version={3} onPutBack={vi.fn()} onClose={vi.fn()} />);
    const items = await screen.findAllByRole("listitem");
    expect(within(items[1]).getByText("Kept: written for D&D 5e")).toBeInTheDocument();
    expect(within(items[1]).queryByRole("button")).toBeNull();
    expect(within(items[2]).getByRole("button", { name: /Put back/ })).toBeInTheDocument();
  });
});
