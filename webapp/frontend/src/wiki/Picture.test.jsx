// A picture in member text is drawn only from the app's own uploads (#1138,
// D297): an outside address is a link to it, and no <img> is made for it.

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import EditorPane from "../pages/wiki/EditorPane.jsx";
import { PagePicture } from "../pages/wiki/EditorParts.jsx";
import * as campaignsApi from "../api/campaigns.js";
import { Picture } from "./Picture.jsx";
import { WikiText } from "./WikiText.jsx";

vi.mock("../api/campaigns.js", async (orig) => ({ ...(await orig()), uploadLoreAttachment: vi.fn() }));

const OWN = "/api/campaigns/c-1/files/f-1";

describe("WikiText · pictures", () => {
  it("draws an uploaded picture as an img", () => {
    const { container } = render(<WikiText text={`![A wren](${OWN})`} />);
    const img = container.querySelector("img");
    expect(img).toHaveAttribute("src", OWN);
    expect(img).toHaveAttribute("alt", "A wren");
  });

  it("draws an outside picture as a link with its alt text, and no img", () => {
    const { container } = render(<WikiText text="![A wren](https://example.invalid/p.png)" />);
    expect(container.querySelector("img")).toBeNull();
    const a = screen.getByRole("link", { name: "A wren" });
    expect(a).toHaveAttribute("href", "https://example.invalid/p.png");
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("names the link by its address when there is no alt text", () => {
    const { container } = render(<WikiText text="![](http://example.invalid/p.png)" />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "http://example.invalid/p.png" })).toBeInTheDocument();
  });

  it("makes no img for a path of ours that is not a picture, or for data:", () => {
    const { container } = render(
      <WikiText text={"![x](/api/auth/logout) ![y](data:image/png;base64,AAAA) ![z](//example.invalid/p.png)"} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector('a[href*="logout"]')).toBeNull();
    expect(container.textContent).toContain("![x](/api/auth/logout)");
  });
});

describe("Picture · a page's stored picture", () => {
  it("draws an img for its own route", () => {
    const { container } = render(<Picture src="/api/campaigns/c-1/lore/e-1/image?v=2" alt="Odile" />);
    expect(container.querySelector("img")).toHaveAttribute("src", "/api/campaigns/c-1/lore/e-1/image?v=2");
  });

  it("draws a link for an outside address and nothing for anything else", () => {
    const { container, rerender } = render(<Picture src="https://example.invalid/p.png" alt="Odile" />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Odile" })).toHaveAttribute("href", "https://example.invalid/p.png");
    rerender(<Picture src="javascript:alert(1)" alt="Odile" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("is what the editor's picture panel draws", () => {
    const entry = { id: "e-1", title: "Odile", image_url: "https://example.invalid/p.png" };
    const { container } = render(<PagePicture campaignId="c-1" entry={entry} isGm={false} onChanged={() => {}} />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Odile" })).toBeInTheDocument();
  });
});

const PANE = {
  onChange: () => {},
  campaignId: "c-1",
  entryId: "e-1",
  entries: [],
  roster: [],
  isGm: true,
  phone: false,
  heading: "Odile",
};

describe("The page editor · preview and the picture button", () => {
  it("previews an outside picture as a link and an uploaded one as an img", () => {
    const text = `![out](https://example.invalid/p.png) ![in](${OWN})`;
    const { container } = render(
      <MemoryRouter>
        <EditorPane {...PANE} value={text} />
      </MemoryRouter>,
    );
    const preview = container.querySelector(".wtx");
    expect(preview.querySelectorAll("img")).toHaveLength(1);
    expect(preview.querySelector("img")).toHaveAttribute("src", OWN);
    expect(screen.getByRole("link", { name: "out" })).toBeInTheDocument();
  });

  it("the picture button inserts an upload, not a web address", async () => {
    const onChange = vi.fn();
    campaignsApi.uploadLoreAttachment.mockResolvedValue({ id: "f-9" });
    render(
      <MemoryRouter>
        <EditorPane {...PANE} value="" onChange={onChange} />
      </MemoryRouter>,
    );
    const file = new File(["x"], "wren.png", { type: "image/png" });
    fireEvent.change(screen.getByTestId("ed-picture-input"), { target: { files: [file] } });
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("![wren](/api/campaigns/c-1/files/f-9)"));
  });
});
