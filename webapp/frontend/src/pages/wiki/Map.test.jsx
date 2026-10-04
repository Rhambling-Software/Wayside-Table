/**
 * The map (WIKI-11, lane 8 page P7, #734). The Leaflet canvas is replaced by a
 * stand-in that lists what it was asked to draw, so these tests read the page:
 * what it fetches, what it lists, what each marker offers and what it sends.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import MapPage from "./Map.jsx";

const api = vi.hoisted(() => ({
  fetchAtlases: vi.fn(),
  fetchMaps: vi.fn(),
  fetchMarkers: vi.fn(),
  fetchLinks: vi.fn(),
  fetchMap: vi.fn(),
  fetchTrail: vi.fn(),
  createMarker: vi.fn(),
  deleteMarker: vi.fn(),
  revealMarker: vi.fn(),
  undoRevealMarker: vi.fn(),
  createAtlas: vi.fn(),
  createMap: vi.fn(),
  uploadMapImage: vi.fn(),
  addTrailStop: vi.fn(),
  fetchParties: vi.fn(),
  fetchSessions: vi.fn(),
}));
const who = vi.hoisted(() => ({ gm: false, search: "" }));
const drawn = vi.hoisted(() => ({ props: null }));

vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/parties.js", () => ({ fetchParties: api.fetchParties }));
vi.mock("../../api/sessions.js", () => ({ fetchSessions: api.fetchSessions }));
vi.mock("../../hooks/useCampaignRole.js", () => ({ useIsGm: () => ({ gm: who.gm, known: true }) }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: who.gm ? "u-dana" : "u-priya" } }) }));
vi.mock("../discussions/useTalk.js", () => ({
  useRoster: () => ({
    me: null,
    gms: [{ user_id: "u-dana", name: "Dana" }],
    players: [{ user_id: "u-priya", name: "Priya" }],
  }),
}));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c-1" }) };
});
vi.mock("./MapCanvas.jsx", async () => {
  const { useEffect } = await vi.importActual("react");
  function Canvas(props) {
    drawn.props = props;
    const { onReady } = props;
    useEffect(() => {
      onReady?.({ center: () => ({ x: 100, y: 50 }) });
    }, [onReady]);
    return (
      <div data-testid="canvas">
        {props.markers.map((m) => (
          <span key={m.id}>drawn {m.label}</span>
        ))}
        {props.here && <span>drawn the party</span>}
      </div>
    );
  }
  return { default: Canvas, KIND_NAME: { place: "Place", quest: "Quest", note: "Note", holding: "Holding", portal: "Travel link", danger: "Danger" } };
});

const COAST = { id: "m-coast", atlas_id: "a-1", parent_marker_id: null, name: "The Amber Coast", scale_label: "Region", width: 1000, height: 600, tiles_status: "ready", has_image: true, audience: { kind: "table" } };
const TOWN = { id: "m-town", atlas_id: "a-1", parent_marker_id: "k-town", name: "Kettlebridge", scale_label: "Town", width: 800, height: 800, tiles_status: "ready", has_image: true, audience: { kind: "table" } };
const MARKERS = {
  "m-coast": [
    { id: "k-town", map_id: "m-coast", x: 300, y: 200, kind: "place", label: "Kettlebridge", line: "A bridge town.", lore_entry_id: "e-kb", child_map_id: null, created_by: "u-dana", audience: { kind: "table" } },
    { id: "k-secret", map_id: "m-coast", x: 700, y: 400, kind: "quest", label: "Landing 7", line: null, lore_entry_id: null, child_map_id: null, created_by: "u-dana", audience: { kind: "gm" } },
  ],
  "m-town": [],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={[`/campaigns/c-1/wiki/map${who.search}`]}>
      <MapPage />
    </MemoryRouter>,
  );
}

function world({ gm }) {
  who.gm = gm;
  api.fetchAtlases.mockResolvedValue([{ id: "a-1", name: "The Amber Coast", root_map_id: null, audience: { kind: "table" } }]);
  api.fetchMaps.mockResolvedValue([COAST, TOWN]);
  api.fetchMarkers.mockImplementation((_c, mapId) =>
    Promise.resolve((MARKERS[mapId] ?? []).filter((m) => gm || m.audience.kind !== "gm")),
  );
  api.fetchLinks.mockResolvedValue([]);
  api.fetchParties.mockResolvedValue([{ id: "p-1", name: "The Lowmoor Irregulars", is_main: true }]);
  api.fetchSessions.mockResolvedValue([{ id: "s-13", number: 13, title: "The Drowned Road", status: "completed" }]);
  api.fetchTrail.mockResolvedValue([
    { id: "t-1", session_id: "s-13", days_on_road: 3, marker_id: "k-town", map_id: "m-coast", x: 300, y: 200, place: "Kettlebridge" },
  ]);
}

beforeEach(() => {
  vi.clearAllMocks();
  who.search = "";
  drawn.props = null;
});

it("opens the atlas's top map and lists every marker the reader can see", async () => {
  world({ gm: false });
  renderPage();
  const list = await screen.findByRole("heading", { name: "On this map · 1" });
  const section = list.closest("section");
  expect(within(section).getByRole("button", { name: /Kettlebridge/ })).toBeInTheDocument();
  expect(screen.queryByText(/Landing 7/)).not.toBeInTheDocument();
  expect(screen.getByText("drawn the party")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "The party’s trail" })).toBeInTheDocument();
  expect(screen.getByText(/3 days on the road/)).toBeInTheDocument();
});

it("tells the GM how many GM-only markers it shows, and offers Reveal it", async () => {
  world({ gm: true });
  api.revealMarker.mockResolvedValue({});
  renderPage();
  expect(await screen.findByText("GM view · 1 GM-only marker shown")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Landing 7/ }));
  const panel = await screen.findByRole("group", { name: "Landing 7" });
  await userEvent.click(within(panel).getByRole("button", { name: "Reveal it…" }));
  const dialog = await screen.findByRole("dialog", { name: "Reveal Landing 7" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Reveal it" }));
  await waitFor(() => expect(api.revealMarker).toHaveBeenCalledWith("c-1", "k-secret", { kind: "table" }));
  expect(await screen.findByText("Landing 7 is on the players’ map")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
});

it("a marker with its own map opens it, and the crumbs lead back up", async () => {
  world({ gm: false });
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: /Kettlebridge/ }));
  const panel = await screen.findByRole("group", { name: "Kettlebridge" });
  expect(within(panel).getByRole("link", { name: "Open the page" })).toHaveAttribute("href", "/campaigns/c-1/wiki/e-kb");
  await userEvent.click(within(panel).getByRole("button", { name: "Open the Kettlebridge map" }));
  const crumbs = await screen.findByRole("navigation", { name: "Map levels" });
  expect(within(crumbs).getByRole("button", { name: /The Amber Coast/ })).toBeInTheDocument();
  expect(within(crumbs).getByText("Kettlebridge", { selector: ".is-here" })).toBeTruthy();
  expect(await screen.findByText("Kettlebridge has no markers yet.")).toBeInTheDocument();
});

it("a player's marker takes one of her three audiences, and goes where she put it", async () => {
  world({ gm: false });
  api.createMarker.mockResolvedValue({ id: "k-new" });
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: "Add a marker" }));
  await userEvent.click(screen.getByRole("button", { name: "Put it in the middle" }));
  const dialog = await screen.findByRole("dialog", { name: "Add a marker" });
  const who = within(dialog).getByRole("group", { name: "Who sees it" });
  expect(within(who).getAllByRole("radio").map((r) => r.value)).toEqual(["mine", "party", "table"]);
  expect(within(who).getByRole("radio", { name: /Just you and the GMs/ })).toBeChecked();
  await userEvent.type(within(dialog).getByLabelText(/What is here/), "Buried the spare rope here");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
  await waitFor(() =>
    expect(api.createMarker).toHaveBeenCalledWith("c-1", "m-coast", {
      x: 100,
      y: 50,
      kind: "note",
      label: "Buried the spare rope here",
      line: null,
      audience: { kind: "mine" },
    }),
  );
});

it("says where a trail stop is only when the server does", async () => {
  world({ gm: false });
  api.fetchTrail.mockResolvedValue([
    { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: null, map_id: null, x: null, y: null, place: null },
  ]);
  renderPage();
  expect(await screen.findByText(/somewhere off your maps/)).toBeInTheDocument();
  expect(screen.queryByText("drawn the party")).not.toBeInTheDocument();
});

it("with no maps, a player is told the GMs add them and a GM can add the first", async () => {
  world({ gm: false });
  api.fetchAtlases.mockResolvedValue([]);
  renderPage();
  expect(await screen.findByText(/There are no maps yet. The GMs add them./)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Add the first map/ })).not.toBeInTheDocument();
});

it("a filter takes a kind off the map and out of the list", async () => {
  world({ gm: true });
  renderPage();
  await screen.findByRole("heading", { name: "On this map · 2" });
  await userEvent.click(screen.getByRole("button", { name: "Quests" }));
  expect(await screen.findByRole("heading", { name: "On this map · 1" })).toBeInTheDocument();
  expect(drawn.props.markers.map((m) => m.id)).toEqual(["k-town"]);
});

// A map that came in an import has no picture until the server has checked
// the file (#991 part 2, IS-489). If the check fails there is nothing to
// show, and the page must not say there is.
it("a map whose imported picture could not be used says so, and does not say it still shows", async () => {
  world({ gm: true });
  const reason =
    "This map’s picture came in an import and couldn’t be read as an image, so the map has no picture. Add its picture again.";
  api.fetchMaps.mockResolvedValue([
    { ...COAST, has_image: false, width: null, height: null, tiles_status: "failed", tiles_failure_reason: reason },
    TOWN,
  ]);
  renderPage();
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("The map’s picture couldn’t be used")).toBeInTheDocument();
  expect(within(alert).getByText(reason)).toBeInTheDocument();
  expect(screen.queryByText(/It still shows/)).toBeNull();
  expect(screen.getByText("The Amber Coast has no picture yet.")).toBeInTheDocument();
});

it("a map whose tiles failed still has its picture, and says it still shows", async () => {
  world({ gm: true });
  api.fetchMaps.mockResolvedValue([
    { ...COAST, tiles_status: "failed", tiles_failure_reason: "The server couldn’t save the map’s tiles." },
    TOWN,
  ]);
  renderPage();
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("The map couldn’t be cut into tiles")).toBeInTheDocument();
  expect(alert.textContent).toContain("The server couldn’t save the map’s tiles. It still shows, just more slowly.");
});

// A GM's upload is checked by the server after the upload has answered
// (#1074): the map comes back "cutting" with no picture, as one that came in
// an import does. The page waits on it and shows the picture when it has
// passed, without being asked.
it("a map waiting for its uploaded picture says so, and shows the picture once it has passed", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    world({ gm: true });
    const waiting = { ...COAST, has_image: false, width: null, height: null, tiles_status: "cutting" };
    api.fetchMaps.mockResolvedValueOnce([waiting, TOWN]);
    api.fetchMap.mockResolvedValue({ ...COAST, tiles_status: "cutting" });
    renderPage();
    expect(await screen.findByText("The Amber Coast has no picture yet.")).toBeInTheDocument();
    expect(screen.getByText(/Cutting The Amber Coast into tiles/)).toBeInTheDocument();
    expect(screen.queryByTestId("canvas")).toBeNull();

    await vi.advanceTimersByTimeAsync(4000);
    expect(api.fetchMap).toHaveBeenCalledWith("c-1", "m-coast");
    expect(await screen.findByTestId("canvas")).toBeInTheDocument();
    expect(screen.queryByText("The Amber Coast has no picture yet.")).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

it("a map that was given a picture it could not use says so on its page", async () => {
  world({ gm: true });
  const reason =
    "This picture is 12000 × 12000 pixels, 144 million pixels in all. The largest picture taken here is 50.33 million pixels. The map has no picture. Add its picture again.";
  api.fetchMaps.mockResolvedValue([
    { ...COAST, has_image: false, width: null, height: null, tiles_status: "failed", tiles_failure_reason: reason },
    TOWN,
  ]);
  renderPage();
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("The map’s picture couldn’t be used")).toBeInTheDocument();
  expect(within(alert).getByText(reason)).toBeInTheDocument();
  expect(screen.queryByText(/It still shows/)).toBeNull();
});
