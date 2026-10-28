/**
 * "On the map" and "Holdings on the map" (IS-102, IS-087).
 */

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import OnTheMap from "./OnTheMap.jsx";

const api = vi.hoisted(() => ({ fetchPageMarkers: vi.fn() }));
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const marker = (id, extra) => ({
  id,
  map_id: "m-1",
  map_name: "The Coast",
  label: id,
  lore_entry_id: null,
  org_entry_id: null,
  ...extra,
});
const show = () =>
  render(
    <MemoryRouter>
      <OnTheMap campaignId="c-1" entryId="e-org" />
    </MemoryRouter>,
  );

beforeEach(() => vi.clearAllMocks());

describe("OnTheMap", () => {
  it("is 'On the map' for a page that markers open", async () => {
    api.fetchPageMarkers.mockResolvedValue([marker("Fogshore", { lore_entry_id: "e-org" })]);
    show();
    expect(await screen.findByRole("heading", { name: "On the map" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Holdings on the map" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Fogshore" })).toHaveAttribute("href", "/campaigns/c-1/wiki/map?map=m-1&marker=Fogshore");
  });

  it("is 'Holdings on the map' when the markers name the group as holder", async () => {
    api.fetchPageMarkers.mockResolvedValue([marker("Tidewatch dock", { org_entry_id: "e-org" })]);
    show();
    expect(await screen.findByRole("heading", { name: "Holdings on the map" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "On the map" })).not.toBeInTheDocument();
  });

  it("splits a page that has both, and shows one marker once", async () => {
    api.fetchPageMarkers.mockResolvedValue([
      marker("Keep", { lore_entry_id: "e-org", org_entry_id: "e-org" }),
      marker("Dock", { org_entry_id: "e-org" }),
    ]);
    show();
    expect(await screen.findByRole("heading", { name: "On the map" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Holdings on the map" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Keep" })).toHaveLength(1);
  });

  it("draws nothing when there are none", async () => {
    api.fetchPageMarkers.mockResolvedValue([]);
    const { container } = show();
    await Promise.resolve();
    expect(container).toBeEmptyDOMElement();
  });
});
