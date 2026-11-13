/**
 * Send to Foundry on a rules-library creature (#9, D343, D344): the campaign's
 * Rules page, one entry opened. A GM sees it on a creature of a paired world
 * and nowhere else.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Rules from "./Rules.jsx";

const api = vi.hoisted(() => ({ fetchCampaigns: vi.fn(), fetchCampaign: vi.fn() }));
const packsApi = vi.hoisted(() => ({
  listPacks: vi.fn(),
  fetchReferenceEntry: vi.fn(),
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
}));
const rulesApi = vi.hoisted(() => ({ searchRules: vi.fn(), makeRuleOurs: vi.fn() }));
const sheetsApi = vi.hoisted(() => ({ fetchEditableSheets: vi.fn(), addSheetEntry: vi.fn() }));
const foundryApi = vi.hoisted(() => ({ fetchFoundry: vi.fn(), fetchPushStatus: vi.fn(), pushToFoundry: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/handouts.js", async (importOriginal) => ({ ...(await importOriginal()), ...rulesApi }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheetsApi }));
vi.mock("../../api/foundry.js", () => foundryApi);
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c1" }) };
});

const PAIRED = { world: { world_title: "W", system_id: "pf2e" }, world_system_mismatch: null, can_send: true };
const row = (id, name, kind = "creature") => ({
  id,
  kind,
  name,
  level: 2,
  traits: [],
  summary: "",
  visibility: "public",
  source: { pack_name: "Pathfinder 2e core" },
});

function setup({ role = "gm", kind = "creature", foundry = PAIRED } = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: role }]);
  foundryApi.fetchFoundry.mockResolvedValue(foundry);
  packsApi.fetchReferenceEntry.mockResolvedValue({ ...row("c-broom", "Animated broom", kind), body_md: "Its text." });
  render(
    <MemoryRouter initialEntries={["/?kind=creature&open=c-broom"]}>
      <Rules />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: { key: "pf2e" } });
  packsApi.listPacks.mockResolvedValue([]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([]);
  foundryApi.fetchPushStatus.mockResolvedValue({ linked: false, last_pushed_at: null, command: null });
  rulesApi.searchRules.mockResolvedValue([row("c-broom", "Animated broom")]);
  packsApi.fetchRuleKinds.mockResolvedValue({
    kinds: [{ kind: "creature", label: "Creatures", count: 1, gm_only: 0 }],
    packs: [{ id: "p1", name: "Pathfinder 2e core", scope: "instance" }],
    gm_only_total: 0,
  });
  packsApi.fetchRulesPage.mockResolvedValue({
    total: 1,
    page: 1,
    per_page: 50,
    capped: false,
    level_range: { min: 1, max: 3 },
    items: [row("c-broom", "Animated broom")],
  });
});

describe("Rules \u00b7 Send to Foundry", () => {
  it("is on an opened creature for a GM of a paired world, and sends the reference entry", async () => {
    setup();
    const button = await screen.findByRole("button", { name: "Send to Foundry: Animated broom" });
    foundryApi.pushToFoundry.mockResolvedValue({
      command: { id: "k", kind: "create_actor", status: "queued" },
      delivery: "waiting",
      warning: "Sent without its attacks, actions and spells: this world\u2019s compendium doesn\u2019t have it.",
    });
    await userEvent.click(button);
    expect(foundryApi.pushToFoundry).toHaveBeenCalledWith("c1", {
      source_type: "reference_entry",
      source_id: "c-broom",
      source_index: 0,
    });
    expect(await screen.findByText(/Sent without its attacks, actions and spells/)).toBeInTheDocument();
  });

  it("is absent on an entry that is not a creature", async () => {
    setup({ kind: "spell" });
    await screen.findByText("Its text.");
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
  });

  it("is absent for a player", async () => {
    setup({ role: "player" });
    await screen.findByText("Its text.");
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
    expect(foundryApi.fetchFoundry).not.toHaveBeenCalled();
  });

  it("is absent with no paired world", async () => {
    setup({ foundry: { world: null, world_system_mismatch: null, can_send: false } });
    await screen.findByText("Its text.");
    await waitFor(() => expect(foundryApi.fetchFoundry).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
  });

  it("is absent on a mismatch", async () => {
    setup({ foundry: { ...PAIRED, world_system_mismatch: { campaign: "pf2e", world: "dnd5e" }, can_send: false } });
    await screen.findByText("Its text.");
    await waitFor(() => expect(foundryApi.fetchFoundry).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
  });
});
