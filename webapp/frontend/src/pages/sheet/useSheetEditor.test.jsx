/** When the sheet editor saves, and what it sends (#1748). */
import { act, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { DEBOUNCE, editorReducer, initialEditor, readDraft } from "./editState.js";
import { useSheetEditor } from "./useSheetEditor.js";
import { buildSheet } from "./sheetFixtures.js";

const sheets = vi.hoisted(() => ({ fetchSheet: vi.fn(), patchSheet: vi.fn() }));
vi.mock("../../api/sheets.js", async (o) => ({ ...(await o()), ...sheets }));

const page = buildSheet("pf2e", "ossian-vale-level-6", {
  changes: { access: { role: "owner", can_edit: true, can_lock: false } },
});
const NAME = page.sheet.data.name;
const ROW = page.sheet.entries[0];
const wrapper = ({ children }) => <MemoryRouter>{children}</MemoryRouter>;
const start = () => renderHook(() => useSheetEditor({ campaignId: "c", entryId: "e", result: page }), { wrapper });
const tick = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
const refusal = (status, message, body = {}) => Object.assign(new Error(message), { status, body: { detail: message, ...body } });
const later = () => {
  let ok;
  const promise = new Promise((resolve) => {
    ok = resolve;
  });
  return { promise, ok };
};
const answer = (version, data = {}) => ({ ...page.sheet, version, data: { ...page.sheet.data, ...data } });
/** The server: each save lands on the last, one version on. */
const server = () => {
  let held = page.sheet;
  return async (_c, _s, body) => {
    held = { ...held, version: held.version + 1, data: { ...held.data, ...body.data } };
    return held;
  };
};
const sent = () => sheets.patchSheet.mock.calls.map((c) => c[2]);

beforeEach(() => {
  vi.clearAllMocks();
  sheets.patchSheet.mockReset();
  window.localStorage.clear();
  vi.useFakeTimers();
});
afterEach(() => vi.useRealTimers());

it("puts back a field typed back while its save is on its way", async () => {
  const first = later();
  sheets.patchSheet.mockReturnValueOnce(first.promise).mockResolvedValue(answer(101));
  const h = start();
  act(() => h.result.current.edit("name", "Oops"));
  await tick(DEBOUNCE);
  act(() => h.result.current.edit("name", NAME));
  await act(async () => first.ok(answer(100, { name: "Oops" })));
  await tick(DEBOUNCE);
  expect(sent().at(-1)).toMatchObject({ expected_version: 100, data: { name: NAME } });
  expect(h.result.current.sheet.data.name).toBe(NAME);
});

it("waits for the save on its way, then sends the rest and gives the new version", async () => {
  const first = later();
  sheets.patchSheet.mockReturnValueOnce(first.promise).mockResolvedValueOnce(answer(101, { name: "New and longer" }));
  const h = start();
  act(() => h.result.current.edit("name", "New"));
  await tick(DEBOUNCE);
  act(() => h.result.current.edit("name", "New and longer"));
  let out = null;
  act(() => {
    h.result.current.flush().then((r) => {
      out = r;
    });
  });
  await tick(0);
  expect(out).toBeNull();
  expect(sheets.patchSheet).toHaveBeenCalledTimes(1);
  await act(async () => first.ok(answer(100, { name: "New" })));
  await tick(0);
  expect(out).toEqual({ status: "saved", version: 101 });
  expect(sent()[1]).toMatchObject({ expected_version: 100, data: { name: "New and longer" } });
});

it("sends what was typed after the save on its way when the page is left", async () => {
  const first = later();
  sheets.patchSheet.mockReturnValueOnce(first.promise).mockResolvedValueOnce(answer(101, { name: "New and longer" }));
  const h = start();
  act(() => h.result.current.edit("name", "New"));
  await tick(DEBOUNCE);
  act(() => h.result.current.edit("name", "New and longer"));
  h.unmount();
  expect(sheets.patchSheet).toHaveBeenCalledTimes(1);
  await act(async () => first.ok(answer(100, { name: "New" })));
  await tick(0);
  expect(sent()[1]).toMatchObject({ expected_version: 100, data: { name: "New and longer" } });
  // Nothing is left on the device to be offered as unsaved next time.
  expect(readDraft(page.sheet.id)).toBeNull();
});

it("saves at once when the page is left before the typing settles", async () => {
  sheets.patchSheet.mockImplementation(server());
  const h = start();
  act(() => h.result.current.edit("name", "Quick"));
  h.unmount();
  await tick(0);
  expect(sent()).toEqual([expect.objectContaining({ data: { name: "Quick" } })]);
  expect(readDraft(page.sheet.id)).toBeNull();
});

it("keeps the draft on the device when the last save fails", async () => {
  sheets.patchSheet.mockRejectedValue(new Error("offline"));
  const h = start();
  act(() => h.result.current.edit("name", "Quick"));
  h.unmount();
  await tick(0);
  expect(readDraft(page.sheet.id).draft.data).toEqual({ name: "Quick" });
});

it("saves at once when the tab is hidden", async () => {
  sheets.patchSheet.mockImplementation(server());
  const h = start();
  act(() => h.result.current.edit("name", "Quick"));
  const hidden = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  hidden.mockRestore();
  await tick(0);
  expect(sent()).toHaveLength(1);
  // …and once: the timer has nothing left to send.
  await tick(DEBOUNCE * 2);
  expect(sent()).toHaveLength(1);
});

it("a locked row does not stop every later save", async () => {
  const locked = { ...page.sheet, locked_paths: ["view:main:0", ROW.field] };
  sheets.patchSheet.mockImplementation(async (_c, _s, body) => {
    if (body.entries) throw refusal(403, "Feats is locked by the GM.");
    return { ...locked, version: 99, data: { ...locked.data, ...body.data } };
  });
  sheets.fetchSheet.mockResolvedValue(locked);
  const h = start();
  act(() => h.result.current.editEntry(ROW.id, "notes", "mine"));
  await tick(DEBOUNCE);
  act(() => h.result.current.edit("name", "New name"));
  await tick(DEBOUNCE);
  expect(sent().at(-1).data).toEqual({ name: "New name" });
  expect(h.result.current.state.save).toBe("saved");
});

it("a corrected row saves by itself after a refusal", async () => {
  sheets.patchSheet
    .mockRejectedValueOnce(refusal(422, "no", { errors: [{ path: "entries.x.qty", message: "is a number" }] }))
    .mockResolvedValue(answer(100));
  const h = start();
  act(() => h.result.current.editEntry(ROW.id, "qty", 999));
  await tick(DEBOUNCE);
  expect(h.result.current.state).toMatchObject({ save: "failed", retryable: false });
  act(() => h.result.current.editEntry(ROW.id, "qty", 7));
  await tick(DEBOUNCE);
  expect(sheets.patchSheet).toHaveBeenCalledTimes(2);
});

it("a sheet read again during a conflict keeps the question, about the newest version", () => {
  let s = editorReducer(initialEditor, { type: "reset", sheet: page.sheet });
  s = editorReducer(s, { type: "edit", path: "name", value: "Mine" });
  s = editorReducer(s, { type: "conflict", current: { ...page.sheet, version: 50 } });
  s = editorReducer(s, { type: "adopt", sheet: { ...page.sheet, version: 51 }, keepDraft: true });
  expect(s).toMatchObject({ save: "conflict", draft: { data: { name: "Mine" } }, current: { version: 51 } });
  s = editorReducer(s, { type: "keepMine" });
  expect(s.base).toBe(51);
  expect(s.draft.data.name).toBe("Mine");
});
