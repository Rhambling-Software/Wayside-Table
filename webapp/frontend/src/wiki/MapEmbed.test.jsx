/**
 * `![[Map: X]]` in a page's body (IS-043).
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { WikiText } from "./WikiText.jsx";

const api = vi.hoisted(() => ({ fetchAtlases: vi.fn(), fetchMaps: vi.fn() }));
vi.mock("../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const COAST = { id: "m-1", name: "The Coast", has_image: true };

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchAtlases.mockResolvedValue([{ id: "a-1" }, { id: "a-2" }]);
  api.fetchMaps.mockImplementation(async (_c, atlas) => (atlas === "a-1" ? [COAST] : [{ id: "m-2", name: "Below", has_image: false }]));
});

describe("![[Map: X]]", () => {
  it("is a small picture of that map, linking to it on the map page", async () => {
    const { container } = render(<WikiText campaignId="c-1" text="Look: ![[Map: the coast]]" />);
    const link = await screen.findByRole("link", { name: "Map: the coast" });
    expect(link).toHaveAttribute("href", "/campaigns/c-1/wiki/map?map=m-1");
    const img = container.querySelector("img");
    expect(img).toHaveAttribute("src", "/api/campaigns/c-1/maps/m-1/thumb");
    expect(img).toHaveAttribute("alt", "");
    expect(img).toHaveAttribute("loading", "lazy");
  });

  it("falls back to the whole picture while the thumbnail is not made yet", async () => {
    const { container } = render(<WikiText campaignId="c-1" text="![[Map: The Coast]]" />);
    await screen.findByRole("link", { name: "Map: The Coast" });
    fireEvent.error(container.querySelector("img"));
    expect(container.querySelector("img")).toHaveAttribute("src", "/api/campaigns/c-1/maps/m-1/image");
  });

  it("asks for a replaced picture at a new address (#1701)", async () => {
    api.fetchMaps.mockResolvedValue([{ ...COAST, image_version: "aaaa" }]);
    const { container } = render(<WikiText campaignId="c-1" text="![[Map: The Coast]]" />);
    await screen.findByRole("link", { name: "Map: The Coast" });
    expect(container.querySelector("img")).toHaveAttribute("src", "/api/campaigns/c-1/maps/m-1/thumb?v=aaaa");
    fireEvent.error(container.querySelector("img"));
    expect(container.querySelector("img")).toHaveAttribute("src", "/api/campaigns/c-1/maps/m-1/image?v=aaaa");
  });

  it("looks the maps up once for any number of embeds", async () => {
    render(<WikiText campaignId="c-1" text={"![[Map: The Coast]]\n\n![[Map: Below]]"} />);
    expect(await screen.findByRole("link", { name: "Map: Below" })).toHaveAttribute("href", "/campaigns/c-1/wiki/map?map=m-2");
    expect(api.fetchAtlases).toHaveBeenCalledTimes(1);
    expect(api.fetchMaps).toHaveBeenCalledTimes(2);
  });

  it("is drawn like a missing page when there is no such map", async () => {
    render(<WikiText campaignId="c-1" text="![[Map: Nowhere]]" />);
    const missing = await screen.findByText("(no such map)");
    expect(missing.parentElement).toHaveClass("wtx-link--wanted");
    expect(missing.parentElement).toHaveTextContent("Map: Nowhere");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("asks for nothing when the body has no map embed", () => {
    render(<WikiText campaignId="c-1" text="Just [[a link]] and ![[a picture]]." />);
    expect(api.fetchAtlases).not.toHaveBeenCalled();
  });

  it("is a plain embed link, and fetches nothing, without a campaign", () => {
    render(<WikiText text="![[Map: The Coast]]" resolveLink={() => ({ kind: "page", href: "/x" })} />);
    expect(api.fetchAtlases).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Map: The Coast" })).toHaveAttribute("href", "/x");
  });

  it("leaves the writer's words when the maps cannot be read", async () => {
    api.fetchAtlases.mockRejectedValue(new Error("no"));
    render(<WikiText campaignId="c-1" text="![[Map: The Coast]]" />);
    await Promise.resolve();
    await Promise.resolve();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText(/Map: The Coast/)).toBeInTheDocument();
  });
});
