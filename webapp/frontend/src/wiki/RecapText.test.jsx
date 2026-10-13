/**
 * Wiki links in a recap, a note or a fact are real links inside the app, for
 * the targets the server says this reader may open, and the plain words for
 * every other (D296, #1135). Unresolved is indistinguishable from ordinary
 * text: no anchor, no attribute, no styling.
 */

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import PreviouslyOn from "../components/session/PreviouslyOn.jsx";
import { ColdOpen } from "../pages/table/ColdOpen.jsx";
import * as shelfApi from "../api/shelf.js";
import { RecapText, recapResolver } from "./RecapText.jsx";
import { HOSTILE, expectInert } from "./inert.js";
import { parseInline } from "./wikiText.js";

vi.mock("../api/shelf.js", () => ({ fetchShelfColdOpen: vi.fn() }));

const routed = (href) => ({ href, onClick: (e) => e.preventDefault() });
const WALL = { target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" };
const RECAP = "Under [[The sea wall|the sea wall]] by [[The Hidden Place|a place]] and [[Nowhere]].";

function expectLinkedOnlyTheWall(container) {
  const wall = screen.getByRole("link", { name: "the sea wall" });
  expect(wall).toHaveAttribute("href", "/campaigns/7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22/wiki/5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11");
  // Everything else is words: one anchor, and the unresolved names' labels are
  // plain text carrying nothing.
  expect(container.querySelectorAll("a.wtx-link")).toHaveLength(1);
  expect(container.textContent).toContain("a place");
  expect(container.textContent).toContain("Nowhere");
  expect(container.textContent).not.toContain("[[");
  expect(screen.queryByRole("link", { name: "a place" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Nowhere" })).not.toBeInTheDocument();
}

describe("parseInline · the allow-list mode", () => {
  it("returns every atom outside the list as the characters typed, and reads no emphasis", () => {
    const text = "**b** `c` ![x](https://evil.example/p.png) [a](https://evil.example) [^1] ![[f.png]] [[T|t]]";
    const toks = parseInline(text, { only: ["link"] });
    expect(toks.map((t) => t.type)).toEqual(["text", "link", "text", "link"]);
    expect(toks[0].value).toBe("**b** `c` ![x](https://evil.example/p.png) [a](https://evil.example) [^1] ");
    expect(toks[1]).toMatchObject({ embed: true });
    expect(toks[3]).toMatchObject({ embed: false, title: "T", display: "t" });
  });

  it("produces nothing at all when nothing is allowed", () => {
    const toks = parseInline("[[T|t]] ![x](https://evil.example/p.png)", { only: [] });
    expect(toks).toEqual([{ type: "text", value: "[[T|t]] ![x](https://evil.example/p.png)" }]);
  });

  it("is not the default: the article still reads pictures and web links, an outside picture as a link", () => {
    expect(parseInline("![x](/api/campaigns/c-1/files/f-1)")[0].type).toBe("image");
    expect(parseInline("![x](https://example.org/p.png)")[0].type).toBe("outsideImage");
  });
});

describe("RecapText · text any member can type", () => {
  it("draws no image and no anchor but the resolved wiki link", () => {
    const { container } = render(
      <p>
        <RecapText text={HOSTILE} links={[WALL]} />
      </p>,
    );
    expect(screen.getByRole("link", { name: "the wall" })).toBeInTheDocument();
    expectInert(container);
  });

  it("will not build an address from anything but two ids", () => {
    const resolve = recapResolver([{ target: "T", id: "../../api/auth/logout", campaign_id: WALL.campaign_id }]);
    expect(resolve("T")).toBeNull();
  });
});

describe("RecapText", () => {
  it("draws a resolved target as a link and the rest as bare words", () => {
    const { container } = render(
      <p>
        <RecapText text={RECAP} links={[WALL]} />
      </p>,
    );
    expectLinkedOnlyTheWall(container);
    const spans = container.querySelector("p").innerHTML;
    expect(spans).toContain("a place");
    expect(spans).not.toMatch(/title=|data-|wtx-link--wanted/);
  });

  it("matches names the way the wiki does and keeps a section anchor", () => {
    const resolve = recapResolver([WALL]);
    expect(resolve("  the SEA   wall ", "History")).toEqual({
      kind: "page",
      href: "/campaigns/7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22/wiki/5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11#history",
    });
    expect(resolve("The Hidden Place")).toBeNull();
  });

  it("draws everything as words when the server sent no links", () => {
    const { container } = render(
      <p>
        <RecapText text={RECAP} />
      </p>,
    );
    expect(container.querySelectorAll("a")).toHaveLength(0);
    expect(container.textContent).toBe("Under the sea wall by a place and Nowhere.");
  });

  it("draws an embed as nothing, an escape as typed, and never a ::: line", () => {
    const { container } = render(
      <p>
        <RecapText text={"A ![[map.png]] B \\[[x]]\n:::gm\nC"} />
      </p>,
    );
    expect(container.textContent).toBe("A B [[x]]\nC");
  });

  it("survives private-use characters beside a link", () => {
    const { container } = render(
      <p>
        <RecapText text={"\ue000 [[The sea wall|wall]] \uf8ff"} links={[WALL]} />
      </p>,
    );
    expect(screen.getByRole("link", { name: "wall" })).toBeInTheDocument();
    expect(container.textContent).toBe("\ue000 wall \uf8ff");
  });
});

const COLD = (links) => ({
  previously_on: {
    session_id: "s-13",
    number: 13,
    title: "The Drowned Halls",
    summary: RECAP,
    truncated: false,
    closing_paragraphs: [RECAP],
    links,
  },
  open_loops: [],
  carried_count: 0,
});

describe("Previously on", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it("links a resolved target on This week", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD([WALL]));
    const { container } = render(<PreviouslyOn sessionId="s-14" routed={routed} />);
    await screen.findByRole("link", { name: "the sea wall" });
    expectLinkedOnlyTheWall(container);
  });

  it("links a resolved target on the session page", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD([WALL]));
    const { container } = render(
      <PreviouslyOn variant="page" sessionId="s-14" me="u-1" routed={routed} id="prev" />,
    );
    await screen.findByRole("link", { name: "the sea wall" });
    expectLinkedOnlyTheWall(container);
  });

  it("links a resolved target on the table's cold open", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD([WALL]));
    const { container } = render(
      <MemoryRouter>
        <ColdOpen sessionId="s-14" routed={routed} />
      </MemoryRouter>,
    );
    await screen.findByRole("link", { name: "the sea wall" });
    expectLinkedOnlyTheWall(container);
  });

  it("draws nothing a member typed in a recap as an image or a link, on every surface", async () => {
    const cold = COLD([WALL]);
    cold.previously_on.summary = HOSTILE;
    cold.previously_on.closing_paragraphs = [HOSTILE];
    shelfApi.fetchShelfColdOpen.mockResolvedValue(cold);
    for (const ui of [
      <PreviouslyOn key="w" sessionId="s-14" routed={routed} />,
      <PreviouslyOn key="p" variant="page" sessionId="s-14" me="u-1" routed={routed} id="prev" />,
      <MemoryRouter key="c">
        <ColdOpen sessionId="s-14" routed={routed} />
      </MemoryRouter>,
    ]) {
      const { container, unmount } = render(ui);
      await screen.findByRole("link", { name: "the wall" });
      expectInert(container);
      unmount();
    }
  });

  it("draws words only when this reader was sent no links", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD([]));
    const { container } = render(<PreviouslyOn sessionId="s-14" routed={routed} />);
    await screen.findByText(/Under the sea wall by a place/);
    expect(container.querySelectorAll(".wtx-link")).toHaveLength(0);
    expect(container.textContent).not.toContain("[[");
  });
});
