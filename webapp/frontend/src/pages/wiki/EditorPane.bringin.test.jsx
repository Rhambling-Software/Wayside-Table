/**
 * "Bring it in" in the editor (#1181): an outside picture in the text is offered
 * for bringing in, the text is rewritten to the stored address on success, the
 * server's plain reason is shown on a refusal, and nothing is offered where the
 * server would refuse (a suggester, "GMs only", a page not yet made).
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import EditorPane from "./EditorPane.jsx";
import { PagePicture } from "./EditorParts.jsx";
import * as api from "../../api/campaigns.js";

vi.mock("../../api/campaigns.js", async (orig) => ({
  ...(await orig()),
  bringPictureIn: vi.fn(),
  uploadLoreAttachment: vi.fn(),
}));

const PANE = {
  campaignId: "c-1",
  entryId: "e-1",
  entries: [],
  roster: [],
  isGm: true,
  phone: false,
  heading: "Odile",
};

const WREN = "https://example.com/art/wren.png";

function Harness({ initial, onText, ...props }) {
  const [text, setText] = useState(initial);
  return (
    <MemoryRouter>
      <EditorPane
        {...PANE}
        {...props}
        value={text}
        onChange={(t) => {
          setText(t);
          onText?.(t);
        }}
      />
    </MemoryRouter>
  );
}

const source = () => screen.getByRole("textbox", { name: "Page source (Markdown)" });

beforeEach(() => vi.clearAllMocks());

describe("Bring it in", () => {
  it("offers an outside picture, brings it in, and rewrites the text to the stored address", async () => {
    api.bringPictureIn.mockResolvedValue({ id: "f-7", url: "/api/campaigns/c-1/files/f-7" });
    render(<Harness initial={`Intro\n\n![a wren](${WREN})\n`} canBringIn />);
    const group = screen.getByRole("group", { name: "Pictures on other sites" });
    expect(within(group).getByText("A picture here is on another site.")).toBeInTheDocument();
    expect(within(group).getByText("Bringing a picture in copies it to this server.")).toBeInTheDocument();

    await userEvent.click(within(group).getByRole("button", { name: "Bring in wren.png · example.com" }));
    await waitFor(() => expect(api.bringPictureIn).toHaveBeenCalledWith("c-1", "e-1", WREN));
    await waitFor(() => expect(source()).toHaveValue("Intro\n\n![a wren](/api/campaigns/c-1/files/f-7)\n"));
    expect(screen.queryByRole("group", { name: "Pictures on other sites" })).not.toBeInTheDocument();
  });

  it("finds a bare picture address on its own line and writes a picture in its place", async () => {
    api.bringPictureIn.mockResolvedValue({ id: "f-8", url: "/api/campaigns/c-1/files/f-8" });
    render(<Harness initial={`Map:\n${WREN}\n`} canBringIn />);
    await userEvent.click(screen.getByRole("button", { name: /Bring in wren\.png/ }));
    await waitFor(() => expect(source()).toHaveValue("Map:\n![](/api/campaigns/c-1/files/f-8)\n"));
  });

  it("says the server's plain reason when the fetch is refused, and leaves the text alone", async () => {
    api.bringPictureIn.mockRejectedValue(Object.assign(new Error("That site would not give the picture."), { status: 422 }));
    render(<Harness initial={`![a wren](${WREN})`} canBringIn />);
    await userEvent.click(screen.getByRole("button", { name: /Bring in wren\.png/ }));
    expect(await screen.findByText("That site would not give the picture.")).toBeInTheDocument();
    expect(source()).toHaveValue(`![a wren](${WREN})`);
    // Still offered, so it can be tried again.
    expect(screen.getByRole("button", { name: /Bring in wren\.png/ })).toBeEnabled();
  });

  it("says so when too many pictures were brought in just now (429)", async () => {
    api.bringPictureIn.mockRejectedValue(Object.assign(new Error("Too many pictures. Try again in 5 minutes."), { status: 429 }));
    render(<Harness initial={`![a](${WREN})`} canBringIn />);
    await userEvent.click(screen.getByRole("button", { name: /Bring in wren\.png/ }));
    expect(await screen.findByText("Too many pictures. Try again in 5 minutes.")).toBeInTheDocument();
  });

  it("brings several in one after another, with one button for all", async () => {
    api.bringPictureIn.mockImplementation(async (_c, _e, url) => ({ id: url.slice(-5), url: `/api/campaigns/c-1/files/${url.slice(-5)}` }));
    render(<Harness initial={"![a](https://a.example/1.png)\n\n![b](https://b.example/2.png)"} canBringIn />);
    expect(screen.getByText("2 pictures here are on other sites.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Bring them all in" }));
    await waitFor(() =>
      expect(source()).toHaveValue("![a](/api/campaigns/c-1/files/1.png)\n\n![b](/api/campaigns/c-1/files/2.png)"),
    );
    expect(api.bringPictureIn).toHaveBeenCalledTimes(2);
  });

  it("offers nothing where it would be refused", () => {
    render(<Harness initial={`![a wren](${WREN})`} canBringIn={false} />);
    expect(screen.queryByRole("group", { name: "Pictures on other sites" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Bring/ })).not.toBeInTheDocument();
  });

  it("brings a picture in from the picture button, by its address, at the caret", async () => {
    api.bringPictureIn.mockResolvedValue({ id: "f-3", url: "/api/campaigns/c-1/files/f-3" });
    render(<Harness initial="" canBringIn />);
    const button = screen.getByRole("button", { name: "Add a picture · or paste one" });
    await userEvent.click(button);
    const panel = screen.getByRole("dialog", { name: "Add a picture" });
    expect(within(panel).getByRole("button", { name: "Choose a file" })).toHaveFocus();
    await userEvent.type(within(panel).getByLabelText("Or a web address"), WREN);
    await userEvent.click(within(panel).getByRole("button", { name: "Bring it in" }));
    await waitFor(() => expect(source()).toHaveValue("![](/api/campaigns/c-1/files/f-3)"));
    expect(screen.queryByRole("dialog", { name: "Add a picture" })).not.toBeInTheDocument();
  });

  it("refuses an address that is not https without asking the server, and Escape returns to the button", async () => {
    render(<Harness initial="" canBringIn />);
    const button = screen.getByRole("button", { name: "Add a picture · or paste one" });
    await userEvent.click(button);
    await userEvent.type(screen.getByLabelText("Or a web address"), "http://example.com/a.png");
    await userEvent.click(screen.getByRole("button", { name: "Bring it in" }));
    expect(await screen.findByText("Only addresses that start with https:// can be brought in.")).toBeInTheDocument();
    expect(api.bringPictureIn).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Add a picture" })).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });
});

describe("Who can add pictures and files, in the editor", () => {
  it("takes the picture button away where only the GMs add pictures", () => {
    render(<Harness initial="" mayAddPictures={false} />);
    expect(screen.queryByRole("button", { name: "Add a picture · or paste one" })).not.toBeInTheDocument();
    // The rest of the toolbar stays.
    expect(screen.getByRole("button", { name: "Bold · Ctrl+B" })).toBeInTheDocument();
  });

  it("keeps the picture button where anyone who can edit may add one", () => {
    render(<Harness initial="" />);
    expect(screen.getByRole("button", { name: "Add a picture · or paste one" })).toBeInTheDocument();
  });

  it("does not upload a pasted picture where only the GMs add them, and says why", async () => {
    const onUploadState = vi.fn();
    render(<Harness initial="" mayAddPictures={false} onUploadState={onUploadState} />);
    const file = new File(["x"], "wren.png", { type: "image/png" });
    const paste = new Event("paste", { bubbles: true, cancelable: true });
    paste.clipboardData = { items: [{ kind: "file", type: "image/png", getAsFile: () => file }], getData: () => "" };
    source().dispatchEvent(paste);
    await waitFor(() =>
      expect(onUploadState).toHaveBeenCalledWith(
        expect.objectContaining({ state: "failed", message: "Only the GMs of this campaign can add pictures and files." }),
      ),
    );
    expect(api.uploadLoreAttachment).not.toHaveBeenCalled();
  });

  it("hides choosing a page's own picture where only the GMs add them, but not taking it away", () => {
    const entry = { id: "e-1", title: "Odile", image_url: "/api/campaigns/c-1/files/f-1" };
    render(<PagePicture campaignId="c-1" entry={entry} isGm={false} mayAdd={false} onChanged={() => {}} />);
    expect(screen.queryByText("Change it")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove it" })).toBeInTheDocument();
  });
});

describe("A picture that arrives after more was typed (#1716)", () => {
  const file = () => new File(["x"], "wren.png", { type: "image/png" });
  const pasteAt = (box, start, end = start) => {
    box.focus();
    box.setSelectionRange(start, end);
    fireEvent.paste(box, { clipboardData: { items: [{ kind: "file", type: "image/png", getAsFile: file }], getData: () => "" } });
  };
  const slowUpload = () => {
    let land;
    api.uploadLoreAttachment.mockImplementation(() => new Promise((resolve) => (land = resolve)));
    return () => act(async () => land({ id: "f-1" }));
  };
  const MD = "![wren](/api/campaigns/c-1/files/f-1)";

  it("keeps what was typed before it and after it", async () => {
    const land = slowUpload();
    render(<Harness initial="One. Two." />);
    pasteAt(source(), 5);
    await waitFor(() => expect(api.uploadLoreAttachment).toHaveBeenCalled());
    fireEvent.change(source(), { target: { value: "One. Two. Three." } });
    await land();
    expect(source()).toHaveValue(`One. ${MD}Two. Three.`);
  });

  it("goes where it was pasted when the text before it grew, and the caret stays with the typing", async () => {
    const land = slowUpload();
    render(<Harness initial="One. Two." />);
    pasteAt(source(), 5);
    fireEvent.change(source(), { target: { value: "Now, One. Two." } });
    source().setSelectionRange(4, 4);
    await land();
    expect(source()).toHaveValue(`Now, One. ${MD}Two.`);
    expect(source().selectionStart).toBe(4);
  });

  it("does not replace words typed over the ones that were selected", async () => {
    const land = slowUpload();
    render(<Harness initial="One. Two." />);
    pasteAt(source(), 5, 8);
    fireEvent.change(source(), { target: { value: "One. Twenty." } });
    await land();
    expect(source()).toHaveValue(`One. ${MD}Twenty.`);
  });

  it("replaces the selected words when nothing changed", async () => {
    const land = slowUpload();
    render(<Harness initial="One. Two." />);
    pasteAt(source(), 5, 8);
    await land();
    expect(source()).toHaveValue(`One. ${MD}.`);
  });
});
