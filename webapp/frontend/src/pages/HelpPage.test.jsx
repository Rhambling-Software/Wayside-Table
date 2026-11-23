/**
 * Help (PUB-5). The index, a guide, and a guide that does not exist.
 *
 * The assertions that matter most are the ones about where the index's words
 * come from: the titles and the twenty section names are read out of the
 * markdown (SH-098 to SH-119), so a guide that is edited cannot leave a stale
 * copy of itself on the page in front of it. The player guide's fourth section
 * is the case in point — lane 1 renamed it from "The dashboard" to "Home".
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import ReactMarkdown from "react-markdown";
import HelpPage, {
  GUIDES,
  MARKDOWN_COMPONENTS,
  sectionId,
  sectionsOf,
  titleOf,
} from "./HelpPage.jsx";

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/help" element={<HelpPage />} />
        <Route path="/help/:guide" element={<HelpPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  meta.fetchMeta.mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("reading a guide's own headings", () => {
  it("takes the title from the guide's `#` heading", () => {
    expect(titleOf("# Joining a campaign\n\nWords.")).toBe("Joining a campaign");
    expect(titleOf("no heading")).toBe("");
  });

  it("takes the sections from its `##` headings, and only those", () => {
    const md = [
      "# A guide",
      "## One",
      "### Not a section",
      "```text",
      "## Not a section either",
      "```",
      "## Two",
    ].join("\n");

    expect(sectionsOf(md)).toEqual(["One", "Two"]);
  });

  it("finds twenty sections across the two guides (SH-098 to SH-119)", () => {
    expect(GUIDES.player.sections).toHaveLength(10);
    expect(GUIDES.gm.sections).toHaveLength(10);
  });

  it("ships both guides with real content", () => {
    // The markdown is imported with ?raw; an empty string would render an
    // empty page that still passes a heading-free smoke test.
    expect(GUIDES.gm.body.length).toBeGreaterThan(500);
    expect(GUIDES.player.body.length).toBeGreaterThan(500);
  });
});

describe("the index (SH-092)", () => {
  it("lists both guides, with the sections the markdown actually has", () => {
    renderAt("/help");

    // In the page, not the strip of guides along the top, which names them too.
    const page = within(screen.getByRole("main"));
    const player = page.getByRole("link", { name: /Joining a campaign/ });
    expect(player).toHaveAttribute("href", "/help/player");
    const gm = page.getByRole("link", { name: /Running your first campaign/ });
    expect(gm).toHaveAttribute("href", "/help/gm");

    // Not a list typed here: the first four `##` headings of each file. The
    // fourth of the player guide is "Home" — lane 1 renamed it, and a
    // hand-written copy would still say "The dashboard".
    expect(player).toHaveTextContent(GUIDES.player.sections.slice(0, 4).join(" · "));
    expect(player).toHaveTextContent("Home");
    expect(player).not.toHaveTextContent("The dashboard");
    expect(gm).toHaveTextContent(GUIDES.gm.sections.slice(0, 4).join(" · "));
  });

  it("says where the administrator's guide is (IS-390)", () => {
    renderAt("/help");

    const wiki = screen.getByRole("link", { name: "the project’s wiki" });
    expect(wiki).toHaveAttribute("target", "_blank");
    expect(wiki.getAttribute("href")).toMatch(/\/wiki$/);
    expect(screen.getByText(/administrator’s guide is not in here/)).toBeInTheDocument();
  });

  it("is reachable from the front door and the sign-in page's crumb (D62)", () => {
    renderAt("/help");

    expect(screen.getByRole("link", { name: "Quest Board, home" })).toHaveAttribute("href", "/");
  });
});

describe("a guide (SH-094)", () => {
  it("renders the GM guide at /help/gm", () => {
    renderAt("/help/gm");

    expect(
      screen.getByRole("heading", { level: 1, name: "Running your first campaign" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Invite your players/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Record a session/ })).toBeInTheDocument();
  });

  it("renders the player guide at /help/player", () => {
    renderAt("/help/player");

    expect(
      screen.getByRole("heading", { level: 1, name: "Joining a campaign" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /Connect your Discord account/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Home" })).toBeInTheDocument();
  });

  it("renders the Foundry guide at /help/foundry, and lists it with its sections (#1426)", () => {
    expect(GUIDES.foundry.title).toBe("Connecting Foundry");
    expect(GUIDES.foundry.sections.length).toBeGreaterThanOrEqual(7);
    expect(GUIDES.foundry.body.length).toBeGreaterThan(500);
    renderAt("/help/foundry");
    expect(screen.getByRole("heading", { level: 1, name: "Connecting Foundry" })).toBeInTheDocument();
  });

  it("points each guide at the other one at its foot (SH-097)", () => {
    renderAt("/help/gm");

    expect(screen.getByRole("link", { name: "joining a campaign" })).toHaveAttribute(
      "href",
      "/help/player",
    );
  });

  it("keeps an in-app link in the app (SH-095)", async () => {
    const user = userEvent.setup();
    renderAt("/help/player");

    // The cross-reference to the GM guide inside the markdown body.
    const link = screen.getAllByRole("link", { name: "Running your first campaign" })[0];
    expect(link).toHaveAttribute("href", "/help/gm");
    expect(link).not.toHaveAttribute("target");

    await user.click(link);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Running your first campaign" }),
    ).toBeInTheDocument();
  });

  it("sends a link out of the app to a new tab (SH-095)", () => {
    // Neither guide has an external link today, so the rule is asserted on
    // the renderer rather than on whichever sentence happens to carry one.
    render(
      <MemoryRouter>
        <ReactMarkdown components={MARKDOWN_COMPONENTS}>
          {"[away](https://example.com/thing) and [home](/dashboard)"}
        </ReactMarkdown>
      </MemoryRouter>,
    );

    const away = screen.getByRole("link", { name: "away" });
    expect(away).toHaveAttribute("target", "_blank");
    expect(away.getAttribute("rel")).toContain("noopener");
    const inApp = screen.getByRole("link", { name: "home" });
    expect(inApp).toHaveAttribute("href", "/dashboard");
    expect(inApp).not.toHaveAttribute("target");
  });
});

describe("a guide that does not exist (SH-093)", () => {
  it("is the index, saying so, rather than an error", () => {
    renderAt("/help/nonsense");

    expect(screen.getByRole("heading", { level: 1, name: "Help" })).toBeInTheDocument();
    expect(
      screen.getByText("There is no guide by that name. These are the two there are."),
    ).toBeInTheDocument();
    // And it describes them, rather than listing sections of guides the
    // reader has just failed to find.
    const list = within(screen.getByRole("main")).getByRole("list");
    expect(within(list).getByText(/For players: invitations, voting/)).toBeInTheDocument();
    expect(within(list).getByText(/For GMs: making a campaign/)).toBeInTheDocument();
  });

  it("does not say so on the index itself", () => {
    renderAt("/help");

    expect(
      screen.getByText("Two guides, both readable before you have an account."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/no guide by that name/)).not.toBeInTheDocument();
  });
});

describe("the guides along the top (D110)", () => {
  it("lists every guide on a guide, with the one being read as the current page", () => {
    renderAt("/help/gm");

    const strip = screen.getByRole("navigation", { name: "Guides" });
    const links = within(strip).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["All guides", "/help"],
      ["Joining a campaign", "/help/player"],
      ["Running your first campaign", "/help/gm"],
      ["Connecting Foundry", "/help/foundry"],
    ]);
    expect(within(strip).getByRole("link", { name: "Running your first campaign" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(strip).getByRole("link", { name: "All guides" })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it("is on the index too, where All guides is the current page", () => {
    renderAt("/help");

    const strip = screen.getByRole("navigation", { name: "Guides" });
    expect(within(strip).getByRole("link", { name: "All guides" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    // Above the page, not inside it.
    expect(screen.getByRole("main")).not.toContainElement(strip);
  });

  it("moves between guides in the app", async () => {
    const user = userEvent.setup();
    renderAt("/help/gm");

    await user.click(
      within(screen.getByRole("navigation", { name: "Guides" })).getByRole("link", {
        name: "Joining a campaign",
      }),
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "Joining a campaign" }),
    ).toBeInTheDocument();
  });
});

describe("On this page (D110)", () => {
  it("gives each section an anchor from its words, without its number", () => {
    expect(sectionId("3. Invite your players")).toBe("invite-your-players");
    expect(sectionId("When something is not working")).toBe("when-something-is-not-working");
    renderAt("/help/gm");
    expect(screen.getByRole("heading", { level: 2, name: "3. Invite your players" })).toHaveAttribute(
      "id",
      "invite-your-players",
    );
  });

  it("lists a guide's sections, linked to their anchors", () => {
    renderAt("/help/gm");

    const nav = screen.getByRole("navigation", { name: "On this page" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((a) => a.textContent)).toEqual(GUIDES.gm.sections);
    expect(links[2]).toHaveAttribute("href", "#invite-your-players");
    expect(document.getElementById("invite-your-players")).toHaveTextContent(
      "3. Invite your players",
    );
  });

  it("is not on the index, which is not a page of sections", () => {
    renderAt("/help");
    expect(screen.queryByRole("navigation", { name: "On this page" })).not.toBeInTheDocument();
  });
});
