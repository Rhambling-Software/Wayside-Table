/**
 * The 404 (PUB-7, `SH-009`). The page itself is two sentences; what is worth a
 * test is that it is a page at all rather than a redirect, and that the way
 * out is one a reader can actually use — which is not the same door for
 * somebody with a session as for somebody without one.
 */

import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import NotFound, { LOST_TEXT, LOST_VOICE } from "./NotFound.jsx";

let mockAuth = { user: null, loading: false };
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => mockAuth }));

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/no/such/page"]}>
      <NotFound />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  mockAuth = { user: null, loading: false };
  meta.fetchMeta.mockResolvedValue({ version: "4.5.0" });
});

afterEach(() => {
  vi.clearAllMocks();
});

/** The stop itself — the footer below it has a Help door of its own. */
const stop = () => within(screen.getByRole("alert"));

describe("NotFound", () => {
  it("names itself in the tab (#796)", () => {
    renderPage();
    expect(document.title).toBe("Not found · Wayside Table");
  });

  it("opens in the world's voice, then says the plain thing", async () => {
    renderPage();

    expect(screen.getByRole("heading", { level: 1, name: LOST_VOICE })).toBeInTheDocument();
    expect(screen.getByText(LOST_TEXT)).toBeInTheDocument();
    // D65's stop, not a banner and not a redirect.
    expect(screen.getByRole("alert")).toHaveTextContent(LOST_VOICE);
    await screen.findByText("Wayside Table 4.5.0");
  });

  it("sends a signed-out visitor to the front door, not to a sign-in page", () => {
    mockAuth = { user: null, loading: false };
    renderPage();

    expect(stop().getByRole("link", { name: "The front page" })).toHaveAttribute("href", "/");
    expect(stop().queryByRole("link", { name: /Go to Home/ })).not.toBeInTheDocument();
  });

  it("sends a signed-in person to Home", () => {
    mockAuth = { user: { id: "u1" }, loading: false };
    renderPage();

    expect(stop().getByRole("link", { name: "Go to Home" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
    expect(stop().queryByRole("link", { name: "The front page" })).not.toBeInTheDocument();
  });

  it("offers Help either way", () => {
    renderPage();

    expect(stop().getByRole("link", { name: "Help" })).toHaveAttribute("href", "/help");
  });

  it("says nothing about the way out until it knows which one it is", () => {
    mockAuth = { user: null, loading: true };
    renderPage();

    expect(screen.getByText(LOST_VOICE)).toBeInTheDocument();
    expect(stop().queryByRole("link", { name: "The front page" })).not.toBeInTheDocument();
    expect(stop().queryByRole("link", { name: "Go to Home" })).not.toBeInTheDocument();
  });
});
