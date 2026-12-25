/**
 * Import from Pathbuilder (#958): the dialog, with the two servers it talks to
 * mocked: pathbuilder2e.com (the browser's own fetch) and Wayside Table's routes.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError } from "../../api/client.js";
import { ImportPathbuilder } from "./ImportPathbuilder.jsx";
import { cleanCode, pathbuilderUrl } from "./pathbuilder.js";

const api = vi.hoisted(() => ({
  importPathbuilderJson: vi.fn(),
  importPathbuilderPdf: vi.fn(),
  importPathbuilderCharacterJson: vi.fn(),
  importPathbuilderCharacterPdf: vi.fn(),
}));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const BUILD = { success: true, build: { name: "Ossian Vale", class: "Rogue", level: 6 } };

function preview(extra = {}) {
  return {
    mode: "create",
    committed: false,
    format: "json",
    name: "Ossian Vale",
    sheet_id: null,
    version: null,
    needs_confirmation: false,
    data: { name: "Ossian Vale", class: "Rogue", level: 6 },
    values: {},
    changes: [],
    report: {
      read: [
        { path: "name", label: "Name", value: "Ossian Vale", source: "name" },
        { path: "level", label: "Level", value: 6, source: "level" },
      ],
      not_read: [],
      warnings: [],
      entries: [],
      checks: [],
      counts: { read: 2, not_read: 0, warnings: 0, entries: 0, matched: 0, text: 0 },
    },
    ...extra,
  };
}

function withReport(report, extra = {}) {
  const base = preview();
  return preview({ report: { ...base.report, ...report, counts: { ...base.report.counts, ...report.counts } }, ...extra });
}

function fetchReturns(body, { ok = true, status = 200, text } = {}) {
  globalThis.fetch = vi.fn().mockResolvedValue({
    ok,
    status,
    text: async () => text ?? JSON.stringify(body),
  });
}

function setup(props = {}) {
  const onImported = vi.fn();
  const onClose = vi.fn();
  const onStale = vi.fn();
  render(
    <ImportPathbuilder campaignId="c-1" entryId="e-1" onImported={onImported} onClose={onClose} onStale={onStale} {...props} />,
  );
  return { onImported, onClose, onStale };
}

const readIt = () => userEvent.click(screen.getByRole("button", { name: "Read it" }));

beforeEach(() => {
  api.importPathbuilderJson.mockReset();
  api.importPathbuilderPdf.mockReset();
  api.importPathbuilderCharacterJson.mockReset();
  api.importPathbuilderCharacterPdf.mockReset();
});

describe("the code", () => {
  it("only digits are a code", () => {
    expect(cleanCode(" 484225 ")).toBe("484225");
    expect(cleanCode("48x225")).toBeNull();
    expect(cleanCode("../etc")).toBeNull();
    expect(cleanCode("")).toBeNull();
    expect(pathbuilderUrl("484225")).toBe("https://pathbuilder2e.com/json.php?id=484225");
  });

  it("rejects a code that is not digits before anything is fetched", async () => {
    fetchReturns(BUILD);
    setup();
    await userEvent.type(screen.getByLabelText("Pathbuilder code"), "48x225");
    await readIt();
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter the code as digits only, like 484225.");
    expect(globalThis.fetch).not.toHaveBeenCalled();
    expect(api.importPathbuilderJson).not.toHaveBeenCalled();
  });

  it("fetches the build in the browser, posts it with the code, and shows the preview", async () => {
    fetchReturns(BUILD);
    api.importPathbuilderJson.mockResolvedValue(preview());
    setup();
    await userEvent.type(screen.getByLabelText("Pathbuilder code"), "484225");
    await readIt();
    expect(await screen.findByRole("heading", { name: "Ossian Vale, Rogue 6" })).toBeInTheDocument();
    expect(globalThis.fetch.mock.calls[0][0]).toBe("https://pathbuilder2e.com/json.php?id=484225");
    expect(api.importPathbuilderJson).toHaveBeenCalledWith("c-1", "e-1", { json: BUILD, code: "484225" });
    expect(screen.getByText(/Read: 2 fields/)).toBeInTheDocument();
  });

  it("moves focus to the preview's heading", async () => {
    fetchReturns(BUILD);
    api.importPathbuilderJson.mockResolvedValue(preview());
    setup();
    await userEvent.type(screen.getByLabelText("Pathbuilder code"), "484225");
    await readIt();
    const heading = await screen.findByRole("heading", { name: "Ossian Vale, Rogue 6" });
    await waitFor(() => expect(heading).toHaveFocus());
  });

  it.each([
    ["the network fails", () => (globalThis.fetch = vi.fn().mockRejectedValue(new TypeError("Failed to fetch")))],
    ["a challenge page comes back as HTML", () => fetchReturns(null, { text: "<html>Just a moment…</html>" })],
    ["Pathbuilder says success: false", () => fetchReturns({ success: false })],
    ["Pathbuilder answers 403", () => fetchReturns(null, { ok: false, status: 403, text: "" })],
  ])("hands over the link and the Paste tab when %s", async (_why, arrange) => {
    arrange();
    setup();
    await userEvent.type(screen.getByLabelText("Pathbuilder code"), "484225");
    await readIt();
    const link = await screen.findByRole("link", { name: "this link" });
    expect(link).toHaveAttribute("href", "https://pathbuilder2e.com/json.php?id=484225");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(screen.getByRole("tab", { name: "Paste or file" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText(/Couldn’t fetch it from Pathbuilder/)).toBeInTheDocument();
    expect(api.importPathbuilderJson).not.toHaveBeenCalled();
  });

  it("keeps the code for provenance when what was pasted is posted", async () => {
    fetchReturns(null, { text: "<html></html>" });
    api.importPathbuilderJson.mockResolvedValue(preview());
    setup();
    await userEvent.type(screen.getByLabelText("Pathbuilder code"), "484225");
    await readIt();
    await screen.findByRole("link", { name: "this link" });
    const box = screen.getByLabelText("Paste the JSON");
    await userEvent.click(box);
    await userEvent.paste(JSON.stringify(BUILD));
    await readIt();
    await screen.findByRole("heading", { name: "Ossian Vale, Rogue 6" });
    expect(api.importPathbuilderJson).toHaveBeenCalledWith("c-1", "e-1", { json: BUILD, code: "484225" });
  });
});

describe("paste or file", () => {
  async function toPaste() {
    await userEvent.click(screen.getByRole("tab", { name: "Paste or file" }));
  }

  it("says so when what was pasted is not JSON", async () => {
    setup();
    await toPaste();
    await userEvent.click(screen.getByLabelText("Paste the JSON"));
    await userEvent.paste("{not json");
    await readIt();
    expect(await screen.findByRole("alert")).toHaveTextContent("That isn’t valid JSON.");
    expect(api.importPathbuilderJson).not.toHaveBeenCalled();
  });

  it("says so when nothing was pasted", async () => {
    setup();
    await toPaste();
    await readIt();
    expect(await screen.findByRole("alert")).toHaveTextContent("Paste the JSON first.");
  });

  it("puts a chosen .json file into the box", async () => {
    setup();
    await toPaste();
    const file = new File([JSON.stringify(BUILD)], "ossian.json", { type: "application/json" });
    await userEvent.upload(screen.getByLabelText("Or choose a .json file"), file);
    await waitFor(() => expect(screen.getByLabelText("Paste the JSON")).toHaveValue(JSON.stringify(BUILD)));
  });

  it("shows what the server said when it refuses", async () => {
    api.importPathbuilderJson.mockRejectedValue(new ApiError("Pathbuilder builds are for Pathfinder 2e.", 422, {}));
    setup();
    await toPaste();
    await userEvent.click(screen.getByLabelText("Paste the JSON"));
    await userEvent.paste("{}");
    await readIt();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Pathbuilder builds are for Pathfinder 2e.");
    await waitFor(() => expect(alert).toHaveFocus());
  });
});

describe("the sheet PDF", () => {
  it("posts the file and shows the preview", async () => {
    api.importPathbuilderPdf.mockResolvedValue(preview({ format: "sheet" }));
    setup();
    await userEvent.click(screen.getByRole("tab", { name: "Character sheet PDF" }));
    const file = new File(["%PDF-1.7"], "ossian.pdf", { type: "application/pdf" });
    await userEvent.upload(screen.getByLabelText("Character sheet PDF", { selector: "input" }), file);
    await readIt();
    expect(await screen.findByRole("heading", { name: "Ossian Vale, Rogue 6" })).toBeInTheDocument();
    expect(api.importPathbuilderPdf).toHaveBeenCalledWith("c-1", "e-1", { file, code: null });
  });

  it("asks for the file when there is none", async () => {
    setup();
    await userEvent.click(screen.getByRole("tab", { name: "Character sheet PDF" }));
    await readIt();
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose the PDF first.");
  });
});

async function toPreview(answer, props = {}) {
  fetchReturns(BUILD);
  api.importPathbuilderJson.mockResolvedValueOnce(answer);
  const handlers = setup(props);
  await userEvent.type(screen.getByLabelText("Pathbuilder code"), "484225");
  await readIt();
  await screen.findByRole("heading", { name: "Ossian Vale, Rogue 6" });
  return handlers;
}

describe("the preview", () => {
  it("keeps what was not read in view, with its reasons", async () => {
    await toPreview(
      withReport({
        not_read: [
          { source: "pets", value: "Grim", reason: "Wayside Table has no place for it." },
          { source: "mods", value: null, reason: "Not part of the sheet." },
        ],
        counts: { not_read: 2 },
      }),
    );
    const sec = screen.getByRole("region", { name: "Not read (2)" });
    expect(within(sec).getByText(/Wayside Table has no place for it\./)).toBeVisible();
    expect(within(sec).getByText(/Not part of the sheet\./)).toBeVisible();
  });

  it("draws no Not read section when everything was read", async () => {
    await toPreview(preview());
    expect(screen.queryByText(/Not read/)).toBeNull();
  });

  it("says one field and one warning in the singular", async () => {
    await toPreview(
      withReport({ read: [{ path: "name", label: "Name", value: "Ossian Vale", source: "name" }], warnings: ["Check the feats."], counts: { read: 1 } }),
    );
    expect(screen.getByText("Read: 1 field")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Warning" })).toBeInTheDocument();
    expect(screen.getByText("Check the feats.")).toBeInTheDocument();
  });

  it("counts the entries matched and kept as text, and lists them", async () => {
    await toPreview(
      withReport({
        entries: [
          { field: "feats", label: "Feats", name: "Toughness", status: "matched", match: { name: "Toughness", pack_name: "Core" } },
          { field: "feats", label: "Feats", name: "Homebrew Trick", status: "text", match: null },
        ],
        counts: { entries: 2, matched: 1, text: 1 },
      }),
    );
    expect(screen.getByText("1 matched to the loaded content, 1 kept as text.")).toBeInTheDocument();
    expect(screen.getByText(/Feats: Homebrew Trick/)).toBeInTheDocument();
  });

  it("names a number that differs from Wayside Table's, and leaves out the ones that agree", async () => {
    await toPreview(
      withReport({
        checks: [
          { path: "ac", label: "AC", theirs: 23, ours: 21, ok: false },
          { path: "hp.max", label: "Hit points maximum", theirs: 68, ours: 68, ok: true },
        ],
        warnings: ["1 of 2 numbers Pathbuilder worked out differ from what Wayside Table works out from this sheet: AC (23 against 21)."],
      }),
    );
    expect(screen.getByText("AC: Pathbuilder 23, Wayside Table 21")).toBeInTheDocument();
    expect(screen.queryByText(/Hit points maximum: Pathbuilder/)).toBeNull();
    expect(screen.getByText(/Differences usually mean rules content/)).toBeInTheDocument();
    // The server's sentence about the same numbers is not said twice.
    expect(screen.queryByRole("heading", { name: "Warning" })).toBeNull();
  });

  it("lists what an update changes", async () => {
    await toPreview(
      preview({
        mode: "update",
        sheet_id: "s-1",
        version: 4,
        changes: [{ path: "level", label: "Level", from: 5, to: 6 }],
      }),
    );
    expect(screen.getByText("Level: 5 → 6")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Update the sheet" })).toBeInTheDocument();
  });
});

describe("saving", () => {
  it("sends the previewed version, and reports the answer", async () => {
    const { onImported } = await toPreview(preview({ mode: "update", sheet_id: "s-1", version: 4 }));
    const saved = preview({ mode: "update", committed: true, version: 5, sheet: { id: "s-1" } });
    api.importPathbuilderJson.mockResolvedValueOnce(saved);
    await userEvent.click(screen.getByRole("button", { name: "Update the sheet" }));
    await waitFor(() => expect(onImported).toHaveBeenCalledWith(saved));
    expect(api.importPathbuilderJson).toHaveBeenLastCalledWith(
      "c-1",
      "e-1",
      { json: BUILD, code: "484225" },
      { commit: true, expectedVersion: 4, replace: false },
    );
  });

  it("saves a new sheet without a version", async () => {
    const { onImported } = await toPreview(preview());
    api.importPathbuilderJson.mockResolvedValueOnce(preview({ committed: true, sheet: { id: "s-9" } }));
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(onImported).toHaveBeenCalled());
    expect(api.importPathbuilderJson.mock.calls.at(-1)[3]).toEqual({ commit: true, expectedVersion: null, replace: false });
  });

  it("holds what is typed first, and sends the version that gives", async () => {
    const onBeforeCommit = vi.fn().mockResolvedValue(7);
    const { onImported } = await toPreview(preview({ mode: "update", sheet_id: "s-1", version: 4 }), { onBeforeCommit });
    api.importPathbuilderJson.mockResolvedValueOnce(preview({ mode: "update", committed: true, sheet: { id: "s-1" } }));
    await userEvent.click(screen.getByRole("button", { name: "Update the sheet" }));
    await waitFor(() => expect(onImported).toHaveBeenCalled());
    expect(onBeforeCommit).toHaveBeenCalledTimes(1);
    expect(api.importPathbuilderJson.mock.calls.at(-1)[3].expectedVersion).toBe(7);
  });

  it("asks before replacing a sheet from somewhere else, and says so to the server", async () => {
    const { onImported } = await toPreview(preview({ mode: "replace", needs_confirmation: true, sheet_id: "s-1", version: 2 }));
    const replace = screen.getByRole("button", { name: "Replace the sheet" });
    expect(replace).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(replace);
    expect(api.importPathbuilderJson).toHaveBeenCalledTimes(1); // the preview only
    await userEvent.click(screen.getByRole("checkbox", { name: "Replace this page’s sheet" }));
    api.importPathbuilderJson.mockResolvedValueOnce(preview({ mode: "replace", committed: true, sheet: { id: "s-1" } }));
    await userEvent.click(screen.getByRole("button", { name: "Replace the sheet" }));
    await waitFor(() => expect(onImported).toHaveBeenCalled());
    expect(api.importPathbuilderJson.mock.calls.at(-1)[3]).toEqual({ commit: true, expectedVersion: 2, replace: true });
  });

  it("on a stale sheet, hands the page the current one and previews again against it", async () => {
    const { onStale, onImported } = await toPreview(
      preview({ mode: "update", sheet_id: "s-1", version: 4, changes: [{ path: "level", label: "Level", from: 5, to: 6 }] }),
    );
    api.importPathbuilderJson
      .mockRejectedValueOnce(new ApiError("The sheet changed.", 409, { detail: "The sheet changed.", current: { id: "s-1", version: 6 } }))
      .mockResolvedValueOnce(preview({ mode: "update", sheet_id: "s-1", version: 6, changes: [{ path: "level", label: "Level", from: 4, to: 6 }] }));
    await userEvent.click(screen.getByRole("button", { name: "Update the sheet" }));
    expect(await screen.findByText(/The sheet changed while you were looking/)).toBeInTheDocument();
    expect(onStale).toHaveBeenCalledWith({ id: "s-1", version: 6 });
    expect(screen.getByText("Level: 4 → 6")).toBeInTheDocument();
    expect(onImported).not.toHaveBeenCalled();
  });

  it("says Wayside Table is busy on a 503, and tries again on request", async () => {
    const { onImported } = await toPreview(preview());
    api.importPathbuilderJson.mockRejectedValueOnce(new ApiError("busy", 503, {}));
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Wayside Table is busy reading other files. Try again in a moment.");
    api.importPathbuilderJson.mockResolvedValueOnce(preview({ committed: true, sheet: { id: "s-9" } }));
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(onImported).toHaveBeenCalled());
  });

  it("goes Back to the choice", async () => {
    await toPreview(preview());
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Pathbuilder code")).toBeInTheDocument();
  });
});

describe("a new character (#1388)", () => {
  const paste = async () => {
    await userEvent.click(screen.getByRole("tab", { name: "Paste or file" }));
    await userEvent.click(screen.getByLabelText("Paste the JSON"));
    await userEvent.paste(JSON.stringify(BUILD));
    await readIt();
  };

  it("previews against the new-character route and says it makes the page, for you", async () => {
    api.importPathbuilderCharacterJson.mockResolvedValue(preview({ new_page: true }));
    setup({ entryId: null, newFor: { forUserId: null, whose: null } });
    await paste();
    await screen.findByRole("heading", { name: "Ossian Vale, Rogue 6" });
    expect(api.importPathbuilderCharacterJson).toHaveBeenCalledWith(
      "c-1",
      { json: BUILD, code: null },
      { forUserId: null, characterId: null },
    );
    expect(api.importPathbuilderJson).not.toHaveBeenCalled();
    expect(screen.getByText(/makes a new character for you: a page in the wiki/)).toBeInTheDocument();
    expect(screen.queryByText(/This page has no sheet yet/)).toBeNull();
  });

  it("names the player a GM is making it for, sends them, and hands back the new page", async () => {
    api.importPathbuilderCharacterJson.mockResolvedValue(preview({ new_page: true }));
    const { onImported } = setup({ entryId: null, newFor: { forUserId: "u-7", whose: "Marcus" } });
    await paste();
    await screen.findByText(/makes a new character for Marcus/);
    api.importPathbuilderCharacterJson.mockResolvedValueOnce(
      preview({ committed: true, new_page: true, lore_entry_id: "e-new", sheet: { id: "s-9" } }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(onImported).toHaveBeenCalledWith(expect.objectContaining({ lore_entry_id: "e-new" })));
    expect(api.importPathbuilderCharacterJson.mock.calls.at(-1)[2]).toEqual({
      commit: true,
      forUserId: "u-7",
      characterId: null,
      requestId: expect.any(String),
    });
  });

  it("saves again under the same id when the answer was lost, so one character is made (#1753)", async () => {
    api.importPathbuilderCharacterJson.mockResolvedValue(preview({ new_page: true }));
    const { onImported } = setup({ entryId: null, newFor: {} });
    await paste();
    await screen.findByRole("button", { name: "Import" });
    api.importPathbuilderCharacterJson.mockRejectedValueOnce(new Error("network down"));
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(onImported).toHaveBeenCalled());
    const [lost, again] = api.importPathbuilderCharacterJson.mock.calls.slice(-2).map((c) => c[2].requestId);
    expect(again).toBe(lost);
    expect(lost).toBeTruthy();
  });

  it("says so when the file can't be read (#1753)", async () => {
    setup();
    await userEvent.click(screen.getByRole("tab", { name: "Paste or file" }));
    const file = new File(["{}"], "wren.json", { type: "application/json" });
    file.text = () => Promise.reject(new Error("gone"));
    fireEvent.change(document.querySelector("input[type=file]"), { target: { files: [file] } });
    expect(await screen.findByText(/couldn’t read that file/)).toBeInTheDocument();
  });
});
