/**
 * The sheet's pickers open on what fits (#1243, D314): the first request has no
 * f_*, the answer's `fits` becomes the selection and the list is asked for
 * again, any filter change asks for the whole selection, "Show every one"
 * asks with all=1, and an older answer with no `fits` draws no row. Run for
 * the "Add to the sheet" modal and for level-up's feat step.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { AddFromContent } from "./AddFromContent.jsx";
import LevelUp from "./LevelUp.jsx";

const sheets = vi.hoisted(() => ({
  fetchSheetPicker: vi.fn(),
  fetchLevelOptions: vi.fn(),
  addSheetEntry: vi.fn(),
  fetchSheet: vi.fn(),
  previewLevelUp: vi.fn(),
}));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));

const WAIT = { timeout: 4000 };
const feat = (id, name) => ({
  entry_id: id,
  name,
  kind: "feat",
  level: 2,
  summary: `${name}.`,
  fields: { category: "class" },
  source: { pack_name: "Player Core" },
  eligible: true,
});

const FILTERS = () => ({
  filters: [
    {
      key: "type",
      label: "Type",
      type: "multi",
      choices: [
        { value: "class", label: "Class", count: 61 },
        { value: "general", label: "General", count: 12 },
      ],
    },
    { key: "level", label: "Level", type: "range", range: { min: 1, max: 20 } },
  ],
  sorts: [],
});
const FITS = { type: "class", level: "..6" };
const answer = (over = {}) => ({
  accepts: ["feat"],
  results: [feat("f1", "Lunge"), feat("f2", "Combat Grab")],
  fits: FITS,
  fits_label: "Ossian",
  filters: FILTERS(),
  total: 61,
  per_page: 20,
  ...over,
});
const fParams = (call) =>
  Object.fromEntries(Object.entries(call[2]).filter(([k]) => k.startsWith("f_") || ["all", "page"].includes(k)));

const SUITES = [
  {
    name: "Add to the sheet",
    mock: () => sheets.fetchSheetPicker,
    show: async () => {
      render(<AddFromContent campaignId="c1" sheetId="s1" definition={{}} field="feats" onAdded={() => {}} onClose={() => {}} />);
    },
  },
  {
    name: "Level up's feat step",
    mock: () => sheets.fetchLevelOptions,
    show: async () => {
      sheets.fetchSheet.mockResolvedValue({ id: "s1", version: 1, data: { name: "Ossian Vale", level: 6 } });
      sheets.previewLevelUp.mockResolvedValue({
        from_level: 6,
        to_level: 7,
        steps: [{ id: "feat_class", kind: "feat", label: "Class feat", category: "class", done: false, blocking: "Choose a feat first." }],
        changes: [],
        valid: false,
        missing: ["feat_class"],
        problems: [],
      });
      render(
        <MemoryRouter initialEntries={["/campaigns/c1/wiki/e1/sheet/level-up"]}>
          <Routes>
            <Route path="/campaigns/:id/wiki/:entryId/sheet/level-up" element={<LevelUp />} />
          </Routes>
        </MemoryRouter>,
      );
      await screen.findByRole("heading", { level: 1, name: "Class feat" }, WAIT);
    },
  },
];

describe.each(SUITES)("Fit filters · $name", ({ mock, show }) => {
  afterEach(() => vi.clearAllMocks());

  it("asks with no f_* first, then with what fits, and sets the row to it", async () => {
    mock().mockResolvedValue(answer());
    await show();
    await waitFor(() => expect(mock()).toHaveBeenCalledTimes(2), WAIT);
    expect(fParams(mock().mock.calls[0])).toEqual({});
    expect(fParams(mock().mock.calls[1])).toEqual({ f_type: "class", f_level: "..6" });
    const row = await screen.findByRole("group", { name: "Filter feats" });
    expect(within(row).getByRole("button", { name: /^Class/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(row).getByRole("button", { name: /^General/ })).toHaveAttribute("aria-pressed", "false");
    expect(within(row).getByLabelText("Highest level")).toHaveValue("6");
    expect(screen.getByText("· fit Ossian")).toBeInTheDocument();
    expect(screen.getByText("· 2 set")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Feats" })).toBeInTheDocument();
  });

  it("reads the sheet routes' shape: filters as a list, sorts beside it", async () => {
    // What /picker and /options really send (#1243 render check): the row was
    // empty when only the nested /reference/filters shape was read.
    mock().mockResolvedValue(answer({ filters: FILTERS().filters, sorts: [] }));
    await show();
    const row = await screen.findByRole("group", { name: "Filter feats" });
    expect(within(row).getByRole("button", { name: /^Class/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("draws only the answer asked with the fit, so the counts and the total agree", async () => {
    mock()
      .mockResolvedValueOnce(answer({ total: 99, filters: FILTERS() }))
      .mockResolvedValue(answer({ total: 7 }));
    await show();
    await screen.findByText("7");
    expect(screen.queryByText("99")).toBeNull();
    expect(fParams(mock().mock.calls[1])).toEqual({ f_type: "class", f_level: "..6" });
  });

  it("shows a row that cannot be taken greyed with its reason, and will not choose it", async () => {
    mock().mockResolvedValue(answer({ results: [{ ...feat("f9", "Shatter Defenses"), eligible: false, why: "Needs level 6." }] }));
    const user = userEvent.setup();
    await show();
    const rowBtn = await screen.findByRole("button", { name: /Shatter Defenses/ });
    expect(rowBtn).toHaveTextContent("Needs level 6.");
    await user.click(rowBtn);
    expect(rowBtn.closest("li")).toHaveClass("is-muted");
  });

  it("renders each choice's count", async () => {
    mock().mockResolvedValue(answer());
    await show();
    const row = await screen.findByRole("group", { name: "Filter feats" });
    expect(within(row).getByRole("button", { name: "Class 61" })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "General 12" })).toBeInTheDocument();
  });

  it("asks for the whole selection when a filter changes, and drops 'fit' once it differs", async () => {
    mock().mockResolvedValue(answer());
    const user = userEvent.setup();
    await show();
    await screen.findByText("· fit Ossian");
    await waitFor(() => expect(mock()).toHaveBeenCalledTimes(2), WAIT);
    await user.click(screen.getByRole("button", { name: "General 12" }));
    await waitFor(() => expect(fParams(mock().mock.calls.at(-1))).toEqual({ f_type: "class,general", f_level: "..6" }), WAIT);
    expect(screen.queryByText("· fit Ossian")).toBeNull();
    expect(screen.getByText("· 2 set")).toBeInTheDocument();
  });

  it("'Show every one' asks with all=1, clears the row and drops 'fit'", async () => {
    mock().mockResolvedValue(answer());
    const user = userEvent.setup();
    await show();
    await screen.findByText("· fit Ossian");
    await waitFor(() => expect(mock()).toHaveBeenCalledTimes(2), WAIT);
    await user.click(screen.getByRole("button", { name: "Show every one" }));
    await waitFor(() => expect(fParams(mock().mock.calls.at(-1))).toEqual({ all: 1 }), WAIT);
    expect(screen.queryByText(/fit Ossian/)).toBeNull();
    expect(screen.queryByText(/ set$/)).toBeNull();
    expect(within(screen.getByRole("group", { name: "Filter feats" })).getByRole("button", { name: /^Class/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("pages when there is more than one page, and goes back to page 1 after a filter", async () => {
    mock().mockResolvedValue(answer({ total: 61 }));
    const user = userEvent.setup();
    await show();
    const pages = await screen.findByRole("navigation", { name: "Pages" });
    await waitFor(() => expect(mock()).toHaveBeenCalledTimes(2), WAIT);
    await user.click(within(pages).getByRole("button", { name: "Page 2" }));
    await waitFor(() => expect(fParams(mock().mock.calls.at(-1))).toEqual({ f_type: "class", f_level: "..6", page: 2 }), WAIT);
    await user.click(screen.getByRole("button", { name: "General 12" }));
    await waitFor(() => expect(fParams(mock().mock.calls.at(-1)).page).toBeUndefined(), WAIT);
  });

  it("with no fits at all, shows no 'fit' text and asks once", async () => {
    mock().mockResolvedValue(answer({ fits: {}, fits_label: null }));
    await show();
    await screen.findByRole("group", { name: "Filter feats" });
    expect(screen.queryByText(/fit /)).toBeNull();
    expect(screen.queryByRole("button", { name: "Show every one" })).toBeNull();
    expect(mock()).toHaveBeenCalledTimes(1);
  });

  it("an older answer with no fits or filters still lists, with no row", async () => {
    mock().mockResolvedValue({ accepts: ["feat"], results: [feat("f1", "Lunge")] });
    await show();
    expect(await screen.findByRole("button", { name: /^Lunge/ })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /^Filter/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Show every one" })).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Pages" })).toBeNull();
  });
});
