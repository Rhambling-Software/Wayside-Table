/**
 * Trusted Foundry hosts (#1428): the field, its hint, and saving one host per
 * line.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import FoundryHosts, { FOUNDRY_HOSTS_HINT, FOUNDRY_HOSTS_LABEL } from "./FoundryHosts.jsx";

const api = vi.hoisted(() => ({ fetchFoundryHosts: vi.fn(), saveFoundryHosts: vi.fn() }));
vi.mock("../../api/admin.js", () => api);

beforeEach(() => vi.clearAllMocks());

it("shows the stored hosts one per line, with its label and hint", async () => {
  api.fetchFoundryHosts.mockResolvedValue({ hosts: ["a.lan", "b.lan:30000"] });
  render(<FoundryHosts />);
  const box = await screen.findByRole("textbox", { name: FOUNDRY_HOSTS_LABEL });
  expect(box).toHaveValue("a.lan\nb.lan:30000");
  expect(box).toHaveAccessibleDescription(FOUNDRY_HOSTS_HINT);
  expect(FOUNDRY_HOSTS_LABEL).toBe("Trusted Foundry hosts");
});

it("saves the lines as a list and shows what the server stored", async () => {
  api.fetchFoundryHosts.mockResolvedValue({ hosts: [] });
  api.saveFoundryHosts.mockResolvedValue({ hosts: ["foundry.lan"] });
  render(<FoundryHosts />);
  const box = await screen.findByRole("textbox", { name: FOUNDRY_HOSTS_LABEL });
  await userEvent.type(box, "Foundry.LAN{Enter}{Enter}");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(api.saveFoundryHosts).toHaveBeenCalledWith(["Foundry.LAN"]));
  expect(await screen.findByText("Saved")).toBeInTheDocument();
  expect(box).toHaveValue("foundry.lan");
});

it("says why when the server refuses the list", async () => {
  api.fetchFoundryHosts.mockResolvedValue({ hosts: [] });
  api.saveFoundryHosts.mockRejectedValue(new Error("Each host is a name like foundry.lan"));
  render(<FoundryHosts />);
  await userEvent.type(await screen.findByRole("textbox", { name: FOUNDRY_HOSTS_LABEL }), "https://x");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText(/Each host is a name/)).toBeInTheDocument();
});
