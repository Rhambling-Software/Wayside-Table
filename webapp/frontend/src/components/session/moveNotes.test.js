/**
 * Moving a table note (#811, #730): the one way, shared by the Sessions list
 * and a cancelled session's page.
 */

import { moveTableNote } from "./moveNotes.js";
import * as sessionsApi from "../../api/sessions.js";

vi.mock("../../api/sessions.js", () => ({
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
}));

beforeEach(() => vi.clearAllMocks());

it("replaces the target's table note, claiming the version it replaces", async () => {
  sessionsApi.fetchSessionNotes.mockResolvedValue({
    table: { content: "Bring the ledger.", updated_at: "2026-09-15T00:00:00Z" },
  });
  sessionsApi.saveSessionNote.mockResolvedValue({ content: "The seal." });
  await moveTableNote("s-14", "  The seal.  ");
  expect(sessionsApi.saveSessionNote).toHaveBeenCalledWith(
    "s-14",
    "table",
    "The seal.",
    "2026-09-15T00:00:00Z",
    "moved",
  );
});

it("says there was no note, when there was none", async () => {
  sessionsApi.fetchSessionNotes.mockResolvedValue({ table: null });
  await moveTableNote("s-14", "The seal.");
  expect(sessionsApi.saveSessionNote).toHaveBeenCalledWith("s-14", "table", "The seal.", null, "moved");
});
