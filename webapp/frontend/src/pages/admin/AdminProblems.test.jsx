/** ADMIN-17 · Problems (#1396). */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminProblems from "./AdminProblems.jsx";

const api = vi.hoisted(() => ({
  fetchProblems: vi.fn(),
  adminProcessAgain: vi.fn(),
  adminNewSummary: vi.fn(),
  adminStopProcessing: vi.fn(),
  adminSuggestAgain: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const ago = (hours) => new Date(Date.now() - hours * 3_600_000 - 60_000).toISOString();
const PROBLEM = (over = {}) => ({
  kind: "recording",
  stuck: false,
  campaign_id: "c1",
  campaign_name: "The Amberwake Accord",
  owner_name: "Dana",
  session_id: "s1",
  session_number: 14,
  reason: "The transcriber didn’t answer.",
  since: ago(1),
  actions: ["process"],
  summary_only: false,
  replaces: false,
  for_gm: null,
  ...over,
});

function renderPage(rows) {
  api.fetchProblems.mockResolvedValue(rows);
  render(
    <MemoryRouter>
      <AdminProblems />
    </MemoryRouter>,
  );
}

const press = async (user, label) => {
  await user.click(await screen.findByRole("button", { name: new RegExp(`^${label}`) }));
  return screen.getByRole("dialog", { name: label });
};

beforeEach(() => {
  vi.clearAllMocks();
  for (const name of Object.keys(api)) api[name].mockResolvedValue({ detail: "ok" });
});

describe("AdminProblems", () => {
  it("says so when nothing is wrong", async () => {
    renderPage([]);
    expect(await screen.findByText("Nothing failed in the last 30 days, and nothing is stuck.")).toBeVisible();
  });

  it("processes a recording that failed again, once confirmed", async () => {
    const user = userEvent.setup();
    renderPage([PROBLEM()]);
    expect(await screen.findByText("Processing the recording of Session 14 failed")).toBeVisible();
    expect(screen.getByText("The transcriber didn’t answer.")).toBeVisible();
    const dialog = await press(user, "Process the recording again");
    expect(dialog).toHaveTextContent(
      "Wayside Table writes a new transcript and summary of Session 14 of The Amberwake Accord. Wayside Table tells its GMs that you did this.",
    );
    api.fetchProblems.mockResolvedValue([]);
    await user.click(within(dialog).getByRole("button", { name: "Process the recording again" }));
    expect(await screen.findByText(/Nothing failed/)).toBeVisible();
    expect(api.adminProcessAgain).toHaveBeenCalledWith("s1");
  });

  it("stops one that is stuck", async () => {
    const user = userEvent.setup();
    renderPage([PROBLEM({ stuck: true, reason: null, since: ago(2), actions: ["stop", "process"] })]);
    expect(await screen.findByText("Processing the recording of Session 14 is stuck")).toBeVisible();
    expect(screen.getByText("Nothing has happened for 2 hours.")).toBeVisible();
    const dialog = await press(user, "Stop processing");
    expect(dialog).toHaveTextContent("It keeps the recording, so you or a GM can process it again.");
    await user.click(within(dialog).getByRole("button", { name: "Stop processing" }));
    await waitFor(() => expect(api.adminStopProcessing).toHaveBeenCalledWith("s1"));
  });

  it("says why it couldn’t, and stays open", async () => {
    const user = userEvent.setup();
    api.adminSuggestAgain.mockRejectedValue(Object.assign(new Error("This costs 60 credits."), { status: 409 }));
    renderPage([PROBLEM({ kind: "wiki_suggestions", actions: ["wiki_suggestions"] })]);
    const dialog = await press(user, "Suggest wiki updates again");
    await user.click(within(dialog).getByRole("button", { name: "Suggest wiki updates again" }));
    expect(await within(dialog).findByText("This costs 60 credits.")).toBeVisible();
  });

  it("says what a summary goes on from, and what a GM can restore", async () => {
    const user = userEvent.setup();
    renderPage([PROBLEM({ summary_only: true, replaces: true })]);
    expect(await press(user, "Process the recording again")).toHaveTextContent(
      "goes on from the transcript it has, and writes the summary of Session 14 of The Amberwake Accord. A GM can restore the current one.",
    );
  });

  it("leaves a picture to the GM, and has words for every kind", async () => {
    renderPage([
      PROBLEM({ kind: "map", session_id: null, session_number: null, actions: [], for_gm: "upload" }),
      ...["summary", "story", "titles", "recap_email"].map((kind) => PROBLEM({ kind })),
      ...["wiki_draft", "prep"].map((kind) => PROBLEM({ kind, session_id: null, actions: [], for_gm: "retry" })),
    ]);
    expect(await screen.findByText("Preparing a map failed")).toBeVisible();
    expect(screen.getByText("A GM needs to upload the picture again.")).toBeVisible();
    expect(screen.getAllByText("A GM can try this again.")).toHaveLength(2);
    expect(screen.queryByText(/undefined/)).toBeNull();
    expect(screen.getAllByRole("row")).toHaveLength(8);
  });

  it("keeps the last answer when it can’t be read again", async () => {
    renderPage([]);
    await screen.findByText(/Nothing failed/);
    expect(screen.queryByText("Wayside Table couldn’t load the problems")).toBeNull();
  });
});
