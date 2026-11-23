/**
 * Foundry worlds on your network (#1428): each paired world, and a button to
 * trust or stop trusting it.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import FoundryWorlds, { FOUNDRY_WORLDS_HINT, FOUNDRY_WORLDS_TITLE } from "./FoundryWorlds.jsx";

const api = vi.hoisted(() => ({ fetchFoundryWorlds: vi.fn(), setFoundryWorldTrust: vi.fn() }));
vi.mock("../../api/admin.js", () => api);

beforeEach(() => vi.clearAllMocks());

const world = (over = {}) => ({
  id: "w1",
  world_title: "The Amberwake Accord",
  campaign_name: "Amberwake",
  origin: "https://foundry.lan:30000",
  host: "foundry.lan:30000",
  trusted: false,
  ...over,
});

it("lists each world with its campaign and host, and the hint", async () => {
  api.fetchFoundryWorlds.mockResolvedValue({ worlds: [world()] });
  render(<FoundryWorlds />);
  expect(await screen.findByText(/The Amberwake Accord · Amberwake · foundry.lan:30000/)).toBeInTheDocument();
  expect(screen.getByText(FOUNDRY_WORLDS_HINT)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: FOUNDRY_WORLDS_TITLE })).toBeInTheDocument();
  expect(FOUNDRY_WORLDS_TITLE).toBe("Foundry worlds on your network");
});

it("trusts a world, then stops trusting it", async () => {
  api.fetchFoundryWorlds.mockResolvedValue({ worlds: [world()] });
  api.setFoundryWorldTrust.mockResolvedValueOnce(world({ trusted: true }));
  api.setFoundryWorldTrust.mockResolvedValueOnce(world({ trusted: false }));
  render(<FoundryWorlds />);
  await userEvent.click(await screen.findByRole("button", { name: "Trust" }));
  await waitFor(() => expect(api.setFoundryWorldTrust).toHaveBeenCalledWith("w1", true, "https://foundry.lan:30000"));
  await userEvent.click(await screen.findByRole("button", { name: "Stop trusting" }));
  await waitFor(() => expect(api.setFoundryWorldTrust).toHaveBeenLastCalledWith("w1", false, "https://foundry.lan:30000"));
  expect(await screen.findByRole("button", { name: "Trust" })).toBeInTheDocument();
});

it("reloads the list and says so when the world was paired again", async () => {
  const { ApiError } = await import("../../api/client.js");
  api.fetchFoundryWorlds.mockResolvedValueOnce({ worlds: [world()] });
  api.fetchFoundryWorlds.mockResolvedValueOnce({ worlds: [world({ origin: "https://new.lan", host: "new.lan" })] });
  api.setFoundryWorldTrust.mockRejectedValue(new ApiError("That world was paired again.", 409, {}));
  render(<FoundryWorlds />);
  await userEvent.click(await screen.findByRole("button", { name: "Trust" }));
  expect(await screen.findByText("That world was paired again.")).toBeInTheDocument();
  expect(await screen.findByText(/new\.lan/)).toBeInTheDocument();
  expect(api.fetchFoundryWorlds).toHaveBeenCalledTimes(2);
});

it("says when no world is paired", async () => {
  api.fetchFoundryWorlds.mockResolvedValue({ worlds: [] });
  render(<FoundryWorlds />);
  expect(await screen.findByText("No Foundry world is paired yet.")).toBeInTheDocument();
});
