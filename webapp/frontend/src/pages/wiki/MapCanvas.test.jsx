/**
 * MapCanvas with the real Leaflet (#367). `Map.test.jsx` replaces the canvas
 * with a stand-in, so nothing there can say what a key does on a marker; this
 * does: a focused marker is pressed by Enter and by Space (WCAG 2.1.1), the
 * keys the map answers to are left alone, and focus survives the redraw that
 * selecting causes.
 */

import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import MapCanvas, { crowdedLabels } from "./MapCanvas.jsx";

const MAP = { id: "m-1", width: 800, height: 600, has_image: true, tiles_status: "none" };
const MARKERS = [
  { id: "mk-1", x: 200, y: 150, kind: "place", label: "Saltmere", audience: { kind: "table" } },
  { id: "mk-2", x: 400, y: 330, kind: "quest", label: "The Missing Barge", audience: { kind: "table" } },
];

// jsdom lays nothing out, and Leaflet cannot fit a map into a 0 by 0 box.
let width;
let height;
beforeAll(() => {
  width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(800);
  height = vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(600);
});
afterAll(() => {
  width.mockRestore();
  height.mockRestore();
});

function Harness({ onSelect }) {
  const [selected, setSelected] = useState(null);
  return (
    <MapCanvas
      campaignId="c-1"
      map={MAP}
      markers={MARKERS}
      selected={selected}
      onSelect={(id) => {
        onSelect(id);
        setSelected(id);
      }}
      label="The map"
    />
  );
}

const marker = (name) => screen.getByRole("button", { name });

describe("MapCanvas: placing a marker", () => {
  // React rewriting the container's className dropped Leaflet's own classes,
  // and without `leaflet-container` every tile shrank to nothing: the map went
  // blank the moment "Add a marker" was pressed.
  it("keeps Leaflet's classes on the map while placing, and after", () => {
    const props = { campaignId: "c-1", map: MAP, markers: MARKERS, label: "The map" };
    const { rerender } = render(<MapCanvas {...props} placing={false} />);
    const region = screen.getByRole("region", { name: "The map" });
    expect(region).toHaveClass("leaflet-container");

    rerender(<MapCanvas {...props} placing />);
    expect(region).toHaveClass("leaflet-container", "qmap__canvas", "qmap__canvas--placing");

    rerender(<MapCanvas {...props} placing={false} />);
    expect(region).toHaveClass("leaflet-container", "qmap__canvas");
    expect(region).not.toHaveClass("qmap__canvas--placing");
  });
});

describe("MapCanvas: a marker and the keyboard", () => {
  it("draws every marker as a focusable button", () => {
    render(<Harness onSelect={() => {}} />);
    expect(marker("Place: Saltmere")).toHaveAttribute("tabindex", "0");
    expect(marker("Quest: The Missing Barge")).toHaveAttribute("aria-pressed", "false");
  });

  it("Enter on a focused marker selects it", () => {
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);
    marker("Place: Saltmere").focus();
    fireEvent.keyDown(marker("Place: Saltmere"), { key: "Enter" });
    expect(onSelect).toHaveBeenCalledExactlyOnceWith("mk-1");
    expect(marker("Place: Saltmere")).toHaveAttribute("aria-pressed", "true");
  });

  it("Space on a focused marker selects it, and does not scroll the page", () => {
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);
    marker("Quest: The Missing Barge").focus();
    const notPrevented = fireEvent.keyDown(marker("Quest: The Missing Barge"), { key: " " });
    expect(onSelect).toHaveBeenCalledExactlyOnceWith("mk-2");
    expect(notPrevented).toBe(false);
  });

  it("keeps focus on the marker through the redraw that selecting causes", () => {
    render(<Harness onSelect={() => {}} />);
    marker("Place: Saltmere").focus();
    fireEvent.keyDown(marker("Place: Saltmere"), { key: "Enter" });
    expect(marker("Place: Saltmere")).toHaveFocus();
  });

  it("leaves the map's own keys alone on a marker", () => {
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);
    marker("Place: Saltmere").focus();
    for (const key of ["ArrowLeft", "ArrowDown", "+", "-", "Tab"]) {
      const notPrevented = fireEvent.keyDown(marker("Place: Saltmere"), { key });
      expect(notPrevented, `${key} is not swallowed`).toBe(true);
    }
    fireEvent.keyDown(marker("Place: Saltmere"), { key: "Enter", ctrlKey: true });
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("does nothing for Enter on the map itself", () => {
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);
    fireEvent.keyDown(screen.getByRole("region", { name: "The map" }), { key: "Enter" });
    expect(onSelect).not.toHaveBeenCalled();
  });
});

describe("MapCanvas: labels that collide (IS-082)", () => {
  const near = [
    { id: "a", x: 200, y: 150, kind: "place", label: "Saltmere", audience: { kind: "table" } },
    { id: "b", x: 210, y: 152, kind: "portal", label: "The stair", audience: { kind: "table" } },
    { id: "c", x: 600, y: 450, kind: "place", label: "Fogshore", audience: { kind: "table" } },
  ];
  const draw = (extra = {}) => render(<MapCanvas campaignId="c-1" map={MAP} markers={near} label="The map" {...extra} />);
  const quiet = (name) => marker(name).classList.contains("qmk--quiet");

  it("keeps the more important label (a place over a travel link) and drops the other to hover", () => {
    draw();
    expect(quiet("Place: Saltmere")).toBe(false);
    expect(quiet("Portal: The stair")).toBe(true);
    expect(quiet("Place: Fogshore")).toBe(false);
  });

  it("lets the selected marker win", () => {
    draw({ selected: "b" });
    expect(quiet("Portal: The stair")).toBe(false);
    expect(quiet("Place: Saltmere")).toBe(true);
  });

  it("puts the party's label above a place's when they collide", () => {
    draw({ here: { x: 205, y: 160 }, markers: near.slice(0, 1).map((m) => ({ ...m, x: 200, y: 200 })) });
    expect(quiet("The party is here")).toBe(false);
  });

  it("ranks selected, party, place, portal, then label", () => {
    const dropped = crowdedLabels([
      { id: "p", rank: 3, text: "Gate", x: 0, y: 0 },
      { id: "z", rank: 2, text: "Zed", x: 0, y: 0 },
      { id: "a", rank: 2, text: "Ash", x: 0, y: 0 },
      { id: "far", rank: 3, text: "Far", x: 900, y: 900 },
    ]);
    expect([...dropped].sort()).toEqual(["p", "z"]);
  });

  it("does not drop labels that are far enough apart", () => {
    const apart = [
      { id: "a", rank: 2, text: "A", x: 0, y: 0 },
      { id: "b", rank: 2, text: "B", x: 0, y: 40 },
    ];
    expect(crowdedLabels(apart).size).toBe(0);
  });
});

describe("MapCanvas: a marker that opens its own map", () => {
  const mk = (extra) => ({ id: "k", x: 100, y: 100, kind: "place", label: "Saltmere", audience: { kind: "table" }, ...extra });

  it("wears a + and says so in its name when it has a child map", () => {
    const { container } = render(<MapCanvas campaignId="c-1" map={MAP} markers={[mk({ child_map_id: "m-2" })]} label="The map" />);
    expect(marker("Place: Saltmere, opens its own map")).toBeInTheDocument();
    expect(container.querySelector(".qmk__plus")).toHaveAttribute("aria-hidden", "true");
  });

  it("has neither without one", () => {
    const { container } = render(<MapCanvas campaignId="c-1" map={MAP} markers={[mk()]} label="The map" />);
    expect(marker("Place: Saltmere")).toBeInTheDocument();
    expect(container.querySelector(".qmk__plus")).toBeNull();
  });

  it("asks opensMap when given one", () => {
    render(<MapCanvas campaignId="c-1" map={MAP} markers={[mk()]} opensMap={(id) => id === "k"} label="The map" />);
    expect(marker("Place: Saltmere, opens its own map")).toBeInTheDocument();
  });
});


describe("a large map's tiles (#1282)", () => {
  const BIG = { id: "m-big", width: 3200, height: 2400, has_image: true, tiles_status: "ready" };
  const srcs = (c) => [...c.querySelectorAll("img")].map((i) => i.getAttribute("src") ?? "");

  it("reads the lowest level that fits, over the thumbnail", () => {
    const { container } = render(<MapCanvas campaignId="c-1" map={{ ...BIG, tiles_min_zoom: -4 }} markers={[]} onSelect={() => {}} />);
    const all = srcs(container);
    expect(all.some((s) => s.endsWith("/maps/m-big/thumb"))).toBe(true);
    const tiles = all.filter((s) => s.includes("/maps/m-big/tiles/"));
    expect(tiles.length).toBeGreaterThan(0);
    // Fitted to 800 × 600, a 3200 × 2400 map is at zoom -2: its tiles are
    // that level's, a handful, not the 130 native ones.
    expect(tiles.every((s) => s.includes("/tiles/-2/"))).toBe(true);
    expect(tiles.length).toBeLessThan(20);
    // Under the tiles, not over them: an image overlay's own pane sits above
    // the tile pane, and there the thumbnail hid the sharp tiles (rc3).
    const thumb = [...container.querySelectorAll("img")].find((i) => i.getAttribute("src")?.endsWith("/thumb"));
    const pane = thumb.closest(".leaflet-pane");
    expect(pane.classList.contains("leaflet-qmapThumb-pane")).toBe(true);
    // leaflet.css puts the tile pane at 200 (jsdom loads no stylesheet).
    expect(Number(pane.style.zIndex)).toBeLessThan(200);
  });

  it("reads zoom 0 for a map whose levels are not cut yet", () => {
    const { container } = render(<MapCanvas campaignId="c-1" map={{ ...BIG, tiles_min_zoom: 0 }} markers={[]} onSelect={() => {}} />);
    const tiles = srcs(container).filter((s) => s.includes("/tiles/"));
    expect(tiles.length).toBeGreaterThan(0);
    expect(tiles.every((s) => s.includes("/tiles/0/"))).toBe(true);
  });

  it("asks for a replaced picture at a new address (#1701)", () => {
    const draw = (map) => <MapCanvas campaignId="c-1" map={{ ...BIG, tiles_min_zoom: -4, ...map }} markers={[]} onSelect={() => {}} />;
    const { container, rerender } = render(draw({ image_version: "aaaa" }));
    expect(srcs(container).length).toBeGreaterThan(1);
    expect(srcs(container).every((s) => s.endsWith("?v=aaaa"))).toBe(true);
    rerender(draw({ image_version: "bbbb" }));
    expect(srcs(container).length).toBeGreaterThan(1);
    expect(srcs(container).every((s) => s.endsWith("?v=bbbb"))).toBe(true);
    // The whole image, while its tiles aren't cut.
    rerender(draw({ image_version: "bbbb", tiles_status: "none" }));
    expect(srcs(container)).toContain("/api/campaigns/c-1/maps/m-big/image?v=bbbb");
  });
});
