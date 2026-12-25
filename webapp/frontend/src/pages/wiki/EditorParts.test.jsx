/**
 * EditorParts — where the keyboard goes when a control leaves the page with
 * the thing it acted on, and what is said out loud (#1723).
 */

import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LinkSuggestions, OwnerManager, PagePicture, RelationshipManager, RowsEditor } from "./EditorParts.jsx";

const api = vi.hoisted(() => ({
  createRelationship: vi.fn(),
  deleteLoreImage: vi.fn(),
  deleteRelationship: vi.fn(),
  replaceLoreOwners: vi.fn(),
  updateRelationship: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

beforeEach(() => {
  vi.clearAllMocks();
});

const button = (name) => screen.getByRole("button", { name });
const focused = (el) => waitFor(() => expect(el()).toHaveFocus());

describe("RowsEditor", () => {
  const COLUMNS = [
    { key: "label", label: "Name" },
    { key: "value", label: "Value", wide: true },
  ];
  function Facts({ blanks }) {
    const [rows, setRows] = useState([
      { id: "f1", label: "Works for", value: "The Tidewatch Company", audience: { kind: "table" } },
      { id: "f2", label: "Owes", value: "", audience: { kind: "table" } },
    ]);
    return (
      <RowsEditor title="Facts" noun="fact" empty="No facts yet." rows={rows} onChange={setRows} columns={COLUMNS} roster={{ gms: [], people: [] }} isGm blanks={blanks} />
    );
  }

  it("moves to the next row’s Remove, then to Add when none is left", async () => {
    render(<Facts />);
    await userEvent.click(button("Remove this fact: Works for"));
    await focused(() => button("Remove this fact: Owes"));
    await userEvent.click(button("Remove this fact: Owes"));
    await focused(() => button("Add a fact"));
  });

  it("ties what a blank box needs to that box and no other", () => {
    render(<Facts blanks={[{ noun: "fact", row: "f2", col: "value", words: "This fact needs a value." }]} />);
    const [first, second] = screen.getAllByRole("textbox", { name: "Value" });
    expect(second).toBeInvalid();
    expect(second).toHaveAccessibleDescription("This fact needs a value.");
    expect(first).toBeValid();
    expect(screen.getAllByRole("textbox", { name: "Name" })[1]).toBeValid();
  });
});

describe("LinkSuggestions", () => {
  const ENTRIES = [
    { id: "a", title: "Kettlebridge", entry_type: "settlement", aliases: [] },
    { id: "b", title: "Odile Marsh", entry_type: "npc", aliases: [] },
  ];
  function Links() {
    const [text, setText] = useState("Odile Marsh lives in Kettlebridge.");
    return <LinkSuggestions text={text} entries={ENTRIES} entryId="x" onChange={setText} />;
  }

  it("says what was linked, with the keyboard on the button that looks again", async () => {
    render(<Links />);
    await userEvent.click(button("Look for links"));
    await userEvent.click(screen.getAllByRole("button", { name: "Link it" })[0]);
    expect(screen.getByRole("status")).toHaveTextContent(/^Linked “(Odile Marsh|Kettlebridge)”\.$/);
    await focused(() => button("Look for links"));
  });

  it("says how many Link all put in", async () => {
    render(<Links />);
    await userEvent.click(button("Look for links"));
    await userEvent.click(button("Link all 2"));
    expect(screen.getByRole("status")).toHaveTextContent("Linked 2 names.");
    await focused(() => button("Look for links"));
  });

  it("moves on through Not this one", async () => {
    render(<Links />);
    await userEvent.click(button("Look for links"));
    await userEvent.click(screen.getAllByRole("button", { name: "Not this one" })[0]);
    await focused(() => button("Not this one"));
    await userEvent.click(button("Not this one"));
    await focused(() => button("Look again"));
  });
});

describe("PagePicture", () => {
  function Pic({ mayAdd }) {
    const [url, setUrl] = useState("/media/odile.png");
    return <PagePicture campaignId="c1" entry={{ id: "e1", title: "Odile Marsh", image_url: url }} mayAdd={mayAdd} onChanged={setUrl} />;
  }

  it("goes to choosing another once the picture is gone", async () => {
    api.deleteLoreImage.mockResolvedValue({ image_url: null });
    render(<Pic mayAdd />);
    await userEvent.click(button("Remove it"));
    await focused(() => screen.getByLabelText("Choose a picture"));
  });

  it("goes to the words saying it is gone where only the GMs add pictures", async () => {
    api.deleteLoreImage.mockResolvedValue({ image_url: null });
    render(<Pic mayAdd={false} />);
    await userEvent.click(button("Remove it"));
    await focused(() => screen.getByText("No picture yet."));
  });
});

describe("OwnerManager", () => {
  const MEMBERS = [
    { user_id: "p", role: "player", display_name: "Priya" },
    { user_id: "t", role: "player", display_name: "Tomás" },
  ];
  function Owners() {
    const [owners, setOwners] = useState([
      { user_id: "p", display_name: "Priya", owner_role: "primary" },
      { user_id: "t", display_name: "Tomás", owner_role: "secondary" },
    ]);
    return <OwnerManager campaignId="c1" entryId="e1" members={MEMBERS} owners={owners} onSaved={setOwners} />;
  }

  it("moves to the next Remove, then to Add a player", async () => {
    api.replaceLoreOwners.mockImplementation((c, e, next) =>
      Promise.resolve(next.map((o) => ({ ...o, display_name: MEMBERS.find((m) => m.user_id === o.user_id).display_name }))),
    );
    render(<Owners />);
    await userEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Remove" })).toHaveLength(1));
    await focused(() => button("Remove"));
    await userEvent.click(button("Remove"));
    await focused(() => screen.getByRole("combobox", { name: "Add a player" }));
  });
});

describe("RelationshipManager", () => {
  const rel = (id, to, title) => ({ id, from_entry_id: "e1", to_entry_id: to, to_entry_title: title, relation_label: "member of", inverse_label: "has member" });
  function Rels() {
    const [rels, setRels] = useState([rel("r1", "a", "The Tidewatch Company"), rel("r2", "b", "The Assay Office")]);
    return (
      <RelationshipManager
        campaignId="c1"
        entryId="e1"
        relationships={rels}
        entries={[
          { id: "a", title: "The Tidewatch Company" },
          { id: "b", title: "The Assay Office" },
        ]}
        onChanged={async () => {
          const gone = api.deleteRelationship.mock.calls.map((c) => c[1]);
          setRels((now) => now.filter((r) => !gone.includes(r.id)));
        }}
      />
    );
  }

  it("goes back to the button that opened the form", async () => {
    api.updateRelationship.mockResolvedValue({});
    render(<Rels />);
    await userEvent.click(button("Add one"));
    await userEvent.click(button("Cancel"));
    await focused(() => button("Add one"));
    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[1]);
    await userEvent.click(button("Save"));
    await waitFor(() => expect(api.updateRelationship).toHaveBeenCalledWith("c1", "r2", expect.anything()));
    await focused(() => screen.getAllByRole("button", { name: "Edit" })[1]);
  });

  it("moves to the next Delete, then to Add one", async () => {
    api.deleteRelationship.mockResolvedValue(undefined);
    render(<Rels />);
    await userEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    expect(screen.getByText(/member of The Tidewatch Company” goes for good/)).toBeInTheDocument();
    expect(api.deleteRelationship).not.toHaveBeenCalled();
    await userEvent.click(button("Delete it"));
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Delete" })).toHaveLength(1));
    await focused(() => button("Delete"));
    await userEvent.click(button("Delete"));
    await userEvent.click(button("Delete it"));
    await focused(() => button("Add one"));
  });
});
