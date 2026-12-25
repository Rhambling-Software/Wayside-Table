/**
 * Settings → Ownership (CAMP-11), with the server stubbed.
 *
 * The rules worth a test each: owning and running are different things and the
 * page says both; a campaign with no GM is a legitimate state and nothing here
 * guards against it (#644); the step-down pointer is there only while there is
 * somewhere to point (D57, `IS-383`); and the slot sentence is a hosted
 * server's alone (`IS-195`).
 *
 * Nothing here reads the wall clock: the offer's expiry is a fixture, and the
 * date it prints is asserted through the page's own formatter so the machine's
 * locale cannot decide whether the test passes.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsOwnership, { offerExpiry } from "./CampaignSettingsOwnership.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  fetchOwnershipOffer: vi.fn(),
  offerOwnership: vi.fn(),
  cancelOwnershipOffer: vi.fn(),
  fetchMyPlan: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../api/plan.js", () => ({ fetchMyPlan: api.fetchMyPlan }));

const CAMPAIGN = "c1";
const DANA = { user_id: "u-dana", display_name: "Dana Whitlock", role: "gm" };
const PRIYA = { user_id: "u-priya", display_name: "Priya Raghunathan", role: "player" };
const MARCUS = { user_id: "u-marcus", display_name: "Marcus", role: "player" };

const campaign = (over = {}) => ({
  id: CAMPAIGN,
  name: "The Amberwake Accord",
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  is_owner: true,
  has_gm: true,
  ...over,
});

const OFFER_EXPIRES = "2026-09-30T12:00:00Z";
const OFFER = {
  from_user: { id: "u-dana", display_name: "Dana Whitlock" },
  to_user: { id: "u-priya", display_name: "Priya Raghunathan" },
  expires_at: OFFER_EXPIRES,
};

const broke = () => Object.assign(new Error("Server error"), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/ownership`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/ownership" element={<CampaignSettingsOwnership />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue(campaign());
  api.fetchMembers.mockResolvedValue([DANA, PRIYA, MARCUS]);
  api.fetchOwnershipOffer.mockResolvedValue(null);
  api.offerOwnership.mockResolvedValue(OFFER);
  api.cancelOwnershipOffer.mockResolvedValue(undefined);
  // What every instance answers today (#642, D49).
  api.fetchMyPlan.mockResolvedValue({ hosted: false });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Ownership · as it stands (CA-040)", () => {
  it("says who owns it, who runs it and how many are at the table", async () => {
    renderPage();

    const owned = (await screen.findByText("Owned by")).nextSibling;
    expect(owned).toHaveTextContent("Dana Whitlock (you)");
    await waitFor(() =>
      expect(screen.getByText("Run by").nextSibling).toHaveTextContent("Dana Whitlock (you)"),
    );
    expect(screen.getByText("Members").nextSibling).toHaveTextContent("3");
  });

  it("says where a person's role is changed, rather than changing it here (D26)", async () => {
    renderPage();
    const link = await screen.findByRole("link", { name: "Members & characters" });
    expect(link).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/members`);
    // In a sentence, so underlined rather than set apart by colour alone (#367).
    expect(link).toHaveClass("textlink");
    expect(
      screen.getByText(/You set who runs the table beside each person on/),
    ).toBeInTheDocument();
  });

  it("lets a campaign have nobody running it, and simply says so (#644)", async () => {
    api.fetchMembers.mockResolvedValue([
      { ...DANA, role: "player" },
      PRIYA,
    ]);
    renderPage();

    await waitFor(() => expect(screen.getByText("Run by").nextSibling).toHaveTextContent("Nobody yet"));
    // No banner, no warning, no guard: it is a state, not a fault.
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("Ownership · when the offer won’t load (#1680)", () => {
  it("says so rather than loading for ever, and tries again", async () => {
    api.fetchOwnershipOffer.mockRejectedValueOnce(broke());
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText("Wayside Table couldn’t load the ownership offer")).toBeInTheDocument();
    expect(screen.queryByText("Loading…")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() =>
      expect(screen.queryByText("Wayside Table couldn’t load the ownership offer")).toBeNull(),
    );
    expect(api.fetchOwnershipOffer).toHaveBeenCalledTimes(2);
  });
});

describe("Ownership · stepping down (D57, IS-383)", () => {
  it("says where the owner steps down, while somebody else is GM too", async () => {
    api.fetchMembers.mockResolvedValue([DANA, { ...MARCUS, role: "gm" }, PRIYA]);
    renderPage();

    expect(
      await screen.findByText(
        /While Marcus is GM too, you can step down there, beside your own name, and still own the campaign\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Run by").nextSibling).toHaveTextContent(
      "Dana Whitlock (you) and Marcus",
    );
  });

  it("says nothing about stepping down when there is nowhere to step down to", async () => {
    renderPage();
    await screen.findByText("Owned by");
    expect(screen.queryByText(/you can step down there/)).toBeNull();
  });
});

describe("Ownership · handing it on (CA-030, CA-029)", () => {
  it("says what the person who takes it gets, and what they do not", async () => {
    renderPage();

    expect(
      await screen.findByText(/has 7 days to accept\. Nothing changes until they do\./),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Then they can archive it, delete it and offer ownership to someone else, and you can’t/),
    ).toBeInTheDocument();
  });

  it("offers it to everybody but the owner, and makes the offer", async () => {
    const user = userEvent.setup();
    renderPage();

    const select = await screen.findByLabelText("Offer it to");
    expect(within(select).queryByRole("option", { name: "Dana Whitlock" })).toBeNull();
    await user.selectOptions(select, "u-priya");
    await user.click(screen.getByRole("button", { name: "Offer ownership" }));

    await waitFor(() => expect(api.offerOwnership).toHaveBeenCalledWith(CAMPAIGN, "u-priya"));
    expect(await screen.findByText("You have offered the campaign to Priya Raghunathan")).toBeInTheDocument();
  });

  it("says why it cannot be offered in a campaign of one, rather than sitting there greyed", async () => {
    api.fetchMembers.mockResolvedValue([DANA]);
    renderPage();

    expect(await screen.findByText("Nobody else is in this campaign yet")).toBeInTheDocument();
    expect(
      screen.getByText("There’s nobody to offer it to. Add someone to the campaign first."),
    ).toBeInTheDocument();
    const offer = screen.getByRole("button", { name: "Offer ownership" });
    expect(offer).toHaveAttribute("aria-disabled", "true");
    expect(
      screen.getByText("There’s nobody else in this campaign to offer it to."),
    ).toBeInTheDocument();
  });

  it("says nothing was handed on when the offer did not go", async () => {
    const user = userEvent.setup();
    api.offerOwnership.mockRejectedValue(broke());
    renderPage();

    await user.selectOptions(await screen.findByLabelText("Offer it to"), "u-priya");
    await user.click(screen.getByRole("button", { name: "Offer ownership" }));

    expect(
      await screen.findByText("Wayside Table couldn’t make the offer. You still own the campaign."),
    ).toBeInTheDocument();
  });
});

describe("Ownership · an offer already out (CA-007)", () => {
  beforeEach(() => {
    api.fetchOwnershipOffer.mockResolvedValue(OFFER);
  });

  it("replaces the form, because there is nothing useful to do until it is answered", async () => {
    renderPage();

    expect(
      await screen.findByText("You have offered the campaign to Priya Raghunathan"),
    ).toBeInTheDocument();
    expect(screen.getByText(`Nothing changes until they accept. The offer expires on ${offerExpiry(OFFER_EXPIRES)}.`)).toBeInTheDocument();
    expect(screen.queryByLabelText("Offer it to")).toBeNull();
  });

  it("cancels it, and puts the form back", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Cancel the offer" }));
    await waitFor(() => expect(api.cancelOwnershipOffer).toHaveBeenCalledWith(CAMPAIGN));
    expect(await screen.findByLabelText("Offer it to")).toBeInTheDocument();
  });

  it("says the offer is still out when cancelling it did not work", async () => {
    const user = userEvent.setup();
    api.cancelOwnershipOffer.mockRejectedValue(broke());
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Cancel the offer" }));
    expect(
      await screen.findByText("Wayside Table couldn’t cancel the offer. It’s still open."),
    ).toBeInTheDocument();
  });
});

describe("Ownership · a slot, on a hosted server (IS-195)", () => {
  it("says a slot may be needed, where slots exist", async () => {
    api.fetchMyPlan.mockResolvedValue({ hosted: true, slots: { total: 2, used: 2 } });
    renderPage();

    expect(
      await screen.findByText(/On this server a campaign takes 1 of its owner’s campaign slots/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Wayside Table may ask whoever you choose to add one before they can accept/),
    ).toBeInTheDocument();
  });

  it("says nothing about slots on a server that bills nobody", async () => {
    renderPage();
    await screen.findByLabelText("Offer it to");
    expect(screen.queryByText(/campaign slots/)).toBeNull();
  });
});

describe("Ownership · who may open it", () => {
  it("is absent for a GM who does not own the campaign", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false }));
    renderPage();

    expect(await screen.findByText("This one is the owner’s to decide.")).toBeInTheDocument();
    expect(screen.queryByText("Owned by")).toBeNull();
  });
});

it("says the members didn't load, not that there are none (#1687)", async () => {
  api.fetchMembers.mockRejectedValueOnce(broke());
  renderPage();
  expect(await screen.findByText("The members didn’t load")).toBeInTheDocument();
  expect(screen.queryByText("Nobody else is in this campaign yet")).toBeNull();
  expect(screen.queryByText(/There’s nobody to offer it to/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("option", { name: "Priya Raghunathan" })).toBeInTheDocument();
});
