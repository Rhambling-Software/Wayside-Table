/**
 * Starting a thread (CAMP-19's form). The default audience is the one
 * CAMP-19 warns is easy to invert, so it is asserted for both readers.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import NewThread from "./NewThread.jsx";
import { CAMPAIGN, MEMBERS } from "./testData.js";

const api = vi.hoisted(() => ({
  user: { id: "u-priya" },
  startThread: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchQuestPages: vi.fn(),
  fetchSession: vi.fn(),
  searchCampaign: vi.fn(),
}));
vi.mock("../../api/discussions.js", () => ({ startThread: api.startThread }));
vi.mock("../../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  fetchMembers: api.fetchMembers,
  fetchLoreEntry: api.fetchLoreEntry,
}));
vi.mock("../../api/planning.js", () => ({ fetchQuestPages: api.fetchQuestPages }));
vi.mock("../../api/sessions.js", () => ({ fetchSession: api.fetchSession }));
vi.mock("../../api/search.js", () => ({ searchCampaign: api.searchCampaign }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: api.user }) }));
// The leave guard needs the data router's blocker; this form is not what it tests.
vi.mock("../../ui/useLeaveGuard.js", () => ({ useLeaveGuard: () => {} }));

function renderForm(path = `/campaigns/${CAMPAIGN}/discussions/new`) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/campaigns/:id/discussions/new" element={<NewThread />} />
        <Route path="/campaigns/:id/discussions/:threadId" element={<p>The new thread</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.user = { id: "u-priya" };
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchQuestPages.mockResolvedValue([
    { id: "q1", title: "Where Sister Quill has been" },
    { id: "q2", title: "The Tidewatch ledger" },
  ]);
  api.searchCampaign.mockResolvedValue({ items: [] });
  api.startThread.mockResolvedValue({ id: "t9" });
});
afterEach(() => vi.clearAllMocks());

it("starts a player at the narrowest audience, and says what that means", async () => {
  renderForm();
  expect(await screen.findByRole("button", { name: "Who can see this: Just you and the GM" })).toBeInTheDocument();
  expect(
    screen.getByText("The narrowest, to start. You or the GM can widen it later; narrowing it later hides what was already said."),
  ).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: "A question" })).toHaveAttribute("aria-checked", "true");
  expect(screen.getByRole("button", { name: "Ask" })).toBeInTheDocument();
});

it("starts a GM at the table", async () => {
  api.user = { id: "u-dana" };
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  renderForm();
  expect(await screen.findByRole("button", { name: "Who can see this: Everyone at the table" })).toBeInTheDocument();
});

it("asks, and goes to the new thread", async () => {
  const user = userEvent.setup();
  renderForm();
  await screen.findByRole("button", { name: /Who can see this/ });
  await user.type(screen.getByRole("textbox", { name: "The question" }), "Can I bring a guest on Monday?");
  await user.type(screen.getByRole("textbox", { name: "Message" }), "My cousin is in town.");
  await user.click(screen.getByRole("button", { name: "Ask" }));
  expect(api.startThread).toHaveBeenCalledWith(CAMPAIGN, {
    kind: "question",
    title: "Can I bring a guest on Monday?",
    body: "My cousin is in town.",
    audience: { kind: "mine" },
    about: null,
  });
  expect(await screen.findByText("The new thread")).toBeInTheDocument();
});

it("says what is missing rather than posting nothing", async () => {
  const user = userEvent.setup();
  renderForm();
  await screen.findByRole("button", { name: /Who can see this/ });
  await user.click(screen.getByRole("button", { name: "Ask" }));
  expect(screen.getByText("Write the question.")).toBeInTheDocument();
  expect(screen.getByText("Write a message.")).toBeInTheDocument();
  expect(api.startThread).not.toHaveBeenCalled();
});

it("hangs a rumour on a quest, and only a rumour", async () => {
  const user = userEvent.setup();
  renderForm();
  await screen.findByRole("button", { name: /Who can see this/ });
  expect(screen.getByRole("searchbox", { name: /About/ })).toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "A rumor" }));
  const quest = await screen.findByRole("combobox", { name: "About which quest" });
  // D196/W10: no quest is pre-selected — choosing one is the writer's own.
  await waitFor(() => expect(quest).toHaveValue(""));
  await user.selectOptions(quest, "q1");
  expect(screen.queryByRole("searchbox", { name: /About/ })).not.toBeInTheDocument();
  await user.type(screen.getByRole("textbox", { name: "Title" }), "Someone saw Quill at the assay office");
  await user.type(screen.getByRole("textbox", { name: "Message" }), "Heard at the ferry.");
  await user.click(screen.getByRole("button", { name: "Post" }));
  expect(api.startThread).toHaveBeenCalledWith(
    CAMPAIGN,
    expect.objectContaining({ kind: "rumour", about: { kind: "quest", id: "q1" } }),
  );
});

it("posts a rumour about no quest yet (D196, W10)", async () => {
  const user = userEvent.setup();
  renderForm();
  await screen.findByRole("button", { name: /Who can see this/ });
  await user.click(screen.getByRole("radio", { name: "A rumor" }));
  await screen.findByRole("combobox", { name: "About which quest" });
  await user.type(screen.getByRole("textbox", { name: "Title" }), "Something in the harbour");
  await user.type(screen.getByRole("textbox", { name: "Message" }), "Heard at the ferry.");
  await user.click(screen.getByRole("button", { name: "Post" }));
  expect(api.startThread).toHaveBeenCalledWith(
    CAMPAIGN,
    expect.objectContaining({ kind: "rumour", about: null }),
  );
});

describe("a rumour, and the campaign's quests (#1751)", () => {
  const post = async (user) => {
    await user.type(screen.getByRole("textbox", { name: "Title" }), "Something in the harbour");
    await user.type(screen.getByRole("textbox", { name: "Message" }), "Heard at the ferry.");
    await user.click(screen.getByRole("button", { name: "Post" }));
    expect(api.startThread).toHaveBeenCalledWith(CAMPAIGN, expect.objectContaining({ kind: "rumour", about: null }));
  };

  it("posts when there are none", async () => {
    const user = userEvent.setup();
    api.fetchQuestPages.mockResolvedValue([]);
    renderForm();
    await screen.findByRole("button", { name: /Who can see this/ });
    await user.click(screen.getByRole("radio", { name: "A rumor" }));
    expect(await screen.findByText("There’s no quest yet. This one can start without one.")).toBeInTheDocument();
    await post(user);
  });

  it("posts when they would not load, and says that is what happened", async () => {
    const user = userEvent.setup();
    api.fetchQuestPages.mockRejectedValue(new Error("no"));
    renderForm();
    await screen.findByRole("button", { name: /Who can see this/ });
    await user.click(screen.getByRole("radio", { name: "A rumor" }));
    expect(await screen.findByText("Wayside Table couldn’t load the quests. This one can start without one.")).toBeInTheDocument();
    await post(user);
  });
});

it("is about the session a Talk tab started it from, and can be about nothing", async () => {
  const user = userEvent.setup();
  api.fetchSession.mockResolvedValue({ id: "s13", number: 13, title: "The Drowned Halls" });
  renderForm(`/campaigns/${CAMPAIGN}/discussions/new?session=s13`);
  expect(await screen.findByText("Session 13")).toBeInTheDocument();
  await user.type(screen.getByRole("textbox", { name: "The question" }), "Who kept the manifest?");
  await user.type(screen.getByRole("textbox", { name: "Message" }), "Anyone?");
  await user.click(screen.getByRole("button", { name: "Ask" }));
  expect(api.startThread).toHaveBeenCalledWith(
    CAMPAIGN,
    expect.objectContaining({ about: { kind: "session", id: "s13" } }),
  );
});

it("finds an article to be about", async () => {
  const user = userEvent.setup();
  api.searchCampaign.mockResolvedValue({
    items: [{ id: "l1", kind: "wiki", title: "The Tidewatch Ledger" }],
  });
  renderForm();
  await screen.findByRole("button", { name: /Who can see this/ });
  await user.type(screen.getByRole("searchbox", { name: /About/ }), "tide");
  await user.click(await screen.findByRole("button", { name: /The Tidewatch Ledger/ }));
  expect(screen.getByRole("button", { name: "Not about this" })).toBeInTheDocument();
  expect(api.searchCampaign).toHaveBeenCalledWith(CAMPAIGN, "tide", expect.objectContaining({ kinds: ["session", "wiki"] }));
});

it("says when the search for something to be about didn't answer, and asks again (#1753)", async () => {
  const user = userEvent.setup();
  api.searchCampaign.mockRejectedValueOnce(new Error("network down")).mockResolvedValue({
    items: [{ id: "l1", kind: "wiki", title: "The Tidewatch Ledger" }],
  });
  renderForm();
  await screen.findByRole("button", { name: /Who can see this/ });
  await user.type(screen.getByRole("searchbox", { name: /About/ }), "tide");
  expect(await screen.findByText("The search didn’t answer.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("button", { name: /The Tidewatch Ledger/ })).toBeInTheDocument();
  expect(screen.queryByText("The search didn’t answer.")).not.toBeInTheDocument();
});

it("still posts when the reader's role could not be read, starting at the narrowest (#1722)", async () => {
  api.fetchCampaigns.mockRejectedValue(new Error("down"));
  renderForm();
  expect(await screen.findByRole("button", { name: "Who can see this: Just you and the GM" })).toBeInTheDocument();
});
