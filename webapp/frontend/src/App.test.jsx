import { act, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import App, { routes } from "./App.jsx";

vi.mock("./hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: null }),
}));

vi.mock("./hooks/useTheme.jsx", () => ({
  ThemeProvider: ({ children }) => children,
}));

vi.mock("./components/AuthGuard.jsx", () => ({
  default: ({ children }) => children,
}));

// The shell reads auth state and asks the server five questions; these tests
// are about which route renders which page, so it is stubbed down to the one
// thing they need from it — the Outlet. What the frame itself draws is
// `src/shell/AppFrame.test.jsx`.
vi.mock("./shell/AppFrame.jsx", () => ({
  default: () => <Outlet />,
}));

vi.mock("./pages/Front.jsx", () => ({ default: () => <div>Front door</div> }));
vi.mock("./pages/Login.jsx", () => ({ default: () => <div>Login</div> }));
vi.mock("./pages/AuthError.jsx", () => ({ default: () => <div>Auth Error</div> }));
vi.mock("./pages/Home.jsx", () => ({ default: () => <div>Dashboard</div> }));
vi.mock("./pages/session/SessionPage.jsx", () => ({ default: () => <div>Session Detail</div> }));
vi.mock("./pages/screen/SharedScreen.jsx", () => ({ default: () => <div>The shared screen</div> }));
vi.mock("./pages/Profile.jsx", () => ({ default: () => <div>Profile</div> }));
// One page that can be made to throw, for the error-element check below.
// Admin's index (lane 9 page 4a) rather than the legacy `pages/Admin.jsx`,
// which `/admin` no longer renders.
const { adminThrows } = vi.hoisted(() => ({ adminThrows: { value: false } }));
vi.mock("./pages/admin/AdminIndex.jsx", () => ({
  default: () => {
    if (adminThrows.value) throw new Error("the admin page fell over");
    return <div>Admin</div>;
  },
}));
vi.mock("./pages/CampaignAnalytics.jsx", () => ({ default: () => <div>Campaign Analytics</div> }));
// Settings: the index and one page per section (`IS-310`, lane 3).
vi.mock("./pages/CampaignSettings.jsx", () => ({ default: () => <div>Settings index</div> }));
vi.mock("./pages/CampaignSettingsGeneral.jsx", () => ({ default: () => <div>Settings General</div> }));
vi.mock("./pages/CampaignSettingsInvites.jsx", () => ({ default: () => <div>Settings Invites</div> }));
vi.mock("./pages/CampaignSettingsOwnership.jsx", () => ({ default: () => <div>Settings Ownership</div> }));
vi.mock("./pages/CampaignSettingsDiscord.jsx", () => ({ default: () => <div>Settings Discord</div> }));
vi.mock("./pages/CampaignSettingsRecording.jsx", () => ({ default: () => <div>Settings Recording</div> }));
vi.mock("./pages/CampaignSettingsWiki.jsx", () => ({ default: () => <div>Settings Wiki</div> }));
vi.mock("./pages/wiki/Editor.jsx", () => ({ default: () => <div>Wiki Editor</div> }));
vi.mock("./pages/wiki/NamePage.jsx", () => ({ default: () => <div>Wiki Name</div> }));
vi.mock("./pages/wiki/Front.jsx", () => ({ default: () => <div>Wiki Front</div> }));
vi.mock("./pages/wiki/Group.jsx", () => ({ default: () => <div>Wiki Group</div> }));
vi.mock("./pages/wiki/Article.jsx", () => ({ default: () => <div>Wiki Article read</div> }));
vi.mock("./pages/wiki/History.jsx", () => ({ default: () => <div>Wiki History</div> }));
vi.mock("./pages/wiki/Recent.jsx", () => ({ default: () => <div>Wiki Recent</div> }));
// A page that holds something, for "a page is its address" below.
vi.mock("./pages/sheet/SheetPage.jsx", () => ({ default: () => <input aria-label="Typed" /> }));
vi.mock("./pages/wiki/Deleted.jsx", () => ({ default: () => <div>Wiki Deleted</div> }));
vi.mock("./pages/CampaignStoryline.jsx", () => ({ default: () => <div>Campaign Storyline</div> }));
vi.mock("./pages/Members.jsx", () => ({ default: () => <div>Members and characters</div> }));
vi.mock("./pages/SearchResults.jsx", () => ({ default: () => <div>Search results</div> }));
// One page at two addresses (CAMP-3). The `editing` prop is what tells them
// apart, so the stub prints it rather than being two stubs.
vi.mock("./pages/SessionForm.jsx", () => ({
  default: ({ editing }) => <div>Session form {editing ? "editing" : "new"}</div>,
}));
vi.mock("./pages/PublicAnalytics.jsx", () => ({ default: () => <div>Public Analytics</div> }));
// Lane 2's own four: the three footer doors, and the address that does not
// exist. What each of them *says* is their own test's business; this file is
// about which route draws which.
vi.mock("./pages/Accessibility.jsx", () => ({ default: () => <div>Accessibility page</div> }));
vi.mock("./pages/Privacy.jsx", () => ({ default: () => <div>Privacy page</div> }));
vi.mock("./pages/Licences.jsx", () => ({ default: () => <div>Licences page</div> }));
vi.mock("./pages/NotFound.jsx", () => ({ default: () => <div>Not found page</div> }));
// The crash screen is not mocked — the error-element check below is about the
// real one — so the version its footer asks for is.
vi.mock("./api/meta.js", () => ({ fetchMeta: vi.fn().mockResolvedValue({ version: "4.5.0" }) }));

/**
 * Mount the real route table at one address.
 *
 * A memory router rather than the app's browser one (#464): the routes are a
 * data router now, and a data router reads the URL once, when it is created.
 * Pushing onto `window.history` before rendering — which is how these tests
 * used to pick an address — happens far too late for that, and would also
 * leave every test sharing one router. Returning the router gives the
 * redirect tests something to assert the landing location on.
 */
function renderAt(path) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<RouterProvider router={router} />);
  return router;
}

describe("a page is its address (#1745)", () => {
  it("starts afresh for another page of the same kind, and not for another query on this one", async () => {
    const router = renderAt("/campaigns/campaign-1/wiki/entry-1/sheet");
    fireEvent.change(await screen.findByRole("textbox", { name: "Typed" }), { target: { value: "Ossian's" } });

    await act(() => router.navigate("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes"));
    expect(screen.getByRole("textbox", { name: "Typed" })).toHaveValue("Ossian's");

    await act(() => router.navigate("/campaigns/campaign-1/wiki/entry-2/sheet"));
    expect(screen.getByRole("textbox", { name: "Typed" })).toHaveValue("");
  });
});

describe("App routes", () => {
  it("routes /screen to the shared screen, with no sign-in", async () => {
    const router = renderAt("/screen");

    expect(await screen.findByText("The shared screen")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/screen");
  });

  it("redirects legacy wiki entries URLs to the wiki landing page", async () => {
    renderAt("/campaigns/campaign-1/wiki/entries");

    expect(await screen.findByText("Wiki Front")).toBeInTheDocument();
  });

  it("redirects legacy lore URLs to the wiki landing page", async () => {
    renderAt("/campaigns/campaign-1/lore");

    expect(await screen.findByText("Wiki Front")).toBeInTheDocument();
  });

  it("routes /wiki/new to the editor, starting a page", async () => {
    renderAt("/campaigns/campaign-1/wiki/new");

    expect(await screen.findByText("Wiki Editor")).toBeInTheDocument();
  });

  // D72: "name" outranks the article route's `:entryId`.
  it("routes /wiki/name/:title to the page for a shared name", async () => {
    renderAt("/campaigns/campaign-1/wiki/name/Kettlebridge");

    expect(await screen.findByText("Wiki Name")).toBeInTheDocument();
  });

  // WIKI-2 (lane 8 PR P1): a group's own address, ahead of the article
  // route's `:entryId` so "g" is never read as a page id.
  it("routes /wiki/g/:group to the group page", async () => {
    renderAt("/campaigns/campaign-1/wiki/g/People");

    expect(await screen.findByText("Wiki Group")).toBeInTheDocument();
  });

  // CAMP-8 is a page of its own, not a panel inside Settings (#656): every
  // member opens it, and the address is what the Contents points at.
  // SH-9's page of results (#1033): what the app bar's "See all" leads to.
  it("routes /search to the page of search results", async () => {
    renderAt("/campaigns/campaign-1/search?q=tide&kind=wiki");

    expect(await screen.findByText("Search results")).toBeInTheDocument();
  });

  it("routes /members to Members & characters", async () => {
    renderAt("/campaigns/campaign-1/members");

    expect(await screen.findByText("Members and characters")).toBeInTheDocument();
  });

  // CAMP-3 is a page and not a dialog (`CA-123`), which is what makes Cancel
  // the way back. "new" has to outrank the dynamic sibling beside it, the same
  // way `/campaigns/new` does.
  it("routes /sessions/new to the session form, not to a session called new", async () => {
    renderAt("/campaigns/campaign-1/sessions/new");

    expect(await screen.findByText("Session form new")).toBeInTheDocument();
  });

  it("routes /sessions/:id/edit to the same form, editing one (SE-011)", async () => {
    renderAt("/sessions/session-1/edit");

    expect(await screen.findByText("Session form editing")).toBeInTheDocument();
  });

  it("routes article edit URLs to the article editor", async () => {
    renderAt("/campaigns/campaign-1/wiki/entry-1/edit");

    expect(await screen.findByText("Wiki Editor")).toBeInTheDocument();
  });

  // Lane 8 PR P2: the read view, History, Recent changes and Deleted
  // articles are their own pages, distinct from the editor above.
  it("routes /wiki/:entryId to the article's read view", async () => {
    renderAt("/campaigns/campaign-1/wiki/entry-1");

    expect(await screen.findByText("Wiki Article read")).toBeInTheDocument();
  });

  it("routes /wiki/:entryId/history to the article's history", async () => {
    renderAt("/campaigns/campaign-1/wiki/entry-1/history");

    expect(await screen.findByText("Wiki History")).toBeInTheDocument();
  });

  it("routes /wiki/recent to recent changes", async () => {
    renderAt("/campaigns/campaign-1/wiki/recent");

    expect(await screen.findByText("Wiki Recent")).toBeInTheDocument();
  });

  it("routes /wiki/deleted to deleted articles", async () => {
    renderAt("/campaigns/campaign-1/wiki/deleted");

    expect(await screen.findByText("Wiki Deleted")).toBeInTheDocument();
  });

  // `SH-009`. Until lane 2 this was `<Navigate to="/dashboard">`, so an
  // address that did not exist and a session that had run out were the same
  // screen — both bounced through Home to the sign-in page.
  it("answers an unknown address with a page saying so, not a redirect", async () => {
    const router = renderAt("/no/such/page");

    expect(await screen.findByText("Not found page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/no/such/page");
    expect(screen.queryByText("Dashboard")).not.toBeInTheDocument();
  });

  // Each settings section keeps its own address, which is what makes it
  // linkable, makes Back work and makes the unsaved-changes prompt fire at
  // all — it only triggers on a change of pathname (`IS-310`, D22).
  it.each([
    ["/campaigns/c1/settings", "Settings index"],
    ["/campaigns/c1/settings/general", "Settings General"],
    ["/campaigns/c1/settings/invites", "Settings Invites"],
    ["/campaigns/c1/settings/ownership", "Settings Ownership"],
    ["/campaigns/c1/settings/discord", "Settings Discord"],
    ["/campaigns/c1/settings/recording", "Settings Recording"],
    ["/campaigns/c1/settings/wiki", "Settings Wiki"],
  ])("routes %s to its own page", async (path, text) => {
    renderAt(path);
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  // The four sections not yet rebuilt are not mounted: an address that does
  // not exist says so (PUB-7) rather than drawing an empty page.
  // Every drawn section is built now (Foundry was the last, #5), so this
  // asks for one that does not exist at all.
  it("answers a settings section that does not exist with the not-found page", async () => {
    renderAt("/campaigns/c1/settings/no-such-section");
    expect(await screen.findByText("Not found page")).toBeInTheDocument();
  });

  it.each([
    ["/accessibility", "Accessibility page"],
    ["/privacy", "Privacy page"],
    ["/licences", "Licences page"],
  ])("routes %s, publicly, outside the shell", async (path, text) => {
    renderAt(path);

    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  // Until lane 2 it was the catch-all that answered here, which sent a
  // stranger who typed the bare address to a sign-in page for an account they
  // have not got (PUB-11, D62).
  it("answers the bare address with the front door, not a redirect", async () => {
    const router = renderAt("/");

    expect(await screen.findByText("Front door")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  // The recording controls are a panel on the session page now (#386). The old
  // address is bookmarked and has gone out in Discord embeds, so it keeps
  // working and lands on the panel — the anchor is what the session page scrolls
  // to, so it has to survive the redirect.
  it("redirects the old recording page to the session page's recording panel", async () => {
    const router = renderAt("/sessions/session-1/recording");

    expect(await screen.findByText("Session Detail")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/sessions/session-1");
    expect(router.state.location.hash).toBe("#recording");
  });
});

describe("a page that throws", () => {
  afterEach(() => {
    adminThrows.value = false;
  });

  // A data router catches a route's render error itself, so without the root
  // route's errorElement this would be React Router's "Unexpected Application
  // Error!" over a stack trace rather than the app's own screen (#464).
  it("lands on the app's error screen, not the router's", async () => {
    adminThrows.value = true;
    vi.spyOn(console, "error").mockImplementation(() => {});

    renderAt("/admin");

    expect(
      await screen.findByText("The page tripped over its own feet."),
    ).toBeInTheDocument();
    // The detail is there, and it is behind the fold rather than above the
    // line that says nothing is lost (`SH-010`).
    const fold = screen.getByText("What it said").closest("details");
    expect(fold).not.toHaveAttribute("open");
    expect(fold).toHaveTextContent("the admin page fell over");
    expect(screen.getByRole("link", { name: "Go to Home" })).toBeInTheDocument();
    expect(screen.queryByText(/Unexpected Application Error/)).not.toBeInTheDocument();

    console.error.mockRestore();
  });
});

describe("App", () => {
  // The route table above is exercised through a memory router, so this is the
  // one check that the app's own browser router and its providers mount. jsdom
  // starts at `/`, which is the front door now.
  it("mounts the route table under the browser router", async () => {
    render(<App />);

    expect(await screen.findByText("Front door")).toBeInTheDocument();
  });
});
