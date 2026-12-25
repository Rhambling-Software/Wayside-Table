/**
 * Settings → Invites & joining (CAMP-10), with the server stubbed.
 *
 * **Nothing here depends on the wall clock.** Every fixture is a distance from
 * "now" rather than a date — six days out, a month past — so a run that takes
 * a second longer than the last one cannot drift a live link into an expired
 * one halfway through (`Home.test.jsx` had exactly that bug; #755).
 *
 * The two tiers are the point (D12): revoking a link somebody may be holding
 * states the consequence and waits, removing a row that already does nothing
 * asks nothing and says what it did.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsInvites from "./CampaignSettingsInvites.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  listCampaignInvites: vi.fn(),
  createCampaignInvite: vi.fn(),
  revokeCampaignInvite: vi.fn(),
  setJoinApproval: vi.fn(),
  listJoinRequests: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../api/invites.js", async (importOriginal) => ({
  ...(await importOriginal()),
  listCampaignInvites: api.listCampaignInvites,
  createCampaignInvite: api.createCampaignInvite,
  revokeCampaignInvite: api.revokeCampaignInvite,
  setJoinApproval: api.setJoinApproval,
  listJoinRequests: api.listJoinRequests,
}));

const CAMPAIGN = "c1";
const DAY = 86_400_000;
const away = (ms) => new Date(Date.now() + ms).toISOString();
/* Half a day past the whole number it reads as, so the seconds a run takes
   cannot floor "expires in 6 days" down to five halfway through. */
const SIX_DAYS = 6.5 * DAY;

const campaign = (over = {}) => ({
  id: CAMPAIGN,
  name: "The Amberwake Accord",
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  is_owner: true,
  join_requires_approval: true,
  ...over,
});

const LIVE = {
  id: "i1",
  code: "7qK2vR",
  label: "Autumn table",
  expires_at: away(SIX_DAYS),
  max_uses: 10,
  use_count: 2,
  is_live: true,
};
const EXPIRED = {
  id: "i2",
  code: "aB8xQz",
  label: "Summer one-shot",
  expires_at: away(-30 * DAY),
  max_uses: 5,
  use_count: 3,
  is_live: false,
};
const USED_UP = {
  id: "i3",
  code: "Ht1nCe",
  label: "Posted in #lfg",
  expires_at: away(SIX_DAYS),
  max_uses: 5,
  use_count: 5,
  is_live: false,
};

const broke = () => Object.assign(new Error("Server error"), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/invites`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/invites" element={<CampaignSettingsInvites />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue(campaign());
  api.listCampaignInvites.mockResolvedValue([LIVE, EXPIRED, USED_UP]);
  api.listJoinRequests.mockResolvedValue([]);
  api.createCampaignInvite.mockImplementation(async (_id, body) => ({
    id: "i9",
    code: "newcode",
    label: body.label,
    expires_at: away(7.5 * DAY),
    max_uses: body.max_uses,
    use_count: 0,
    is_live: true,
  }));
  api.revokeCampaignInvite.mockResolvedValue(undefined);
  api.setJoinApproval.mockImplementation(async (_id, on) =>
    campaign({ join_requires_approval: on }),
  );
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Invites · the links (CA-219, CA-220, CA-221)", () => {
  it("says of each what is left of it, and prints the whole address", async () => {
    renderPage();

    const row = (await screen.findByText("Autumn table")).closest("li");
    expect(within(row).getByText("expires in 6 days")).toBeInTheDocument();
    expect(within(row).getByText("2 of 10 used")).toBeInTheDocument();
    expect(within(row).getByText(`${window.location.origin}/join/7qK2vR`)).toBeInTheDocument();
  });

  it("says when an invitation was for a GM, and says nothing for a player", async () => {
    api.listCampaignInvites.mockResolvedValue([
      { ...LIVE, invited_role: "gm" },
      { ...EXPIRED, invited_role: "player" },
    ]);
    renderPage();
    const row = (await screen.findByText("Autumn table")).closest("li");
    expect(within(row).getByText("Invited as GM")).toBeInTheDocument();
    expect(within(screen.getByText("Summer one-shot").closest("li")).queryByText("Invited as GM")).toBeNull();
  });

  it("keeps a dead link listed, dimmed, and says which way it died", async () => {
    renderPage();

    const expired = (await screen.findByText("Summer one-shot")).closest("li");
    expect(expired).toHaveClass("ilink--dead");
    // Never the dimming alone: the reason is a word in the row (IS-295).
    expect(within(expired).getByText("Expired")).toBeInTheDocument();
    expect(within(expired).getByText("3 of 5 used")).toBeInTheDocument();

    const used = screen.getByText("Posted in #lfg").closest("li");
    expect(within(used).getByText("Used up")).toBeInTheDocument();
  });

  it("offers Copy and Revoke on a live one, and only Remove on a dead one (CA-222)", async () => {
    renderPage();

    const live = (await screen.findByText("Autumn table")).closest("li");
    expect(within(live).getByRole("button", { name: "Copy link, Autumn table" })).toBeInTheDocument();
    expect(within(live).getByRole("button", { name: "Revoke link, Autumn table" })).toBeInTheDocument();

    const dead = screen.getByText("Summer one-shot").closest("li");
    expect(within(dead).getByRole("button", { name: "Remove Summer one-shot" })).toBeInTheDocument();
    expect(within(dead).queryByRole("button", { name: /Copy/ })).toBeNull();
  });

  it("copies it, and says Copied", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Copy link, Autumn table" }));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe(`${window.location.origin}/join/7qK2vR`);
  });

  it("says nothing at all when the clipboard refuses — the link is on screen anyway", async () => {
    const user = userEvent.setup();
    renderPage();

    const copy = await screen.findByRole("button", { name: "Copy link, Autumn table" });
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
    await user.click(copy);

    expect(screen.queryByText("Copied")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText(`${window.location.origin}/join/7qK2vR`)).toBeInTheDocument();
  });

  it("says a never-expiring link never expires (D92)", async () => {
    api.listCampaignInvites.mockResolvedValue([
      { ...LIVE, id: "i5", code: "nvR9zQ", label: "No end date", expires_at: null },
    ]);
    renderPage();

    const row = (await screen.findByText("No end date")).closest("li");
    expect(within(row).getByText("never expires")).toBeInTheDocument();
  });
});

describe("Invites · two tiers (D12)", () => {
  it("says what stopping a working link costs, and who it does not touch", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Revoke link, Autumn table" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Revoke “Autumn table”?");
    expect(dialog).toHaveTextContent(
      "including the 2 people it already let in, won’t be able to join with it. Those already in stay.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Revoke link" }));
    await waitFor(() => expect(api.revokeCampaignInvite).toHaveBeenCalledWith(CAMPAIGN, "i1"));
    await waitFor(() => expect(screen.queryByText("Autumn table")).toBeNull());
  });

  it("asks nothing before removing one that already does nothing, and says what it did", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove Summer one-shot" }));
    await waitFor(() => expect(api.revokeCampaignInvite).toHaveBeenCalledWith(CAMPAIGN, "i2"));
    expect(screen.queryByRole("dialog")).toBeNull();

    expect(await screen.findByText("You removed “Summer one-shot”")).toBeInTheDocument();
    expect(screen.getByText("It had expired and wasn’t letting anyone in.")).toBeInTheDocument();
    expect(screen.queryByText("Summer one-shot")).toBeNull();
  });

  it("says a link is still there when removing it did not work", async () => {
    const user = userEvent.setup();
    api.revokeCampaignInvite.mockRejectedValue(broke());
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove Summer one-shot" }));
    expect(
      await screen.findByText("Wayside Table couldn’t remove that link. It’s still listed."),
    ).toBeInTheDocument();
    expect(screen.getByText("Summer one-shot")).toBeInTheDocument();
  });
});

describe("Invites · nothing yet, loading, and would not load (CA-224, CA-226)", () => {
  it("says what a first link is for", async () => {
    api.listCampaignInvites.mockResolvedValue([]);
    renderPage();

    expect(
      await screen.findByText(
        /No invite links yet\. Make one and send it to whoever you want at the table\. They don’t need an account first\./,
      ),
    ).toBeInTheDocument();
  });

  it("says what it is waiting for", async () => {
    api.listCampaignInvites.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the links…")).toBeInTheDocument();
  });

  it("says what has not changed when they would not load", async () => {
    const user = userEvent.setup();
    api.listCampaignInvites.mockRejectedValueOnce(broke());
    renderPage();

    const banner = (await screen.findByText("Wayside Table couldn’t load the links")).closest(".banner");
    expect(banner).toHaveTextContent("Nothing has changed: the links that were working still work.");

    api.listCampaignInvites.mockResolvedValue([LIVE]);
    await user.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Autumn table")).toBeInTheDocument();
  });
});

describe("Invites · making one (CA-223)", () => {
  it("sends what was chosen, and says what it is doing while it does it", async () => {
    const user = userEvent.setup();
    let release;
    api.createCampaignInvite.mockReturnValue(
      new Promise((resolve) => {
        release = () =>
          resolve({ id: "i9", code: "newcode", label: "For Ade", expires_at: away(30.5 * DAY), max_uses: null, use_count: 0, is_live: true });
      }),
    );
    renderPage();

    await user.type(await screen.findByLabelText(/What it’s for/), "For Ade");
    await user.click(screen.getByRole("radio", { name: "30 days" }));
    await user.click(screen.getByRole("radio", { name: "Any number" }));
    await user.click(screen.getByRole("button", { name: "Make the link" }));

    await waitFor(() =>
      expect(api.createCampaignInvite).toHaveBeenCalledWith(CAMPAIGN, {
        label: "For Ade",
        expires_in_days: 30,
        max_uses: null,
      }),
    );
    expect(await screen.findByRole("button", { name: /Making the link…/ })).toBeInTheDocument();

    release();
    expect(await screen.findByText("For Ade")).toBeInTheDocument();
  });

  it("defaults to a week and five uses, and takes no label", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make the link" }));
    await waitFor(() =>
      expect(api.createCampaignInvite).toHaveBeenCalledWith(CAMPAIGN, {
        label: null,
        expires_in_days: 7,
        max_uses: 5,
      }),
    );
  });

  it("offers Never, and sends no expiry when it is chosen (D92)", async () => {
    const user = userEvent.setup();
    api.createCampaignInvite.mockResolvedValue({
      id: "i10",
      code: "nevercode",
      label: null,
      expires_at: null,
      max_uses: 5,
      use_count: 0,
      is_live: true,
    });
    renderPage();

    await user.click(await screen.findByRole("radio", { name: "Never" }));
    await user.click(screen.getByRole("button", { name: "Make the link" }));

    await waitFor(() =>
      expect(api.createCampaignInvite).toHaveBeenCalledWith(CAMPAIGN, {
        label: null,
        expires_in_days: null,
        max_uses: 5,
      }),
    );
  });

  it("says nothing has changed when the link was not made", async () => {
    const user = userEvent.setup();
    api.createCampaignInvite.mockRejectedValue(broke());
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make the link" }));
    expect(
      await screen.findByText("Wayside Table couldn’t make the link."),
    ).toBeInTheDocument();
  });
});

describe("Invites · who may join (CA-218, CA-032)", () => {
  it("is a switch that says what waiting means", async () => {
    renderPage();

    const toggle = await screen.findByRole("switch", { name: "New members need my approval" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(
      screen.getByText(
        "They wait in the member list, seeing nothing, until you approve them.",
      ),
    ).toBeInTheDocument();
  });

  it("turns it off, and puts it back when the server refuses", async () => {
    const user = userEvent.setup();
    api.setJoinApproval.mockRejectedValue(broke());
    renderPage();

    const toggle = await screen.findByRole("switch", { name: "New members need my approval" });
    await user.click(toggle);
    await waitFor(() => expect(api.setJoinApproval).toHaveBeenCalledWith(CAMPAIGN, false));
    expect(
      await screen.findByText("Wayside Table couldn’t save that. Joining works as before."),
    ).toBeInTheDocument();
    expect(toggle).toHaveAttribute("aria-checked", "true");
  });

  // The toggle is here and the queue it fills is on another page: turning it
  // on with people already waiting and saying nothing was the fault the
  // drawing caught.
  it("says how many are waiting now, and leads to them", async () => {
    api.listJoinRequests.mockResolvedValue([{ id: "r1" }, { id: "r2" }]);
    renderPage();

    const link = await screen.findByRole("link", { name: /2 people are waiting now/ });
    expect(link).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/members`);
  });

  it("says nothing about a queue nobody is in", async () => {
    renderPage();
    await screen.findByRole("switch", { name: "New members need my approval" });
    expect(screen.queryByText(/waiting now/)).toBeNull();
  });
});
