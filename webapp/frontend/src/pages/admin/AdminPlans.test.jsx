/**
 * ADMIN-12 · Plans & entitlements (A7, D144) — hosted only. A self-hosted
 * server (every instance today) reads plainly that there is nothing to show;
 * a hosted one gets the four-price form `/api/me/plan` already reads.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminPlans from "./AdminPlans.jsx";

const planApi = vi.hoisted(() => ({ fetchMyPlan: vi.fn() }));
vi.mock("../../api/plan.js", () => planApi);

const adminApi = vi.hoisted(() => ({ fetchPlanPricing: vi.fn(), savePlanPricing: vi.fn() }));
vi.mock("../../api/admin.js", () => adminApi);

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const PRICING = { slot_price_monthly: 4, credit_block_price: 1, credit_block_size: 60, credits_per_hour: 60 };

function renderPage() {
  render(
    <MemoryRouter>
      <AdminPlans />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.clearAllMocks();
});

it("says plainly there is nothing to show on a self-hosted server", async () => {
  planApi.fetchMyPlan.mockResolvedValue({ hosted: false });
  adminApi.fetchPlanPricing.mockResolvedValue(PRICING);
  renderPage();

  expect(
    await screen.findByText("There is no Plans & entitlements section on a self-hosted server: nobody is billed."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
});

it("shows and saves the four prices on a hosted server", async () => {
  planApi.fetchMyPlan.mockResolvedValue({ hosted: true });
  adminApi.fetchPlanPricing.mockResolvedValue(PRICING);
  adminApi.savePlanPricing.mockResolvedValue({ ...PRICING, slot_price_monthly: 5 });
  const user = userEvent.setup();
  renderPage();

  const slot = await screen.findByLabelText("A campaign slot");
  expect(slot).toHaveValue(4);

  await user.clear(slot);
  await user.type(slot, "5");
  await user.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() =>
    expect(adminApi.savePlanPricing).toHaveBeenCalledWith(
      expect.objectContaining({ slot_price_monthly: 5, credit_block_size: 60, credit_block_price: 1, credits_per_hour: 60 }),
    ),
  );
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  await user.type(slot, "0");
  expect(screen.queryByText("Saved")).not.toBeInTheDocument();
});

// #1678: a cleared price was saved as free.
it.each([["A campaign slot"], ["AI credits: how many"], ["AI credits: for how much"], ["Credits an hour"]])(
  "refuses an empty box for “%s”, and saves nothing",
  async (label) => {
    planApi.fetchMyPlan.mockResolvedValue({ hosted: true });
    adminApi.fetchPlanPricing.mockResolvedValue(PRICING);
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText(label);
    await user.clear(box);
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText(/^Type a (whole )?number, 0 or more\.$/)).toBeVisible();
    expect(box).toBeInvalid();
    expect(adminApi.savePlanPricing).not.toHaveBeenCalled();
  },
);

// #1680: the page waited for ever on a plan that had failed.
it("says so when the page won’t load, and tries again", async () => {
  planApi.fetchMyPlan.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  planApi.fetchMyPlan.mockResolvedValue({ hosted: true });
  adminApi.fetchPlanPricing.mockResolvedValue(PRICING);
  const user = userEvent.setup();
  renderPage();

  expect(await screen.findByText("Wayside Table couldn’t load this page")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByLabelText("A campaign slot")).toBeInTheDocument();
});
