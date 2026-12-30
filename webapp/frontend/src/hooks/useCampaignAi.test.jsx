/** Whether a campaign's AI features are there, and can be used (#1857). */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { clearApiCache } from "../api/client.js";
import AiNeeds from "../components/AiNeeds.jsx";
import { AddonNoticesContext } from "./useAddonNotices.js";
import { useCampaignAi } from "./useCampaignAi.js";

vi.unmock("./useCampaignAi.js");

const REASON = {
  kind: "warn",
  title: "AI features aren’t ready",
  text: "Try tomorrow",
  action: { label: "See why", href: "/addon/why" },
  blocks: true,
};
let answers;
let asked;
beforeEach(() => {
  clearApiCache();
  asked = [];
  answers = { "/api/campaigns": [{ id: "on", ai_enabled: true }, { id: "off", ai_enabled: false }] };
  vi.stubGlobal("fetch", async (url) => {
    asked.push(url);
    const said = answers[url];
    return new Response(JSON.stringify(said ?? { detail: "no" }), { status: said ? 200 : 503 });
  });
});
afterEach(() => vi.unstubAllGlobals());

function Page({ id }) {
  const ai = useCampaignAi(id);
  return (
    <>
      <p>
        {ai.known ? "known" : "asking"} {ai.on ? "on" : "off"}
      </p>
      <AiNeeds reason={ai.writing} />
    </>
  );
}
const page = (id, addon = false) =>
  render(
    <MemoryRouter>
      <AddonNoticesContext value={addon}>
        <Page id={id} />
      </AddonNoticesContext>
    </MemoryRouter>,
  );

it("draws nothing that needs AI until it knows, then goes by the switch", async () => {
  page("on");
  expect(screen.getByText("asking off")).toBeInTheDocument();
  expect(await screen.findByText("known on")).toBeInTheDocument();
  expect(asked).toEqual(["/api/campaigns"]);
});

it("is off when the campaign's switch is, and asks no add-on why", async () => {
  page("off", true);
  expect(await screen.findByText("known off")).toBeInTheDocument();
  expect(asked).toEqual(["/api/campaigns"]);
});

it("counts as on when the list can't be read: the server still refuses", async () => {
  answers = {};
  page("unread");
  expect(await screen.findByText("known on")).toBeInTheDocument();
});

it("says the add-on's reason, as sentences and with its link", async () => {
  answers["/api/addon/notices/campaign-ai/on"] = { writing: REASON, recording: null };
  page("on", true);
  const said = await screen.findByText(/AI features aren’t ready\. Try tomorrow\./);
  expect(said).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "See why" })).toHaveAttribute("href", "/addon/why");
});

it("goes on without a reason when the add-on can't be asked", async () => {
  page("on", true);
  await waitFor(() => expect(asked).toContain("/api/addon/notices/campaign-ai/on"));
  expect(screen.getByText("known on")).toBeInTheDocument();
  expect(screen.queryByRole("link")).toBeNull();
});
