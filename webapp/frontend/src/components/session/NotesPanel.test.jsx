/**
 * A session's notes (SESS-7; D97, D106; #730). The API is mocked with the
 * shapes the notes contract gives the server (`GET …/notes` → `{ mine, table,
 * gm?, players? }`; a 409 carries `current`).
 *
 * The fiction is the prototype's: Dana Whitlock runs the table; Priya
 * Raghunathan and Marcus play.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import NotesPanel from "./NotesPanel.jsx";
import * as sessionsApi from "../../api/sessions.js";
import { ApiError } from "../../api/client.js";
import { HOSTILE, expectInert } from "../../wiki/inert.js";

vi.mock("../../api/sessions.js", () => ({
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
}));

const MEMBERS = [
  { user_id: "u-dana", display_name: "Dana Whitlock", pronouns: "she/her", role: "gm" },
  { user_id: "u-priya", display_name: "Priya Raghunathan", pronouns: "she/her", role: "player" },
  { user_id: "u-marcus", display_name: "Marcus", pronouns: "he/him", role: "player" },
];

const note = (content, o = {}) => ({
  content,
  updated_at: "2026-09-21T18:00:00Z",
  updated_by: null,
  ...o,
});

const PLAYER_NOTES = {
  mine: note("Ask Dana about the split-key mark."),
  table: note("Ledger found under a stone at the tideline.", {
    updated_by: { id: "u-marcus", name: "Marcus" },
  }),
};

const GM_NOTES = {
  mine: note(""),
  table: note("Ledger found under a stone at the tideline.", {
    updated_by: { id: "u-marcus", name: "Marcus" },
  }),
  gm: note("They have not worked out that the ninety miles is the point."),
  players: [
    { user: { id: "u-priya", name: "Priya Raghunathan" }, content: "Two doses of antidote left.", updated_at: "2026-09-21T18:00:00Z" },
    { user: { id: "u-marcus", name: "Marcus" }, content: "", updated_at: null },
  ],
};

function renderAs(me, { isGm = false } = {}) {
  return render(
    <NotesPanel
      sessionId="s-14"
      isGm={isGm}
      me={me}
      members={MEMBERS}
      placeholder="Anything to remember before Monday"
    />,
  );
}

const box = () => screen.getByRole("textbox");

beforeEach(() => {
  sessionsApi.fetchSessionNotes.mockReset();
  sessionsApi.saveSessionNote.mockReset();
});

describe("a player", () => {
  beforeEach(() => sessionsApi.fetchSessionNotes.mockResolvedValue(PLAYER_NOTES));

  it("writes for just them and the GM, or for the table — never for GMs only", async () => {
    renderAs("u-priya");
    const picker = await screen.findByRole("radiogroup", { name: "Who can read this note" });
    const options = within(picker).getAllByRole("radio").map((r) => r.textContent);
    expect(options).toEqual(["Just you and the GM", "Everyone at the table"]);
    expect(within(picker).queryByText("GMs only")).not.toBeInTheDocument();
  });

  it("keeps what is typed while a save is on its way, still to be saved (#1732)", async () => {
    let answer;
    sessionsApi.saveSessionNote.mockImplementation(
      (_s, _a, text) => new Promise((resolve) => (answer = () => resolve(note(text)))),
    );
    renderAs("u-priya");
    await waitFor(() => expect(box()).toHaveValue("Ask Dana about the split-key mark."));
    await userEvent.type(box(), " One.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.type(box(), " Two.");
    await act(async () => answer());
    expect(box()).toHaveValue("Ask Dana about the split-key mark. One. Two.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(sessionsApi.saveSessionNote.mock.calls.at(-1)[2]).toBe(
      "Ask Dana about the split-key mark. One. Two.",
    );
  });

  it("says in words who reads the note, never naming the GM (T10(b))", async () => {
    renderAs("u-priya");
    await waitFor(() => expect(box()).toHaveValue("Ask Dana about the split-key mark."));
    expect(screen.getByText("You and the GM can read this. Nobody else at the table can.")).toBeInTheDocument();
    expect(box()).toHaveAttribute("placeholder", "Anything to remember before Monday");
  });

  it("says “the GMs” with two GMs, still never a name", async () => {
    render(
      <NotesPanel
        sessionId="s-14"
        isGm={false}
        me="u-priya"
        members={[...MEMBERS, { user_id: "u-tomas", display_name: "Tomás Ferreira", role: "gm" }]}
        placeholder="Anything to remember before Monday"
      />,
    );
    await waitFor(() => expect(box()).toHaveValue("Ask Dana about the split-key mark."));
    expect(screen.getByText("You and the GMs can read this. Nobody else at the table can.")).toBeInTheDocument();
  });

  it("shows the table note with who changed it last and when", async () => {
    renderAs("u-priya");
    await screen.findByRole("radiogroup", { name: "Who can read this note" });
    await userEvent.click(screen.getByRole("radio", { name: "Everyone at the table" }));

    expect(box()).toHaveValue("Ledger found under a stone at the tideline.");
    expect(screen.getByText("Everyone in the campaign can read this, and change it.")).toBeInTheDocument();
    expect(screen.getByText(/^Last changed by Marcus on /)).toBeInTheDocument();
  });

  it("saves the note it is on, against the version it loaded", async () => {
    sessionsApi.saveSessionNote.mockResolvedValue(
      note("Ledger, and the wren.", { updated_by: { id: "u-priya", name: "Priya Raghunathan" } }),
    );
    renderAs("u-priya");
    await screen.findByRole("radiogroup", { name: "Who can read this note" });
    await userEvent.click(screen.getByRole("radio", { name: "Everyone at the table" }));
    await userEvent.clear(box());
    await userEvent.type(box(), "Ledger, and the wren.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(sessionsApi.saveSessionNote).toHaveBeenCalledWith(
        "s-14",
        "table",
        "Ledger, and the wren.",
        "2026-09-21T18:00:00Z",
      ),
    );
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument(),
    );
  });

  it("keeps what was typed when someone else saved first, and shows theirs only on request", async () => {
    const theirs = note("Marcus's version of the ledger note.", {
      updated_at: "2026-09-22T09:00:00Z",
      updated_by: { id: "u-marcus", name: "Marcus" },
    });
    sessionsApi.saveSessionNote.mockRejectedValue(
      new ApiError("The note changed", 409, { detail: "The note changed", current: theirs }),
    );
    renderAs("u-priya");
    await screen.findByRole("radiogroup", { name: "Who can read this note" });
    await userEvent.click(screen.getByRole("radio", { name: "Everyone at the table" }));
    await userEvent.clear(box());
    await userEvent.type(box(), "My own words.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Marcus saved this note while you were writing");
    // His, from Marcus's own pronouns.
    expect(alert).toHaveTextContent(
      "What you’ve typed is still here and hasn’t been sent. Read his version first, then decide. Loading it replaces what’s in the box.",
    );
    expect(box()).toHaveValue("My own words.");

    await userEvent.click(within(alert).getByRole("button", { name: "Show me his" }));
    expect(box()).toHaveValue("Marcus's version of the ledger note.");
    expect(screen.queryByText(/saved this note while you were writing/)).not.toBeInTheDocument();
  });

  it("does not offer the players' own notes", async () => {
    renderAs("u-priya");
    await screen.findByRole("radiogroup", { name: "Who can read this note" });
    expect(screen.queryByText("Players’ own notes")).not.toBeInTheDocument();
  });
});

describe("a GM", () => {
  beforeEach(() => sessionsApi.fetchSessionNotes.mockResolvedValue(GM_NOTES));

  it("writes for GMs only or the table, and has no private note", async () => {
    renderAs("u-dana", { isGm: true });
    const picker = await screen.findByRole("radiogroup", { name: "Who can read this note" });
    const options = within(picker).getAllByRole("radio").map((r) => r.textContent);
    expect(options).toEqual(["GMs only", "Everyone at the table"]);
    expect(box()).toHaveValue("They have not worked out that the ninety miles is the point.");
    expect(screen.getByText("Yours, and any other GM of this campaign.")).toBeInTheDocument();
  });

  it("reads wiki links in a player's own note as their words (#1135)", async () => {
    sessionsApi.fetchSessionNotes.mockResolvedValue({
      ...GM_NOTES,
      players: [
        {
          user: { id: "u-priya", name: "Priya Raghunathan" },
          content: "Met [[Odile Marsh|the surveyor]] under [[The sea wall|the sea wall]].",
          updated_at: "2026-09-21T18:00:00Z",
        },
      ],
    });
    renderAs("u-dana", { isGm: true });
    const fold = (await screen.findByText("Players’ own notes")).closest("details");
    expect(within(fold).getByText("Met the surveyor under the sea wall.")).toBeInTheDocument();
    expect(fold).not.toHaveTextContent("[[");
  });

  it("links a name the server resolved in a player's own note (D296)", async () => {
    sessionsApi.fetchSessionNotes.mockResolvedValue({
      ...GM_NOTES,
      players: [
        {
          user: { id: "u-priya", name: "Priya Raghunathan" },
          content: "Under [[The sea wall|the sea wall]] by [[Elsewhere|a place]].",
          updated_at: "2026-09-21T18:00:00Z",
        },
      ],
      links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }],
    });
    renderAs("u-dana", { isGm: true });
    const fold = (await screen.findByText("Players’ own notes")).closest("details");
    expect(within(fold).getByRole("link", { name: "the sea wall" })).toHaveAttribute(
      "href",
      "/campaigns/7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22/wiki/5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11",
    );
    expect(within(fold).queryByRole("link", { name: "a place" })).not.toBeInTheDocument();
    expect(fold).not.toHaveTextContent("[[");
  });

  it("draws nothing a player typed in a note as an image or a link (D296)", async () => {
    sessionsApi.fetchSessionNotes.mockResolvedValue({
      ...GM_NOTES,
      players: [{ user: { id: "u-priya", name: "Priya Raghunathan" }, content: HOSTILE, updated_at: "2026-09-21T18:00:00Z" }],
      links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }],
    });
    renderAs("u-dana", { isGm: true });
    const fold = (await screen.findByText("Players’ own notes")).closest("details");
    await within(fold).findByRole("link", { name: "the wall" });
    expectInert(fold);
  });

  it("reads each player's own note under their name (D97, D106)", async () => {
    renderAs("u-dana", { isGm: true });
    const fold = (await screen.findByText("Players’ own notes")).closest("details");
    expect(within(fold).getByText("Priya Raghunathan")).toBeInTheDocument();
    expect(within(fold).getByText("Two doses of antidote left.")).toBeInTheDocument();
    // Read-only: there is nothing in the fold to type into.
    expect(within(fold).queryByRole("textbox")).not.toBeInTheDocument();
    // A player who has written nothing is not listed as an empty note.
    expect(within(fold).queryByText("Marcus")).not.toBeInTheDocument();
  });
});

it("says the notes wouldn’t load, and tries again", async () => {
  sessionsApi.fetchSessionNotes
    .mockRejectedValueOnce(new ApiError("Server error", 500))
    .mockResolvedValue(PLAYER_NOTES);
  renderAs("u-priya");

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("The notes wouldn’t load");
  await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(box()).toHaveValue("Ask Dana about the split-key mark."));
});
