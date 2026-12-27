/**
 * The front door (PUB-11). The page itself is copy, so what is worth a test
 * is the three shapes the server's numbers can take, what it says when nobody
 * has said how to reach them, and that a server which cannot answer at all
 * leaves the page whole.
 */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import Front, { monthYear } from "./Front.jsx";

const mockNavigate = vi.fn();
let mockAuth = { user: null, loading: false };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => mockAuth }));

const api = vi.hoisted(() => ({ fetchPublicSite: vi.fn(), fetchMeta: vi.fn() }));
vi.mock("../api/site.js", () => ({ fetchPublicSite: api.fetchPublicSite }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));
const ways = vi.hoisted(() => ({ fetchWays: vi.fn() }));
vi.mock("../api/auth.js", () => ways);

/** Amberwake, as About this server has it. */
const AMBERWAKE = {
  server_name: "Amberwake",
  operator_name: "Dana",
  blurb: "for a few groups of friends",
  contact_email: "dana@amberwake.example",
  contact_url: null,
  numbers: { campaigns_running: 2, sessions_played: 45, running_since: "2026-01-14" },
};

function notFound() {
  const err = new Error("Not Found");
  err.status = 404;
  return Promise.reject(err);
}

function renderFront() {
  return render(
    <MemoryRouter>
      <Front />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  ways.fetchWays.mockResolvedValue({ email: false, provider: true, provider_name: "" });
  mockNavigate.mockReset();
  mockAuth = { user: null, loading: false };
  api.fetchPublicSite.mockResolvedValue(AMBERWAKE);
  // The footer's version is the frame's business and is tested there; left
  // pending here so it cannot land in the middle of somebody else's
  // assertion.
  api.fetchMeta.mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("running since", () => {
  it("reads the date's own month, not the reader's", () => {
    // Parsed as an instant this is midnight UTC, and anybody west of it
    // would be told the server has been running since December.
    expect(monthYear("2026-01-01")).toBe("Jan 2026");
    expect(monthYear("2026-09-20")).toBe("Sep 2026");
  });

  it("has nothing to say about a date it cannot read", () => {
    expect(monthYear(null)).toBeNull();
    expect(monthYear("soon")).toBeNull();
  });
});

describe("the front page", () => {
  it("names itself in the tab (#796)", () => {
    renderFront();
    expect(document.title).toBe("Wayside Table");
  });

  it("says what Wayside Table is, how a night runs, and what you get (IS-384)", () => {
    renderFront();

    expect(
      screen.getByRole("heading", { name: "Play the game. Keep the story." }),
    ).toBeInTheDocument();
    expect(screen.getByText(/tabletop groups that play over Discord/)).toBeInTheDocument();

    const how = screen.getByRole("region", { name: "How a night runs" });
    expect(how).toHaveTextContent("Plan");
    expect(how).toHaveTextContent("Play");
    expect(how).toHaveTextContent("Keep");

    const gets = screen.getByRole("region", { name: "What you get" });
    expect(gets).toHaveTextContent("A night everyone can make");
    expect(gets).toHaveTextContent("A recording that knows who spoke");
    expect(gets).toHaveTextContent("A wiki that writes its first draft");
    expect(gets).toHaveTextContent("Prep without the paperwork");
    expect(gets).toHaveTextContent("Yours, on your server");
    expect(gets).toHaveTextContent("Works on a phone");
  });

  // A named region says where you are once you are in it; a heading is how
  // somebody reading with a screen reader gets between them in the first
  // place. The eyebrow is both (WCAG 1.3.1, 2.4.6).
  it("gives every section a heading, not only a region", async () => {
    renderFront();

    for (const name of ["How a night runs", "What you get"]) {
      expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
    }
    expect(
      await screen.findByRole("heading", { level: 2, name: "On this server" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "This server" })).toBeInTheDocument();
  });

  it("offers the way in and the guides", async () => {
    renderFront();

    const signIn = screen.getAllByRole("link", { name: "Sign in" });
    // One in the bar, one in the hero, and with only a provider both go
    // straight to it (#1550, D397): one click from here to your games.
    expect(signIn).toHaveLength(2);
    await waitFor(() =>
      signIn.forEach((link) => expect(link).toHaveAttribute("href", "/auth/login")),
    );
    expect(screen.getByRole("link", { name: "Read the guides" })).toHaveAttribute("href", "/help");
  });

  it("goes to the sign-in page when there is a choice to make there (#1148)", async () => {
    ways.fetchWays.mockResolvedValue({ email: true, provider: true, provider_name: "" });
    renderFront();
    await screen.findByRole("heading", { level: 2, name: "On this server" });
    screen
      .getAllByRole("link", { name: "Sign in" })
      .forEach((link) => expect(link).toHaveAttribute("href", "/login"));
  });

  it("draws this server's three numbers (IS-385)", async () => {
    renderFront();

    const here = await screen.findByRole("region", { name: "On this server" });
    expect(here).toHaveTextContent("2");
    expect(here).toHaveTextContent("campaigns running");
    expect(here).toHaveTextContent("45");
    expect(here).toHaveTextContent("sessions played");
    expect(here).toHaveTextContent("Jan 2026");
    expect(here).toHaveTextContent("running since");
  });

  it("counts one of each as one (#1687)", async () => {
    api.fetchPublicSite.mockResolvedValue({
      ...AMBERWAKE,
      numbers: { campaigns_running: 1, sessions_played: 1, running_since: "2026-01-14" },
    });
    renderFront();
    const here = await screen.findByRole("region", { name: "On this server" });
    expect(here).toHaveTextContent("campaign running");
    expect(here).toHaveTextContent("session played");
  });

  it("draws no numbers at all when the administrator turned them off (IS-385)", async () => {
    api.fetchPublicSite.mockResolvedValue({ ...AMBERWAKE, numbers: null });
    renderFront();

    await screen.findByRole("region", { name: "This server" });
    expect(screen.queryByRole("region", { name: "On this server" })).not.toBeInTheDocument();
  });

  it("says a new server has not started rather than showing three noughts", async () => {
    api.fetchPublicSite.mockResolvedValue({
      ...AMBERWAKE,
      numbers: { campaigns_running: 0, sessions_played: 0, running_since: "2026-09-20" },
    });
    renderFront();

    const here = await screen.findByRole("region", { name: "On this server" });
    expect(here).toHaveTextContent("The first campaign hasn’t started yet.");
    expect(here).not.toHaveTextContent("campaigns running");
  });

  it("says who runs it and how to write to them (IS-388)", async () => {
    renderFront();

    const who = await screen.findByRole("region", { name: "This server" });
    expect(who).toHaveTextContent("Amberwake is run by Dana, for a few groups of friends.");
    expect(who).toHaveTextContent("Something to ask? Write to dana@amberwake.example.");
    expect(screen.getByRole("link", { name: "dana@amberwake.example" })).toHaveAttribute(
      "href",
      "mailto:dana@amberwake.example",
    );
  });

  // "for a few groups of friends" is Dana's line about Amberwake, not a fact
  // about anybody else's server: it comes from About this server, and a
  // server that has not written one simply does not have that clause.
  it("says nothing about a few groups of friends when nobody wrote it", async () => {
    api.fetchPublicSite.mockResolvedValue({ ...AMBERWAKE, blurb: null });
    renderFront();

    const who = await screen.findByRole("region", { name: "This server" });
    expect(who).toHaveTextContent("Amberwake is run by Dana. Something to ask?");
    expect(who).not.toHaveTextContent("groups of friends");
  });

  it("still says who runs it when there is no way to write to them (IS-388)", async () => {
    api.fetchPublicSite.mockResolvedValue({
      ...AMBERWAKE,
      contact_email: null,
      contact_url: null,
    });
    renderFront();

    const who = await screen.findByRole("region", { name: "This server" });
    expect(who).toHaveTextContent("Amberwake is run by Dana, for a few groups of friends.");
    expect(who).toHaveTextContent("Whoever runs it hasn’t said how to reach them yet.");
    expect(who).not.toHaveTextContent("Run privately");
  });

  it("writes to a contact page as readily as an address", async () => {
    api.fetchPublicSite.mockResolvedValue({
      ...AMBERWAKE,
      contact_email: null,
      contact_url: "https://amberwake.example/contact",
    });
    renderFront();

    await screen.findByRole("region", { name: "This server" });
    expect(
      screen.getByRole("link", { name: "https://amberwake.example/contact" }),
    ).toHaveAttribute("href", "https://amberwake.example/contact");
  });

  it("says nobody has said how to reach them when nothing is set (IS-388)", async () => {
    api.fetchPublicSite.mockResolvedValue({
      server_name: null,
      operator_name: null,
      blurb: null,
      contact_email: null,
      contact_url: null,
      numbers: null,
    });
    renderFront();

    const who = await screen.findByRole("region", { name: "This server" });
    expect(who).toHaveTextContent("Run privately. Whoever runs it hasn’t said how to reach them yet.");
    expect(who).toHaveTextContent("Wayside Table itself is free software.");
  });

  it("is whole when the server cannot answer at all", async () => {
    api.fetchPublicSite.mockImplementation(notFound);
    renderFront();

    await waitFor(() => expect(api.fetchPublicSite).toHaveBeenCalled());
    expect(
      screen.getByRole("heading", { name: "Play the game. Keep the story." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "What you get" })).toBeInTheDocument();
    // Both sections are the server's answer about itself, and there was none.
    expect(screen.queryByRole("region", { name: "On this server" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "This server" })).not.toBeInTheDocument();
    // Not a failure to report: a stranger reading the page is owed a page,
    // not a banner about a request they did not make.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("sends a visitor who is already signed in to Home", async () => {
    mockAuth = { user: { id: "u1" }, loading: false };
    renderFront();

    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true }),
    );
  });

  it("draws the page while the session probe is still in flight", () => {
    mockAuth = { user: null, loading: true };
    renderFront();

    expect(
      screen.getByRole("heading", { name: "Play the game. Keep the story." }),
    ).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});
