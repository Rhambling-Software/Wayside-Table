/**
 * The map (WIKI-11, lane 8 page P7, #734). The Leaflet canvas is replaced by a
 * stand-in that lists what it was asked to draw, so these tests read the page:
 * what it fetches, what it lists, what each marker offers and what it sends.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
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
  updateMarker: vi.fn(),
  createLink: vi.fn(),
  deleteLink: vi.fn(),
  updateMap: vi.fn(),
  updateAtlas: vi.fn(),
  deleteMap: vi.fn(),
  deleteAtlas: vi.fn(),
  fetchMapsBin: vi.fn(),
  restoreMap: vi.fn(),
  restoreAtlas: vi.fn(),
  deleteTrailStop: vi.fn(),
  moveTrailStop: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreEntries: vi.fn(),
}));
const who = vi.hoisted(() => ({ gm: false, search: "" }));
const drawn = vi.hoisted(() => ({ props: null }));

vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaign: api.fetchCampaign,
  fetchLoreEntry: api.fetchLoreEntry,
  fetchLoreEntries: api.fetchLoreEntries,
}));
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
  return { default: Canvas, KIND_NAME: { place: "Place", quest: "Quest", note: "Note", holding: "Holding", portal: "Portal", danger: "Danger" } };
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
  api.fetchCampaign.mockResolvedValue({ trash_retention_days: 30 });
  api.fetchLoreEntry.mockResolvedValue({ id: "e-kb", title: "Kettlebridge page" });
  api.fetchLoreEntries.mockResolvedValue([{ id: "e-9", title: "Harbour", entry_type: "location" }]);
  api.fetchSessions.mockResolvedValue([{ id: "s-13", number: 13, title: "The Drowned Road", status: "completed" }]);
  api.fetchTrail.mockResolvedValue([
    { id: "t-1", session_id: "s-13", days_on_road: 3, marker_id: "k-town", map_id: "m-coast", x: 300, y: 200, place: "Kettlebridge" },
  ]);
}

beforeEach(() => {
  vi.clearAllMocks();
  who.search = "";
  drawn.props = null;
  localStorage.clear();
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
  expect(within(who).getByRole("radio", { name: /Only you and the GMs/ })).toBeChecked();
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
  expect(alert.textContent).toContain("The server couldn’t save the map’s tiles. It still shows, more slowly.");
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

/* ── #1263, part 2: editing, links, the bin, the trail ─────────────────── */

const PNOTE = { id: "k-pnote", map_id: "m-coast", x: 10, y: 20, kind: "note", label: "Spare rope", line: null, lore_entry_id: null, child_map_id: null, created_by: "u-priya", audience: { kind: "mine" } };
const PDANGER = { id: "k-pdanger", map_id: "m-coast", x: 40, y: 50, kind: "danger", label: "Loose rocks", line: null, lore_entry_id: null, child_map_id: null, created_by: "u-priya", audience: { kind: "party", party: { id: "p-1", name: "The Lowmoor Irregulars" } } };
const GATE = { id: "k-gate", map_id: "m-coast", x: 700, y: 100, kind: "portal", label: "Gate", line: null, lore_entry_id: null, child_map_id: null, created_by: "u-dana", audience: { kind: "table" } };
const STAIR = { id: "k-stair", map_id: "m-town", x: 50, y: 60, kind: "portal", label: "Stair", line: null, lore_entry_id: null, child_map_id: null, created_by: "u-dana", audience: { kind: "table" } };

function markers(byMap) {
  api.fetchMarkers.mockImplementation((_c, mapId) => Promise.resolve(byMap[mapId] ?? []));
}
const TOWN_MARKER = MARKERS["m-coast"][0];
const open = async (name) => userEvent.click(await screen.findByRole("button", { name: new RegExp(`^${name}`) }));

describe("a marker's Edit", () => {
  it("is offered to its author, who changes only what she changed", async () => {
    world({ gm: false });
    markers({ "m-coast": [TOWN_MARKER, PNOTE], "m-town": [] });
    api.updateMarker.mockResolvedValue({ ...PNOTE, label: "Spare rope, buried" });
    renderPage();
    await open("Kettlebridge");
    expect(within(await screen.findByRole("group", { name: "Kettlebridge" })).queryByRole("button", { name: "Edit" })).toBeNull();
    await open("Spare rope");
    const panel = await screen.findByRole("group", { name: "Spare rope" });
    expect(within(panel).getByText("Only you and the GMs · added by Priya")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Spare rope" });
    expect(within(dialog).queryByText("The page it’s about")).toBeNull();
    expect(within(dialog).queryByLabelText("Opens this map")).toBeNull();
    expect(within(dialog).getByRole("radio", { name: /Only you and the GMs/ })).toBeChecked();
    await userEvent.type(within(dialog).getByLabelText(/What is here/), ", buried");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    await waitFor(() => expect(api.updateMarker).toHaveBeenCalledWith("c-1", "k-pnote", { label: "Spare rope, buried" }));
  });

  it("sends a player's change of audience with the party she is looking at", async () => {
    world({ gm: false });
    markers({ "m-coast": [PNOTE], "m-town": [] });
    api.updateMarker.mockResolvedValue(PNOTE);
    renderPage();
    await open("Spare rope");
    await userEvent.click(within(await screen.findByRole("group", { name: "Spare rope" })).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Spare rope" });
    await userEvent.click(within(dialog).getByRole("radio", { name: /The party/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    await waitFor(() => expect(api.updateMarker).toHaveBeenCalledWith("c-1", "k-pnote", { audience: { kind: "party", party_id: "p-1" } }));
  });

  it("says whose a player's marker is and who sees it, whatever its kind, to the GM", async () => {
    world({ gm: true });
    markers({ "m-coast": [TOWN_MARKER, PDANGER], "m-town": [] });
    renderPage();
    const row = await screen.findByRole("button", { name: /Loose rocks/ });
    expect(row).toHaveTextContent("Priya · The party");
    expect(screen.getByRole("button", { name: /^Kettlebridge/ })).not.toHaveTextContent("Priya");
    await userEvent.click(row);
    expect(within(await screen.findByRole("group", { name: "Loose rocks" })).getByText("The party · added by Priya")).toBeInTheDocument();
  });

  it("names the player on her own-and-the-GMs marker, to the GM", async () => {
    world({ gm: true });
    markers({ "m-coast": [TOWN_MARKER, PNOTE], "m-town": [] });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /Spare rope/ }));
    expect(within(await screen.findByRole("group", { name: "Spare rope" })).getByText("Priya and the GMs · added by Priya")).toBeInTheDocument();
  });

  it("lets a GM link a page, a holder and a map", async () => {
    world({ gm: true });
    api.updateMarker.mockResolvedValue(TOWN_MARKER);
    renderPage();
    await open("Landing 7");
    await userEvent.click(within(await screen.findByRole("group", { name: "Landing 7" })).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Landing 7" });
    expect(within(dialog).queryByText("Held by")).toBeNull();
    await userEvent.type(within(dialog).getByRole("searchbox"), "harb");
    await userEvent.click(await within(dialog).findByRole("button", { name: "Choose Harbour" }));
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "holding");
    expect(within(dialog).getByText("Held by")).toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText("Opens this map"), "m-town");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    await waitFor(() =>
      expect(api.updateMarker).toHaveBeenCalledWith("c-1", "k-secret", { kind: "holding", lore_entry_id: "e-9", child_map_id: "m-town" }),
    );
  });

  it("clears a page with an explicit null", async () => {
    world({ gm: true });
    api.updateMarker.mockResolvedValue(TOWN_MARKER);
    renderPage();
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Kettlebridge" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Take off Kettlebridge page" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    await waitFor(() => expect(api.updateMarker).toHaveBeenCalledWith("c-1", "k-town", { lore_entry_id: null }));
  });

  it("names the linked page by its title, and says so when it can't be read", async () => {
    world({ gm: true });
    renderPage();
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Edit" }));
    let dialog = await screen.findByRole("dialog", { name: "Edit Kettlebridge" });
    expect(await within(dialog).findByText("Kettlebridge page")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    api.fetchLoreEntry.mockRejectedValue(Object.assign(new Error("Not found"), { status: 404 }));
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Edit" }));
    dialog = await screen.findByRole("dialog", { name: "Edit Kettlebridge" });
    expect(await within(dialog).findByText("A page you can’t open")).toBeInTheDocument();
  });

  it("shows the server's sentence when it says no, and tries again", async () => {
    world({ gm: false });
    markers({ "m-coast": [PNOTE], "m-town": [] });
    api.updateMarker.mockRejectedValueOnce(new Error("Only the GMs and whoever added it can change a marker.")).mockResolvedValue(PNOTE);
    renderPage();
    await open("Spare rope");
    await userEvent.click(within(await screen.findByRole("group", { name: "Spare rope" })).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Spare rope" });
    await userEvent.type(within(dialog).getByLabelText(/What is here/), "!");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    expect(await within(dialog).findByText(/Only the GMs and whoever added it can change a marker\./)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.updateMarker).toHaveBeenCalledTimes(2));
  });

  it("adds a marker with its page for a GM", async () => {
    world({ gm: true });
    api.createMarker.mockResolvedValue({ id: "k-new" });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a marker" }));
    await userEvent.click(screen.getByRole("button", { name: "Put it in the middle" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a marker" });
    await userEvent.type(within(dialog).getByLabelText(/What is here/), "The harbour");
    await userEvent.type(within(dialog).getByRole("searchbox"), "harb");
    await userEvent.click(await within(dialog).findByRole("button", { name: "Choose Harbour" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    await waitFor(() =>
      expect(api.createMarker).toHaveBeenCalledWith("c-1", "m-coast", expect.objectContaining({ label: "The harbour", lore_entry_id: "e-9", audience: { kind: "table" } })),
    );
  });
});

describe("Move", () => {
  it("puts the marker down when another map is opened, so a click there can't move it (#1720)", async () => {
    world({ gm: true });
    api.updateMarker.mockResolvedValue({});
    renderPage();
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Move" }));
    expect(drawn.props.placing).toBe(true);
    await userEvent.click(within(screen.getByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: /Open/ }));
    await waitFor(() => expect(screen.queryByText("drawn Landing 7")).toBeNull());
    expect(drawn.props.placing).toBe(false);
    act(() => drawn.props.onPick({ x: 777, y: 777 }));
    await act(async () => {});
    expect(api.updateMarker).not.toHaveBeenCalled();
  });

  it("puts the map in place mode, then sends the spot", async () => {
    world({ gm: true });
    api.updateMarker.mockResolvedValue(TOWN_MARKER);
    renderPage();
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Move" }));
    expect(await screen.findByText("Click or tap where it goes")).toBeInTheDocument();
    expect(drawn.props.placing).toBe(true);
    act(() => drawn.props.onPick({ x: 5, y: 6 }));
    await waitFor(() => expect(api.updateMarker).toHaveBeenCalledWith("c-1", "k-town", { x: 5, y: 6 }));
    expect(screen.queryByText("Click or tap where it goes")).toBeNull();
  });

  it("can be cancelled", async () => {
    world({ gm: true });
    renderPage();
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Move" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(drawn.props.placing).toBe(false);
    expect(api.updateMarker).not.toHaveBeenCalled();
  });
});

describe("travel links", () => {
  const LINK = {
    id: "l-1",
    note: "The ferry runs at dusk",
    audience: "gm",
    ends: [
      { marker_id: "k-gate", label: "Gate", map_id: "m-coast", map_name: "The Amber Coast" },
      { marker_id: "k-stair", label: "Stair", map_id: "m-town", map_name: "Kettlebridge" },
    ],
  };
  beforeEach(() => {
    world({ gm: true });
    markers({ "m-coast": [TOWN_MARKER, GATE], "m-town": [STAIR] });
  });

  it("marks a GMs-only link, and a GM removes it after being asked", async () => {
    api.fetchLinks.mockResolvedValue([LINK]);
    api.deleteLink.mockResolvedValue(null);
    renderPage();
    await open("Gate");
    const panel = await screen.findByRole("group", { name: "Gate" });
    expect(within(panel).getByRole("button", { name: "Travel to Kettlebridge · GMs only" })).toBeInTheDocument();
    expect(within(panel).getByText("Kettlebridge: The ferry runs at dusk")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Remove the link to Kettlebridge" }));
    expect(api.deleteLink).not.toHaveBeenCalled();
    const ask = await screen.findByRole("dialog", { name: "Remove the link to Kettlebridge?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Remove the link" }));
    await waitFor(() => expect(api.deleteLink).toHaveBeenCalledWith("c-1", "l-1"));
  });

  it("links a travel-link marker to a marker on another map", async () => {
    api.createLink.mockResolvedValue({ id: "l-2" });
    renderPage();
    await open("Gate");
    await userEvent.click(within(await screen.findByRole("group", { name: "Gate" })).getByRole("button", { name: "Link to another map…" }));
    const dialog = await screen.findByRole("dialog", { name: "Link Gate to another map" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Which marker"), "k-stair");
    await userEvent.type(within(dialog).getByLabelText(/A note/), "By ferry");
    await userEvent.click(within(dialog).getByRole("radio", { name: "GMs only" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Link them" }));
    await waitFor(() =>
      expect(api.createLink).toHaveBeenCalledWith("c-1", "m-coast", { from_marker_id: "k-gate", to_marker_id: "k-stair", note: "By ferry", audience: { kind: "gm" } }),
    );
  });

  it("links two portals on the same map (#1273)", async () => {
    const EXIT = { ...GATE, id: "k-exit", label: "Cave mouth", x: 100, y: 500 };
    markers({ "m-coast": [TOWN_MARKER, GATE, EXIT], "m-town": [STAIR] });
    api.createLink.mockResolvedValue({ id: "l-4" });
    renderPage();
    await open("Gate");
    await userEvent.click(within(await screen.findByRole("group", { name: "Gate" })).getByRole("button", { name: "Link to another map…" }));
    const dialog = await screen.findByRole("dialog", { name: "Link Gate to another map" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Which map"), "m-coast");
    expect(within(dialog).getByRole("option", { name: /This map · The Amber Coast/ })).toBeInTheDocument();
    // Not the portal itself.
    expect(within(within(dialog).getByLabelText("Which marker")).queryByRole("option", { name: /^Gate/ })).toBeNull();
    await userEvent.selectOptions(within(dialog).getByLabelText("Which marker"), "k-exit");
    await userEvent.type(within(dialog).getByLabelText(/A note/), "The Shifting Caves");
    await userEvent.click(within(dialog).getByRole("button", { name: "Link them" }));
    await waitFor(() =>
      expect(api.createLink).toHaveBeenCalledWith("c-1", "m-coast", { from_marker_id: "k-gate", to_marker_id: "k-exit", note: "The Shifting Caves", audience: { kind: "table" } }),
    );
  });

  it("offers a portal's linked exits first after a stop there (#1273)", async () => {
    api.fetchLinks.mockResolvedValue([LINK]);
    api.fetchTrail.mockResolvedValue([
      { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: "k-gate", map_id: "m-coast", x: 700, y: 100, place: "Gate", jumped: false, after_session_number: 13 },
    ]);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
    const first = await within(dialog).findByRole("button", { name: "Came out at Stair" });
    expect(first).toHaveTextContent("linked");
    const outs = within(dialog).getAllByRole("button", { name: /^Came out at / });
    expect(outs[0]).toBe(first);
  });

  it("can add the other end by placing it on the other map", async () => {
    api.createMarker.mockResolvedValue({ id: "k-end" });
    api.createLink.mockResolvedValue({ id: "l-3" });
    renderPage();
    await open("Gate");
    await userEvent.click(within(await screen.findByRole("group", { name: "Gate" })).getByRole("button", { name: "Link to another map…" }));
    const dialog = await screen.findByRole("dialog", { name: "Link Gate to another map" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Which marker"), "new");
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose the spot" }));
    expect(await screen.findByText("Click or tap where it goes")).toBeInTheDocument();
    await waitFor(() => expect(drawn.props.map.id).toBe("m-town"));
    act(() => drawn.props.onPick({ x: 7, y: 8 }));
    await waitFor(() => expect(api.createLink).toHaveBeenCalledWith("c-1", "m-town", expect.objectContaining({ from_marker_id: "k-gate", to_marker_id: "k-end" })));
    expect(api.createMarker).toHaveBeenCalledWith("c-1", "m-town", expect.objectContaining({ x: 7, y: 8, kind: "portal" }));
  });

  it("offers a player no way to make or remove a link", async () => {
    world({ gm: false });
    markers({ "m-coast": [TOWN_MARKER, GATE], "m-town": [STAIR] });
    api.fetchLinks.mockResolvedValue([{ ...LINK, audience: "table" }]);
    renderPage();
    await open("Gate");
    const panel = await screen.findByRole("group", { name: "Gate" });
    expect(within(panel).getByRole("button", { name: "Travel to Kettlebridge" })).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /Link to another map|Remove the link/ })).toBeNull();
  });
});

describe("adding a map that fails to upload", () => {
  const picture = () => new File(["x"], "halls.png", { type: "image/png" });
  async function fill(dialog, where) {
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "The Halls");
    if (where) await userEvent.selectOptions(within(dialog).getByLabelText("Inside"), where);
    await userEvent.upload(within(dialog).getByLabelText("The picture"), picture());
  }

  it("keeps the map it made and retries only the upload", async () => {
    world({ gm: true });
    api.createAtlas.mockResolvedValue({ id: "a-2" });
    api.createMap.mockResolvedValue({ id: "m-new", name: "The Halls" });
    api.uploadMapImage.mockRejectedValueOnce(new Error("That picture is too big.")).mockResolvedValue({ id: "m-new", name: "The Halls" });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a map" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a map" });
    await fill(dialog, "new");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add the map" }));
    expect(await within(dialog).findByText(/The picture didn’t upload, so The Halls has none yet\. That picture is too big\./)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.uploadMapImage).toHaveBeenCalledTimes(2));
    expect(api.createAtlas).toHaveBeenCalledTimes(1);
    expect(api.createMap).toHaveBeenCalledTimes(1);
    expect(api.createMap).toHaveBeenCalledWith("c-1", "a-2", { name: "The Halls", scale_label: null, parent_marker_id: null, audience: { kind: "table" } });
  });

  it("makes no second map when the upload button is pressed again, and may be left without a picture", async () => {
    world({ gm: true });
    api.createMap.mockResolvedValue({ id: "m-new", name: "The Halls" });
    api.uploadMapImage.mockRejectedValue(new Error("That picture is too big."));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a map" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a map" });
    await fill(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Add the map" }));
    await within(dialog).findByText(/too big/);
    await userEvent.click(within(dialog).getByRole("button", { name: "Upload the picture" }));
    await waitFor(() => expect(api.uploadMapImage).toHaveBeenCalledTimes(2));
    expect(api.createMap).toHaveBeenCalledTimes(1);
    await userEvent.click(within(dialog).getByRole("button", { name: "Leave it without a picture" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add a map" })).toBeNull());
  });

  it("asks for a level name", async () => {
    world({ gm: true });
    api.createMap.mockResolvedValue({ id: "m-new", name: "The Halls" });
    api.uploadMapImage.mockResolvedValue({ id: "m-new", name: "The Halls" });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a map" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a map" });
    await fill(dialog);
    await userEvent.type(within(dialog).getByLabelText(/Level name/), "Dungeon");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add the map" }));
    await waitFor(() =>
      expect(api.createMap).toHaveBeenCalledWith("c-1", "a-1", expect.objectContaining({ scale_label: "Dungeon", audience: { kind: "table" } })),
    );
  });
});

describe("looking after maps and atlases", () => {
  beforeEach(() => world({ gm: true }));

  it("lists every map of the atlas, for a GM only", async () => {
    renderPage();
    const list = (await screen.findByRole("heading", { name: "Maps in this atlas · 2" })).closest("section");
    expect(within(list).getByRole("button", { name: "Open Kettlebridge" })).toBeInTheDocument();
    expect(within(list).getByText(/open now/)).toBeInTheDocument();
  });

  it("is not offered to a player", async () => {
    world({ gm: false });
    renderPage();
    await screen.findByRole("heading", { name: "On this map · 1" });
    expect(screen.queryByRole("heading", { name: /Maps in this atlas/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Trash" })).toBeNull();
  });

  it("renames a map, clears its level name, and asks before it goes to the bin", async () => {
    api.updateMap.mockResolvedValue({});
    api.deleteMap.mockResolvedValue(null);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Settings for Kettlebridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Settings for Kettlebridge" });
    await userEvent.clear(within(dialog).getByLabelText(/^Name/));
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Kettle Bridge");
    await userEvent.clear(within(dialog).getByLabelText(/Level name/));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    await waitFor(() => expect(api.updateMap).toHaveBeenCalledWith("c-1", "m-town", { name: "Kettle Bridge", scale_label: null }));

    await userEvent.click(await screen.findByRole("button", { name: "Settings for Kettlebridge" }));
    const again = await screen.findByRole("dialog", { name: "Settings for Kettlebridge" });
    await userEvent.click(within(again).getByRole("button", { name: "Delete this map" }));
    const ask = await screen.findByRole("dialog", { name: "Delete Kettlebridge?" });
    expect(within(ask).getByText(/can be restored for 30 days/)).toBeInTheDocument();
    expect(api.deleteMap).not.toHaveBeenCalled();
    await userEvent.click(within(ask).getByRole("button", { name: "Delete the map" }));
    await waitFor(() => expect(api.deleteMap).toHaveBeenCalledWith("c-1", "m-town"));
  });

  it("says the retention the campaign has", async () => {
    api.fetchCampaign.mockResolvedValue({ trash_retention_days: 14 });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Settings for Kettlebridge" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete this map" }));
    const ask = await screen.findByRole("dialog", { name: "Delete Kettlebridge?" });
    expect(within(ask).getByText(/can be restored for 14 days/)).toBeInTheDocument();
  });

  it("offers to add a picture where there is none", async () => {
    api.fetchMaps.mockResolvedValue([{ ...COAST, has_image: false, width: null, height: null }, TOWN]);
    api.uploadMapImage.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add the picture" }));
    const dialog = await screen.findByRole("dialog", { name: "Add the picture of The Amber Coast" });
    await userEvent.upload(within(dialog).getByLabelText("The picture"), new File(["x"], "c.png", { type: "image/png" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add the picture" }));
    await waitFor(() => expect(api.uploadMapImage).toHaveBeenCalledWith("c-1", "m-coast", expect.any(File)));
  });

  it("replaces a picture from a map's settings", async () => {
    api.uploadMapImage.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Settings for Kettlebridge" }));
    await userEvent.click(await screen.findByRole("button", { name: "Replace the picture" }));
    const dialog = await screen.findByRole("dialog", { name: "Replace the picture of Kettlebridge" });
    await userEvent.upload(within(dialog).getByLabelText("The picture"), new File(["x"], "c.png", { type: "image/png" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Replace the picture" }));
    await waitFor(() => expect(api.uploadMapImage).toHaveBeenCalledWith("c-1", "m-town", expect.any(File)));
  });

  it("changes an atlas's name and first map, and deletes it after asking", async () => {
    api.updateAtlas.mockResolvedValue({});
    api.deleteAtlas.mockResolvedValue(null);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Atlas settings" }));
    const dialog = await screen.findByRole("dialog", { name: "Settings for the The Amber Coast atlas" });
    await userEvent.clear(within(dialog).getByLabelText(/^Name/));
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Coast");
    await userEvent.selectOptions(within(dialog).getByLabelText("First map"), "m-town");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save it" }));
    await waitFor(() => expect(api.updateAtlas).toHaveBeenCalledWith("c-1", "a-1", { name: "Coast", root_map_id: "m-town" }));

    await userEvent.click(await screen.findByRole("button", { name: "Atlas settings" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete this atlas" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete the atlas" }));
    await waitFor(() => expect(api.deleteAtlas).toHaveBeenCalledWith("c-1", "a-1"));
  });

  it("lists the bin with when each goes for good, and restores", async () => {
    api.fetchMapsBin.mockResolvedValue([
      { kind: "map", id: "m-old", name: "The Cellar", atlas_id: "a-1", atlas_name: "The Amber Coast", deleted_at: "2026-10-20T10:00:00Z", deleted_by: { user_id: "u-dana", name: "Dana" }, purge_at: "2026-11-19T10:00:00Z" },
      { kind: "atlas", id: "a-old", name: "Under", atlas_id: null, atlas_name: null, deleted_at: "2026-10-21T10:00:00Z", deleted_by: null, purge_at: "2026-11-20T10:00:00Z" },
    ]);
    api.restoreMap.mockResolvedValue({});
    api.restoreAtlas.mockRejectedValue(new Error("That atlas is in the trash."));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Trash" }));
    const dialog = await screen.findByRole("dialog", { name: "Maps in the trash" });
    expect(await within(dialog).findByText(/deleted for good on 19 November/)).toBeInTheDocument();
    expect(within(dialog).getByText(/deleted by Dana/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Restore The Cellar" }));
    await waitFor(() => expect(api.restoreMap).toHaveBeenCalledWith("c-1", "m-old"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Restore Under" }));
    expect(await within(dialog).findByText(/Under wasn’t restored\. That atlas is in the trash\./)).toBeInTheDocument();
    expect(api.restoreAtlas).toHaveBeenCalledWith("c-1", "a-old");
  });

  it("says plainly when the bin is empty", async () => {
    api.fetchMapsBin.mockResolvedValue([]);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Trash" }));
    expect(await screen.findByText("Nothing is in the trash.")).toBeInTheDocument();
  });

  it("shows the server's sentence when a removal fails, with Try again", async () => {
    api.deleteMarker.mockRejectedValueOnce(new Error("The server is busy.")).mockResolvedValue(null);
    renderPage();
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: "Remove" }));
    await userEvent.click(await screen.findByRole("button", { name: "Remove it" }));
    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("Kettlebridge wasn’t removed; it is still on the map. The server is busy.");
    await userEvent.click(within(banner).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.deleteMarker).toHaveBeenCalledTimes(2));
  });
});

describe("on this map (#1276)", () => {
  it("groups the markers by kind, folded, and finds them by name", async () => {
    world({ gm: true });
    renderPage();
    const list = (await screen.findByRole("heading", { name: /On this map/ })).closest("section");
    const groups = list.querySelectorAll("details");
    expect([...groups].map((d) => d.querySelector("summary").textContent)).toEqual([" Places · 1", " Quests · 1"]);
    expect([...groups].some((d) => d.hasAttribute("open"))).toBe(false);
    await userEvent.type(within(list).getByLabelText("Find a marker"), "land");
    const found = list.querySelectorAll("details");
    expect(found).toHaveLength(1);
    expect(found[0]).toHaveAttribute("open");
    expect(within(found[0]).getByRole("button", { name: /Landing 7/ })).toBeInTheDocument();
    await userEvent.type(within(list).getByLabelText("Find a marker"), "zzz");
    expect(within(list).getByText("No marker matches.")).toBeInTheDocument();
  });
});

describe("the trail", () => {
  it("links each stop to its session, and a GM can remove one after being asked", async () => {
    world({ gm: true });
    api.deleteTrailStop.mockResolvedValue(null);
    renderPage();
    const trail = (await screen.findByRole("heading", { name: "The party’s trail" })).closest("section");
    expect(within(trail).getByRole("link", { name: "Open Session 13" })).toHaveAttribute("href", "/sessions/s-13");
    await userEvent.click(within(trail).getByRole("button", { name: /Remove this stop/ }));
    expect(api.deleteTrailStop).not.toHaveBeenCalled();
    const ask = await screen.findByRole("dialog", { name: "Take this stop off the trail?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Remove this stop" }));
    await waitFor(() => expect(api.deleteTrailStop).toHaveBeenCalledWith("c-1", "p-1", "t-1"));
  });

  it("links the stops in a stop's own panel too, and gives a player no Remove", async () => {
    world({ gm: false });
    renderPage();
    await screen.findByRole("heading", { name: "The party’s trail" });
    act(() => drawn.props.onSelect("trail:k-town"));
    const panel = await screen.findByRole("group", { name: /Kettlebridge, one visit/ });
    expect(within(panel).getByRole("link", { name: /Session 13/ })).toHaveAttribute("href", "/sessions/s-13");
    expect(screen.queryByRole("button", { name: /Remove this stop/ })).toBeNull();
  });

  it("removes a stop from its panel for a GM", async () => {
    world({ gm: true });
    renderPage();
    await screen.findByRole("heading", { name: "The party’s trail" });
    act(() => drawn.props.onSelect("trail:k-town"));
    const panel = await screen.findByRole("group", { name: /Kettlebridge, one visit/ });
    expect(within(panel).getByRole("button", { name: /Remove this stop/ })).toBeInTheDocument();
  });

  it("lets a GM end the trail at a spot on the map", async () => {
    world({ gm: true });
    api.addTrailStop.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
    await userEvent.type(within(dialog).getByLabelText(/Days on the road/), "2");
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose the spot" }));
    expect(await screen.findByText("Click or tap where they ended up")).toBeInTheDocument();
    act(() => drawn.props.onPick({ x: 120, y: 80 }));
    await waitFor(() =>
      expect(api.addTrailStop).toHaveBeenCalledWith("c-1", "p-1", {
        session_id: "s-13",
        map_id: "m-coast",
        x: 120,
        y: 80,
        days_on_road: 2,
        jumped: false,
      }),
    );
  });

  it("keeps waiting for the stop's spot when another map is opened (#1720)", async () => {
    world({ gm: true });
    api.addTrailStop.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose the spot" }));
    await open("Kettlebridge");
    await userEvent.click(within(await screen.findByRole("group", { name: "Kettlebridge" })).getByRole("button", { name: /Open/ }));
    await waitFor(() => expect(screen.queryByText("drawn Landing 7")).toBeNull());
    expect(drawn.props.placing).toBe(true);
    act(() => drawn.props.onPick({ x: 12, y: 8 }));
    await waitFor(() => expect(api.addTrailStop).toHaveBeenCalledWith("c-1", "p-1", expect.objectContaining({ map_id: "m-town", x: 12, y: 8 })));
  });

  it("ends at a marker found by its name", async () => {
    world({ gm: true });
    api.addTrailStop.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
    expect(within(dialog).queryByLabelText(/Where did they come out/)).toBeNull();
    await userEvent.type(within(dialog).getByLabelText("Where did they end up?"), "kettle");
    expect(within(dialog).queryByRole("button", { name: "Choose Landing 7" })).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose Kettlebridge" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the stop" }));
    await waitFor(() =>
      expect(api.addTrailStop).toHaveBeenCalledWith("c-1", "p-1", { session_id: "s-13", marker_id: "k-town", days_on_road: null, jumped: false }),
    );
  });

  it("offers a danger as a stop, like any marker (#1271)", async () => {
    world({ gm: true });
    const ambush = { ...MARKERS["m-coast"][0], id: "k-ambush", kind: "danger", label: "Goblin Ambush", lore_entry_id: null };
    api.fetchMarkers.mockImplementation((_c, mapId) => Promise.resolve(mapId === "m-coast" ? [...MARKERS["m-coast"], ambush] : MARKERS[mapId] ?? []));
    api.addTrailStop.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
    // Nothing is listed until something is typed (#1283).
    expect(within(dialog).queryByRole("button", { name: /^Choose (Goblin|Kettlebridge|Landing)/ })).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Choose a spot on the map" })).toHaveTextContent("Or choose a spot on the map…");
    await userEvent.type(within(dialog).getByLabelText("Where did they end up?"), "gob");
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose Goblin Ambush" }));
    expect(within(dialog).getByRole("button", { name: "Take off Goblin Ambush" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the stop" }));
    await waitFor(() =>
      expect(api.addTrailStop).toHaveBeenCalledWith("c-1", "p-1", { session_id: "s-13", marker_id: "k-ambush", days_on_road: null, jumped: false }),
    );
  });

  describe("after a stop at a portal (#1273)", () => {
    beforeEach(() => {
      world({ gm: true });
      api.fetchMarkers.mockImplementation((_c, mapId) => Promise.resolve(mapId === "m-coast" ? [...MARKERS["m-coast"], GATE] : MARKERS[mapId] ?? []));
      api.fetchTrail.mockResolvedValue([
        { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: "k-gate", map_id: "m-coast", x: 700, y: 100, place: "Gate", jumped: false, after_session_number: 13 },
      ]);
      api.addTrailStop.mockResolvedValue({});
    });

    it("asks where they came out, and saves that first with no line to it", async () => {
      renderPage();
      await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
      const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
      expect(within(dialog).getByRole("checkbox", { name: /No line to it/ })).toBeChecked();
      const out = within(dialog).getByLabelText("Where did they come out of Gate?");
      expect(within(dialog).queryByRole("button", { name: "Came out at Gate" })).toBeNull();
      await userEvent.type(out, "kettle");
      await userEvent.click(within(dialog).getByRole("button", { name: "Came out at Kettlebridge" }));
      await userEvent.type(within(dialog).getByLabelText("Where did they end up?"), "landing");
      await userEvent.click(within(dialog).getByRole("button", { name: "Choose Landing 7" }));
      await userEvent.click(within(dialog).getByRole("button", { name: "Save the stops" }));
      await waitFor(() => expect(api.addTrailStop).toHaveBeenCalledTimes(2));
      expect(api.addTrailStop.mock.calls.map((c) => c[2])).toEqual([
        { session_id: "s-13", marker_id: "k-town", days_on_road: null, jumped: true },
        { session_id: "s-13", marker_id: "k-secret", days_on_road: null, jumped: false },
      ]);
    });

    it("saves with no exit given: the new stop has no line to it", async () => {
      renderPage();
      await userEvent.click(await screen.findByRole("button", { name: "Add a stop…" }));
      const dialog = await screen.findByRole("dialog", { name: "Add a stop" });
      await userEvent.type(within(dialog).getByLabelText("Where did they end up?"), "kettle");
      await userEvent.click(within(dialog).getByRole("button", { name: "Choose Kettlebridge" }));
      await userEvent.click(within(dialog).getByRole("button", { name: "Save the stop" }));
      await waitFor(() =>
        expect(api.addTrailStop).toHaveBeenCalledWith("c-1", "p-1", { session_id: "s-13", marker_id: "k-town", days_on_road: null, jumped: true }),
      );
    });
  });

  it("opens a stop's session in the list when its place is chosen on the map (#1283)", async () => {
    world({ gm: true });
    api.fetchSessions.mockResolvedValue([
      { id: "s-12", number: 12, title: "The Salt Road", status: "completed" },
      { id: "s-13", number: 13, title: "The Drowned Road", status: "completed" },
    ]);
    api.fetchTrail.mockResolvedValue([
      { id: "t-0", session_id: "s-12", days_on_road: null, marker_id: "k-town", map_id: "m-coast", x: 300, y: 200, place: "Kettlebridge", jumped: false, after_session_number: 12 },
      { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: "k-secret", map_id: "m-coast", x: 700, y: 400, place: "Landing 7", jumped: false, after_session_number: 13 },
    ]);
    renderPage();
    const trail = (await screen.findByRole("heading", { name: "The party’s trail" })).closest("section");
    const older = () => trail.querySelectorAll("details")[1];
    expect(older()).not.toHaveAttribute("open");
    act(() => drawn.props.onSelect("trail:k-town"));
    await waitFor(() => expect(older()).toHaveAttribute("open"));
  });

  it("draws no line to a stop reached by portal or magic", async () => {
    world({ gm: false });
    api.fetchTrail.mockResolvedValue([
      { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: "k-town", map_id: "m-coast", x: 300, y: 200, place: "Kettlebridge", jumped: false, after_session_number: 13 },
      { id: "t-2", session_id: "s-13", days_on_road: null, marker_id: null, map_id: "m-coast", x: 10, y: 10, place: null, jumped: true, after_session_number: 13 },
      { id: "t-3", session_id: "s-13", days_on_road: null, marker_id: null, map_id: "m-coast", x: 20, y: 30, place: null, jumped: false, after_session_number: 13 },
    ]);
    renderPage();
    await waitFor(() => expect(drawn.props.trail.lines).toEqual([[[10, 10], [20, 30]]]));
    expect(screen.getByText(/by portal or magic/)).toBeInTheDocument();
  });

  it("groups the trail by session, the latest open, and lets a GM move a stop in its session (#1275)", async () => {
    world({ gm: true });
    api.fetchSessions.mockResolvedValue([
      { id: "s-12", number: 12, title: "The Salt Road", status: "completed" },
      { id: "s-13", number: 13, title: "The Drowned Road", status: "completed" },
    ]);
    api.fetchTrail.mockResolvedValue([
      { id: "t-0", session_id: "s-12", days_on_road: null, marker_id: null, map_id: "m-coast", x: 5, y: 5, place: null, jumped: false, after_session_number: 12 },
      { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: "k-town", map_id: "m-coast", x: 300, y: 200, place: "Kettlebridge", jumped: false, after_session_number: 13 },
      { id: "t-2", session_id: "s-13", days_on_road: null, marker_id: "k-secret", map_id: "m-coast", x: 700, y: 400, place: "Landing 7", jumped: false, after_session_number: 13 },
    ]);
    api.moveTrailStop.mockResolvedValue(["t-2", "t-1"]);
    renderPage();
    const trail = (await screen.findByRole("heading", { name: "The party’s trail" })).closest("section");
    const groups = trail.querySelectorAll("details");
    expect(groups).toHaveLength(2);
    expect(groups[0]).toHaveAttribute("open");
    expect(groups[0].querySelector("summary")).toHaveTextContent("Session 13 · The Drowned Road · 2 stops");
    expect(groups[1]).not.toHaveAttribute("open");
    expect(within(groups[0]).getByRole("button", { name: "Move earlier: Kettlebridge" })).toBeDisabled();
    expect(within(groups[1]).queryByRole("button", { name: /Move/ })).toBeNull();
    // A folded group says it opens (#1283).
    expect(groups[1].querySelector("summary")).toHaveTextContent("Show");
    expect(groups[1].querySelector(".qmap__toggle-show")).toBeInTheDocument();
    await userEvent.click(within(groups[0]).getByRole("button", { name: "Move earlier: Landing 7" }));
    await waitFor(() => expect(api.moveTrailStop).toHaveBeenCalledWith("c-1", "p-1", "t-2", "earlier"));
  });

  describe("with two parties (D168)", () => {
    beforeEach(() => {
      world({ gm: false });
      api.fetchParties.mockResolvedValue([
        { id: "p-1", name: "The Lowmoor Irregulars", is_main: true },
        { id: "p-2", name: "The Ember Company", is_main: false },
      ]);
    });

    it("has a switcher, and reads the trail of the party chosen", async () => {
      renderPage();
      const group = await screen.findByRole("group", { name: "Party" });
      expect(within(group).getByRole("button", { name: "The Lowmoor Irregulars" })).toHaveAttribute("aria-pressed", "true");
      await userEvent.click(within(group).getByRole("button", { name: "The Ember Company" }));
      await waitFor(() => expect(api.fetchTrail).toHaveBeenLastCalledWith("c-1", "p-2"));
    });

    it("sends the chosen party with a player's party audience", async () => {
      api.createMarker.mockResolvedValue({ id: "k-new" });
      renderPage();
      await userEvent.click(await screen.findByRole("button", { name: "The Ember Company" }));
      await waitFor(() => expect(api.fetchTrail).toHaveBeenLastCalledWith("c-1", "p-2"));
      await userEvent.click(screen.getByRole("button", { name: "Add a marker" }));
      await userEvent.click(screen.getByRole("button", { name: "Put it in the middle" }));
      const dialog = await screen.findByRole("dialog", { name: "Add a marker" });
      await userEvent.type(within(dialog).getByLabelText(/What is here/), "Camp");
      await userEvent.click(within(dialog).getByRole("radio", { name: /The party/ }));
      await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
      await waitFor(() =>
        expect(api.createMarker).toHaveBeenCalledWith("c-1", "m-coast", expect.objectContaining({ audience: { kind: "party", party_id: "p-2" } })),
      );
    });

    it("has no switcher for one party", async () => {
      api.fetchParties.mockResolvedValue([{ id: "p-1", name: "The Lowmoor Irregulars", is_main: true }]);
      renderPage();
      await screen.findByRole("heading", { name: "On this map · 1" });
      expect(screen.queryByRole("group", { name: "Party" })).toBeNull();
    });
  });
});

describe("where the party is", () => {
  const HALL = { id: "k-hall", map_id: "m-town", x: 50, y: 60, kind: "place", label: "The Hall", line: null, lore_entry_id: null, child_map_id: null, created_by: "u-dana", audience: { kind: "table" } };

  it("is carried up to the marker that opens the map the party is on", async () => {
    world({ gm: false });
    markers({ "m-coast": [TOWN_MARKER], "m-town": [HALL] });
    api.fetchTrail.mockResolvedValue([{ id: "t-9", session_id: "s-13", days_on_road: null, marker_id: "k-hall", map_id: "m-town", x: 50, y: 60, place: "The Hall" }]);
    renderPage();
    await screen.findByRole("heading", { name: "On this map · 1" });
    expect(drawn.props.here).toEqual({ x: 300, y: 200, label: "The party is in Kettlebridge", exact: true, below: expect.objectContaining({ id: "m-town" }) });
  });

  it("is carried up through more than one level", async () => {
    world({ gm: false });
    const DEEP = { id: "m-deep", atlas_id: "a-1", parent_marker_id: "k-hall", name: "The Cellars", scale_label: null, width: 100, height: 100, tiles_status: "ready", has_image: true, audience: { kind: "table" } };
    api.fetchMaps.mockResolvedValue([COAST, TOWN, DEEP]);
    markers({ "m-coast": [TOWN_MARKER], "m-town": [HALL], "m-deep": [] });
    api.fetchTrail.mockResolvedValue([{ id: "t-9", session_id: "s-13", days_on_road: null, marker_id: null, map_id: "m-deep", x: 5, y: 5, place: null }]);
    renderPage();
    await screen.findByRole("heading", { name: "On this map · 1" });
    expect(drawn.props.here).toMatchObject({ x: 300, y: 200, label: "The party is in Kettlebridge" });
  });

  it("is not carried onto a map the party's map is not under", async () => {
    world({ gm: false });
    const OTHER = { id: "m-other", atlas_id: "a-1", parent_marker_id: null, name: "Elsewhere", scale_label: null, width: 100, height: 100, tiles_status: "ready", has_image: true, audience: { kind: "table" } };
    api.fetchMaps.mockResolvedValue([COAST, TOWN, OTHER]);
    markers({ "m-coast": [TOWN_MARKER], "m-town": [], "m-other": [] });
    api.fetchTrail.mockResolvedValue([{ id: "t-9", session_id: "s-13", days_on_road: null, marker_id: null, map_id: "m-other", x: 5, y: 5, place: null }]);
    renderPage();
    await screen.findByRole("heading", { name: "On this map · 1" });
    expect(drawn.props.here).toBeNull();
  });

  it("opens a small panel when the party's marker is chosen", async () => {
    world({ gm: false });
    renderPage();
    await screen.findByText("drawn the party");
    act(() => drawn.props.onSelect("here"));
    const panel = await screen.findByRole("group", { name: "The party" });
    expect(within(panel).getByText("The party is here")).toBeInTheDocument();
    expect(within(panel).getByText(/At Kettlebridge/)).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /Session 13/ })).toHaveAttribute("href", "/sessions/s-13");
    expect(within(panel).getByText(/3 days on the road/)).toBeInTheDocument();
  });

  it("draws the trail to the travel-link marker on each map it crosses (IS-078)", async () => {
    world({ gm: false });
    markers({ "m-coast": [TOWN_MARKER, GATE], "m-town": [STAIR] });
    api.fetchLinks.mockResolvedValue([
      {
        id: "l-1",
        note: null,
        audience: "table",
        ends: [
          { marker_id: "k-gate", label: "Gate", map_id: "m-coast", map_name: "The Amber Coast" },
          { marker_id: "k-stair", label: "Stair", map_id: "m-town", map_name: "Kettlebridge" },
        ],
      },
    ]);
    api.fetchTrail.mockResolvedValue([
      { id: "t-1", session_id: "s-13", days_on_road: null, marker_id: "k-town", map_id: "m-coast", x: 300, y: 200, place: "Kettlebridge" },
      { id: "t-2", session_id: null, days_on_road: 1, marker_id: null, map_id: "m-town", x: 90, y: 90, place: null },
    ]);
    renderPage();
    await waitFor(() => expect(drawn.props.trail.lines).toEqual([[[300, 200], [700, 100]]]));
    expect(screen.getByText(/through Gate/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "on Kettlebridge" })).toBeInTheDocument();
  });
});

describe("the filter", () => {
  it("is remembered for the campaign on this device", async () => {
    world({ gm: true });
    const first = renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Quests" }));
    expect(JSON.parse(localStorage.getItem("qb:map-filter:c-1"))).toEqual(["quest"]);
    first.unmount();
    renderPage();
    expect(await screen.findByRole("heading", { name: "On this map · 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Quests" })).toHaveAttribute("aria-pressed", "false");
  });

  it("starts with everything showing when the store is unreadable", async () => {
    world({ gm: true });
    localStorage.setItem("qb:map-filter:c-1", "{not json");
    renderPage();
    expect(await screen.findByRole("heading", { name: "On this map · 2" })).toBeInTheDocument();
  });
});

describe("the canvas's props", () => {
  it("gets an opensMap that stays the same function across renders, and knows which markers open a map", async () => {
    world({ gm: false });
    renderPage();
    await screen.findByRole("heading", { name: "On this map · 1" });
    const first = drawn.props.opensMap;
    expect(first("k-town")).toBe(true);
    expect(first("k-secret")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: /Kettlebridge/ }));
    await screen.findByRole("group", { name: "Kettlebridge" });
    expect(drawn.props.opensMap).toBe(first);
  });
});

it("a player is not told about a picture the map didn't take", async () => {
  world({ gm: false });
  api.fetchMaps.mockResolvedValue([{ ...COAST, tiles_status: "ready", tiles_failure_reason: "No." }, TOWN]);
  renderPage();
  expect(await screen.findByTestId("canvas")).toBeInTheDocument();
  expect(screen.queryByText("The new picture couldn’t be used")).toBeNull();
});

it("a new picture that was refused says so once read, and the map stays in tiles (#1702)", async () => {
  world({ gm: true });
  const reason = "That picture couldn't be read as an image. The map keeps the picture it had.";
  api.fetchMaps.mockResolvedValue([{ ...COAST, tiles_status: "ready", tiles_failure_reason: reason }, TOWN]);
  renderPage();
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("The new picture couldn’t be used")).toBeInTheDocument();
  expect(within(alert).getByText(reason)).toBeInTheDocument();
  expect(screen.queryByText(/It still shows, more slowly/)).toBeNull();
  api.updateMap.mockResolvedValue({ ...COAST });
  api.fetchMaps.mockResolvedValue([COAST, TOWN]);
  await userEvent.click(within(alert).getByRole("button", { name: "Dismiss" }));
  expect(api.updateMap).toHaveBeenCalledWith(expect.anything(), COAST.id, { picture_refusal_seen: true });
  await waitFor(() => expect(screen.queryByText("The new picture couldn’t be used")).toBeNull());
});

it("says a map's markers didn't load, rather than that it has none (#1725)", async () => {
  world({ gm: false });
  const read = api.fetchMarkers.getMockImplementation();
  api.fetchMarkers.mockRejectedValue(new Error("boom"));
  renderPage();
  expect(await screen.findByText(/The markers on .* didn’t load\./)).toBeInTheDocument();
  expect(screen.queryByText(/has no markers yet/)).toBeNull();
  api.fetchMarkers.mockImplementation(read);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("button", { name: /Kettlebridge/ })).toBeInTheDocument();
});
