import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import NeedsYou from "./NeedsYou.jsx";
import * as usersApi from "../api/users.js";

vi.mock("../api/users.js", () => ({
  fetchAttention: vi.fn(),
}));

function renderNeedsYou() {
  return render(
    <MemoryRouter>
      <NeedsYou />
    </MemoryRouter>,
  );
}

const ITEMS = [
  {
    kind: "in_progress",
    campaign_id: "camp-1",
    campaign_name: "The Long Road",
    session_id: "sess-1",
    title: "Tonight's game",
    href: "/sessions/sess-1",
    count: null,
    when: "2026-09-05T19:00:00Z",
  },
  {
    kind: "vote",
    campaign_id: "camp-1",
    campaign_name: "The Long Road",
    session_id: "sess-2",
    title: "Pick a night",
    href: "/sessions/sess-2",
    count: null,
    when: "2026-09-12T19:00:00Z",
  },
  {
    kind: "rsvp",
    campaign_id: "camp-2",
    campaign_name: "The Other Table",
    session_id: "sess-3",
    title: "Friday game",
    href: "/sessions/sess-3",
    count: null,
    when: "2026-09-11T19:00:00Z",
  },
  {
    kind: "approve_transcript",
    campaign_id: "camp-1",
    campaign_name: "The Long Road",
    session_id: "sess-4",
    title: "Last week",
    href: "/sessions/sess-4",
    count: null,
    when: null,
  },
  {
    kind: "wiki_suggestions",
    campaign_id: "camp-1",
    campaign_name: "The Long Road",
    session_id: null,
    title: "The Long Road",
    href: "/campaigns/camp-1/wiki/proposals",
    count: 7,
    when: null,
  },
];

describe("NeedsYou", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders nothing at all when nothing is pending", async () => {
    usersApi.fetchAttention.mockResolvedValue({ items: [] });

    const { container } = renderNeedsYou();

    await waitFor(() => expect(usersApi.fetchAttention).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing when the request fails rather than an error box", async () => {
    usersApi.fetchAttention.mockRejectedValue(new Error("boom"));

    const { container } = renderNeedsYou();

    await waitFor(() => expect(usersApi.fetchAttention).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows a row per pending item, each linking to its destination", async () => {
    usersApi.fetchAttention.mockResolvedValue({ items: ITEMS });

    renderNeedsYou();

    expect(await screen.findByRole("heading", { name: "Needs you" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByRole("link", { name: /Pick a night/ })).toHaveAttribute(
      "href",
      "/sessions/sess-2",
    );
    expect(screen.getByRole("link", { name: /Friday game/ })).toHaveAttribute(
      "href",
      "/sessions/sess-3",
    );
    expect(screen.getByRole("link", { name: /Tonight's game/ })).toHaveAttribute(
      "href",
      "/sessions/sess-1",
    );
  });

  it("labels each kind, using the vocabulary name for wiki suggestions", async () => {
    usersApi.fetchAttention.mockResolvedValue({ items: ITEMS });

    renderNeedsYou();

    expect(await screen.findByText("Session in progress")).toBeInTheDocument();
    expect(screen.getByText("Vote on a time")).toBeInTheDocument();
    expect(screen.getByText("RSVP")).toBeInTheDocument();
    expect(screen.getByText("Transcript to review")).toBeInTheDocument();
    // #379's canonical name — never "AI Proposals" or "lore proposals".
    expect(screen.getByText("Suggested wiki updates")).toBeInTheDocument();
  });

  it("links wiki suggestions to the proposals page and says how many wait", async () => {
    usersApi.fetchAttention.mockResolvedValue({ items: ITEMS });

    renderNeedsYou();

    const link = await screen.findByRole("link", { name: /Suggested wiki updates/ });
    expect(link).toHaveAttribute("href", "/campaigns/camp-1/wiki/proposals");
    expect(screen.getByText("7 waiting")).toBeInTheDocument();
  });

  it("names the campaign each item belongs to", async () => {
    usersApi.fetchAttention.mockResolvedValue({ items: ITEMS });

    renderNeedsYou();

    expect(await screen.findAllByText("The Long Road")).not.toHaveLength(0);
    expect(screen.getByText("The Other Table")).toBeInTheDocument();
  });

  it("ignores a kind this build does not know about", async () => {
    usersApi.fetchAttention.mockResolvedValue({
      items: [
        ITEMS[1],
        {
          kind: "something_new",
          campaign_id: "camp-9",
          campaign_name: "Future",
          session_id: "sess-9",
          title: "From a newer backend",
          href: "/sessions/sess-9",
          count: null,
          when: null,
        },
      ],
    });

    renderNeedsYou();

    expect(await screen.findByText("Pick a night")).toBeInTheDocument();
    expect(screen.queryByText("From a newer backend")).not.toBeInTheDocument();
  });
});
