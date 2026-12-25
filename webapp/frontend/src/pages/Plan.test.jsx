/**
 * Plan & billing (HOME-7, D49, D71, #642 phase 1).
 *
 * No real instance is hosted, so this file is the only place the hosted page
 * is ever drawn — which makes it the page's whole verification and the reason
 * the states are gone through one by one here rather than looked at.
 *
 * Two things it is really checking:
 *
 * - **Nothing costs money without leaving.** Every paying action ends in a
 *   navigation to the provider's own page, never in a charge made from here.
 * - **No price is typed.** Every figure on the screen comes out of the
 *   response, so an operator who changes a price in Admin changes the page
 *   (D71). The fixtures deliberately use figures that are *not* D49's
 *   defaults, so a hardcoded "$4" would fail.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import { routes } from "../App.jsx";
// Side effect only — see Profile.test.jsx: the route-split page's own module
// graph is transformed with this file rather than inside the first test.
import "./Plan.jsx";

const api = vi.hoisted(() => ({
  fetchMyPlan: vi.fn(),
  addSlot: vi.fn(),
  removeSlot: vi.fn(),
  buyCredits: vi.fn(),
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: { id: "u1", display_name: "Dana" }, loading: false, refreshUser: vi.fn() }),
}));
vi.mock("../hooks/useTheme.jsx", () => ({ ThemeProvider: ({ children }) => children }));
vi.mock("../components/AuthGuard.jsx", () => ({ default: ({ children }) => children }));
vi.mock("../shell/AppFrame.jsx", () => ({ default: () => <Outlet /> }));
vi.mock("../api/plan.js", () => ({
  fetchMyPlan: api.fetchMyPlan,
  addSlot: api.addSlot,
  removeSlot: api.removeSlot,
  buyCredits: api.buyCredits,
}));

const AMBERWAKE = { campaign_id: "c1", name: "The Amberwake Accord", role_line: "You own it and run it" };
const TIDEWATER = { campaign_id: "c2", name: "Tidewater Nights", role_line: "You own it and run it" };

/** Prices that are deliberately not D49's defaults (D71: nothing is typed). */
function hosted({ slots, credits, payment = null, returnState = null } = {}) {
  return {
    hosted: true,
    provider: { name: "Stripe", portal_url: "https://billing.example/portal" },
    slots: {
      count: 2,
      price_monthly: 5,
      monthly_total: 10,
      next_payment_at: "2026-10-01T00:00:00Z",
      in_use: [AMBERWAKE],
      free: 1,
      ...slots,
    },
    credits: {
      balance: 212,
      price_per_block: 2,
      block_size: 50,
      per_hour: 60,
      used_this_month: [
        { campaign_id: "c1", name: "The Amberwake Accord", line: "Session 13 recorded", credits: 194 },
      ],
      costs: [{ label: "An hour of recording, transcribed and summarised", credits: 60 }],
      ...credits,
    },
    payment,
    ...(returnState ? { return: returnState } : {}),
  };
}

async function open(path = "/profile/plan") {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  await act(async () => {
    render(<RouterProvider router={router} />);
  });
  await waitFor(() => expect(document.querySelector(".doc")).not.toBeNull(), { timeout: 5000 });
  return router;
}

let assign;

beforeEach(() => {
  api.fetchMyPlan.mockResolvedValue(hosted());
  assign = vi.fn();
  // The paying actions are real navigations, off this origin; jsdom refuses to
  // navigate, so the call itself is what is asserted.
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { ...window.location, assign, href: "http://localhost/profile/plan" },
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The answer every instance gives today ────────────────────────────────── */

describe("a self-hosted instance", () => {
  it("says there is nothing to pay, rather than drawing an empty plan", async () => {
    api.fetchMyPlan.mockResolvedValue({ hosted: false });
    await open();

    expect(await screen.findByText("Nothing to pay here")).toBeInTheDocument();
    expect(screen.getByText(/everything is unlimited/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Campaign slots" })).toBeNull();
    expect(screen.getByRole("link", { name: "Back to Profile" })).toHaveAttribute(
      "href",
      "/profile",
    );
  });
});

/* ── The hosted page ──────────────────────────────────────────────────────── */

describe("Plan & billing, hosted", () => {
  it("reads every price from the response and types none of them", async () => {
    // D71. These figures are not D49's defaults on purpose.
    await open();

    expect(await screen.findByText("2 slots")).toBeInTheDocument();
    expect(screen.getByText(/\$10 a month/)).toBeInTheDocument();
    expect(screen.getByText("$5 a month each")).toBeInTheDocument();
    expect(screen.getByText("$2 for 50")).toBeInTheDocument();
    expect(screen.getByText("212 credits")).toBeInTheDocument();
    expect(screen.getByText(/about 3.5 hours of recording/)).toBeInTheDocument();
  });

  it("lists the slots in use and the free ones (IS-191)", async () => {
    await open();
    await screen.findByText("2 slots");

    // Scoped: the campaign is named again under "Used this month".
    const slots = document.getElementById("plan-slots");
    expect(within(slots).getByText("The Amberwake Accord")).toBeInTheDocument();
    expect(within(slots).getByText("You own it and run it")).toBeInTheDocument();
    expect(within(slots).getByText("A free slot")).toBeInTheDocument();
    expect(within(slots).getByText("Ready for a new campaign")).toBeInTheDocument();
  });

  it("says nothing is owed when there are no slots yet (IS-362)", async () => {
    api.fetchMyPlan.mockResolvedValue(
      hosted({ slots: { count: 0, monthly_total: 0, in_use: [], free: 0, next_payment_at: null } }),
    );
    await open();

    expect(await screen.findByText("No slots yet")).toBeInTheDocument();
    expect(screen.getByText("· nothing to pay")).toBeInTheDocument();
    expect(screen.getByText(/A campaign needs a slot/)).toBeInTheDocument();
  });

  it("sends a first slot out to the provider to be paid for (IS-376)", async () => {
    api.fetchMyPlan.mockResolvedValue(
      hosted({ slots: { count: 0, monthly_total: 0, in_use: [], free: 0 } }),
    );
    api.addSlot.mockResolvedValue({ ok: false, checkout_url: "https://checkout.example/slot" });
    const user = userEvent.setup();
    await open();

    await user.click(await screen.findByRole("button", { name: "Add a slot" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Add your first slot" })).toBeInTheDocument();
    expect(within(dialog).getByText(/Wayside Table never sees or keeps your card/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Continue to payment ↗" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://checkout.example/slot"));
  });

  it("only asks before a later slot, and says the new total", async () => {
    api.addSlot.mockResolvedValue({ ok: true, monthly_total: 15 });
    const user = userEvent.setup();
    await open();

    await user.click(await screen.findByRole("button", { name: "Add a slot" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Add a slot?" })).toBeInTheDocument();
    expect(within(dialog).getByText(/\$15 a month in all/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Add the slot" }));
    await waitFor(() => expect(api.addSlot).toHaveBeenCalledOnce());
    expect(assign).not.toHaveBeenCalled();
  });

  it("asks which campaign stays active when every slot is in use (IS-194)", async () => {
    api.fetchMyPlan.mockResolvedValue(
      hosted({ slots: { in_use: [AMBERWAKE, TIDEWATER], free: 0 } }),
    );
    api.removeSlot.mockResolvedValue({ ok: true, monthly_total: 5 });
    const user = userEvent.setup();
    await open();

    await user.click(await screen.findByRole("button", { name: "Remove a slot" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/It becomes read-only: nothing is deleted/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: /Tidewater Nights/ }));
    await user.click(within(dialog).getByRole("button", { name: "Remove the slot" }));

    await waitFor(() => expect(api.removeSlot).toHaveBeenCalledWith(["c2"]));
  });

  it("asks nothing of the sort when a slot is already free", async () => {
    api.removeSlot.mockResolvedValue({ ok: true, monthly_total: 5 });
    const user = userEvent.setup();
    await open();

    await user.click(await screen.findByRole("button", { name: "Remove a slot" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByRole("radio")).toBeNull();
    expect(within(dialog).getByText(/no campaign is affected/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Remove the slot" }));
    await waitFor(() => expect(api.removeSlot).toHaveBeenCalledWith(["c1"]));
  });

  it("buys credits in the blocks the server's block size makes (IS-364)", async () => {
    api.buyCredits.mockResolvedValue({ checkout_url: "https://checkout.example/credits" });
    const user = userEvent.setup();
    await open();

    await user.click(await screen.findByRole("button", { name: "Buy credits" }));
    const dialog = await screen.findByRole("dialog");
    // 50-credit blocks, at $2 each: 250, 500 and 1,000 — not D49's 300/600/1,200.
    expect(within(dialog).getByRole("radio", { name: /250 credits/ })).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /1,000 credits/ })).toBeInTheDocument();
    expect(within(dialog).getByText(/Wayside Table never sees your card/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("radio", { name: /1,000 credits/ }));
    await user.click(within(dialog).getByRole("button", { name: "Continue to payment ↗" }));

    await waitFor(() => expect(api.buyCredits).toHaveBeenCalledWith(1000));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://checkout.example/credits"));
  });

  it("links out for payment details and invoices (IS-374)", async () => {
    const user = userEvent.setup();
    await open();

    await user.click(
      await screen.findByRole("button", { name: "Payment details and invoices ↗" }),
    );
    expect(assign).toHaveBeenCalledWith("https://billing.example/portal");
  });
});

/* ── Coming back, and when something needs doing ──────────────────────────── */

describe("the states the page has to say something about", () => {
  it("waits for the provider rather than claiming a payment landed (IS-373)", async () => {
    api.fetchMyPlan.mockResolvedValue(hosted({ returnState: "confirming" }));
    await open("/profile/plan?return=confirming");

    expect(await screen.findByText(/Confirming your payment with Stripe/)).toBeInTheDocument();
  });

  it("says the credits landed, with the balance and where the receipt is", async () => {
    api.fetchMyPlan.mockResolvedValue(
      hosted({ credits: { balance: 812 }, returnState: "added" }),
    );
    await open("/profile/plan?return=added&credits=600");

    expect(await screen.findByText("600 credits added")).toBeInTheDocument();
    expect(screen.getByText(/You have 812 now/)).toBeInTheDocument();
  });

  it("says nothing has changed when somebody came back without paying", async () => {
    api.fetchMyPlan.mockResolvedValue(hosted({ returnState: "left" }));
    await open("/profile/plan?return=left");

    expect(await screen.findByText("No payment was made")).toBeInTheDocument();
    expect(screen.getByText(/Nothing has changed/)).toBeInTheDocument();
  });

  it("believes the server over the redirect", async () => {
    // "You are back" is not "you have paid" (IS-373): the address says added,
    // the server says it is still confirming, and the server wins.
    api.fetchMyPlan.mockResolvedValue(hosted({ returnState: "confirming" }));
    await open("/profile/plan?return=added");

    expect(await screen.findByText(/Confirming your payment/)).toBeInTheDocument();
    expect(screen.queryByText(/credits added/)).toBeNull();
  });

  it("says a payment failed, when the grace period ends, and where it is fixed (IS-375)", async () => {
    api.fetchMyPlan.mockResolvedValue(
      hosted({
        payment: { failed_at: "2026-09-18T00:00:00Z", grace_until: "2026-10-02T00:00:00Z" },
      }),
    );
    await open();

    expect(await screen.findByText("Your last payment did not go through")).toBeInTheDocument();
    expect(screen.getByText(/after that they become read-only/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Update your payment on Stripe ↗" }),
    ).toBeInTheDocument();
    // …and the slots line says which payment it was, rather than a date the
    // money will next be taken on.
    expect(
      within(document.getElementById("plan-slots")).getByText(
        /the payment due .* did not go through/,
      ),
    ).toBeInTheDocument();
  });

  it("says recording is paused when the credits have run out (IS-365)", async () => {
    api.fetchMyPlan.mockResolvedValue(hosted({ credits: { balance: 0 } }));
    await open();

    expect(await screen.findByText("Out of AI credits")).toBeInTheDocument();
    expect(
      screen.getByText(/Recording and summaries are paused in The Amberwake Accord/),
    ).toBeInTheDocument();
  });

  it("warns before they run out", async () => {
    api.fetchMyPlan.mockResolvedValue(hosted({ credits: { balance: 38 } }));
    await open();

    expect(await screen.findByText("Under an hour of recording left")).toBeInTheDocument();
    expect(screen.getByText("38 credits.")).toBeInTheDocument();
  });

  it("says the plan could not be loaded, with a way to try again", async () => {
    api.fetchMyPlan.mockRejectedValue(new Error("nope"));
    await open();

    expect(await screen.findByText("Your plan could not be loaded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
