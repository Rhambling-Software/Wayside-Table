/**
 * MapCanvas with the real Leaflet (#367). `Map.test.jsx` replaces the canvas
 * with a stand-in, so nothing there can say what a key does on a marker; this
 * does: a focused marker is pressed by Enter and by Space (WCAG 2.1.1), the
 * keys the map answers to are left alone, and focus survives the redraw that
 * selecting causes.
 */

import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import MapCanvas from "./MapCanvas.jsx";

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
