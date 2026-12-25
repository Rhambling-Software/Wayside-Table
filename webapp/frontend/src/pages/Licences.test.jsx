/**
 * Licences and notices (PUB-6). D64 is the page: it lists nothing this server
 * has loaded, so the test that matters most is the one asserting a *lack* —
 * no pack names, no publishers, nothing a reader could use to work out what a
 * table plays.
 *
 * After that it is the address (`IS-388`): the published one when there is
 * one, whoever runs the server when there is not, and a sentence that still
 * works when the server has said nothing at all.
 */

import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import Licences, { noticeWay } from "./Licences.jsx";

const api = vi.hoisted(() => ({ fetchPublicPolicies: vi.fn(), fetchMeta: vi.fn() }));
vi.mock("../api/policies.js", () => ({ fetchPublicPolicies: api.fetchPublicPolicies }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

const RETENTION = {
  audio_mode: "trash_after_approval",
  audio_days: 7,
  transcript_mode: "retain_indefinitely",
  transcript_months: 12,
};

/** Amberwake, with a notice contact of its own. */
const PUBLISHED = {
  operator_name: "Dana",
  contact_email: "dana@amberwake.example",
  contact_url: null,
  privacy_words: null,
  retention: RETENTION,
  notice_contact: {
    name: "",
    email: "notices@amberwake.example",
    url: "",
    postal_address: "",
    instructions: "",
  },
};

/** The same server before anybody published one (`IS-388`). */
const NO_ADDRESS = { ...PUBLISHED, notice_contact: null };

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/licences"]}>
      <Licences />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
  api.fetchPublicPolicies.mockResolvedValue(PUBLISHED);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Licences and notices", () => {
  it("says what Wayside Table is and is not, and names nothing loaded here (D64)", async () => {
    renderPage();

    expect(
      screen.getByRole("heading", { level: 1, name: "Licenses and notices" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Wayside Table does not come with game rules/)).toBeInTheDocument();
    await screen.findByRole("link", { name: "notices@amberwake.example" });

    // The reversal is the page: no list, no packs, no publishers. (The page,
    // not "On this page" beside it, which is a list of its two sections.)
    expect(within(screen.getByRole("main")).queryByRole("list")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/pack/i);
  });

  it("writes to the published address when there is one", async () => {
    renderPage();

    const link = await screen.findByRole("link", { name: "notices@amberwake.example" });
    expect(link).toHaveAttribute("href", "mailto:notices@amberwake.example");
    expect(screen.queryByText(/whoever runs this server/)).not.toBeInTheDocument();
  });

  it("falls back to whoever runs the server when none is published", async () => {
    api.fetchPublicPolicies.mockResolvedValue(NO_ADDRESS);
    renderPage();

    const link = await screen.findByRole("link", { name: "dana@amberwake.example" });
    expect(link).toHaveAttribute("href", "mailto:dana@amberwake.example");
    expect(screen.getByText(/whoever runs this server/)).toBeInTheDocument();
    expect(screen.getByText(/Dana/)).toBeInTheDocument();
  });

  it("still tells a rightsholder what to do when the server says nothing", async () => {
    api.fetchPublicPolicies.mockRejectedValue(new Error("no such endpoint"));
    renderPage();

    expect(await screen.findByText(/whoever runs this server/)).toBeInTheDocument();
    expect(
      screen.getByText(/An administrator will take it down and let you know/),
    ).toBeInTheDocument();
    // Never an empty link where an address would have been.
    expect(screen.queryByRole("link", { name: "" })).not.toBeInTheDocument();
  });

  it("carries the operator's own instructions when they have written any", async () => {
    api.fetchPublicPolicies.mockResolvedValue({
      ...PUBLISHED,
      notice_contact: { ...PUBLISHED.notice_contact, instructions: "Include the pack’s name." },
    });
    renderPage();

    expect(await screen.findByText("Include the pack’s name.")).toBeInTheDocument();
  });

  it("points at the project for Wayside Table's own licence", async () => {
    renderPage();

    const link = await screen.findByRole("link", { name: "the project" });
    expect(link).toHaveAttribute("href", expect.stringContaining("Wayside-Table"));
  });

});

describe("noticeWay", () => {
  it("prefers the published email, then its URL, then its postal address", () => {
    const of = (notice_contact) => noticeWay({ notice_contact, contact_email: "dana@x" });

    expect(of({ email: "n@x", url: "https://x/notices", postal_address: "Box 1" })).toMatchObject(
      { published: true, link: { label: "n@x" } },
    );
    expect(of({ email: "", url: "https://x/notices", postal_address: "Box 1" })).toMatchObject({
      published: true,
      link: { href: "https://x/notices" },
    });
    expect(of({ email: "", url: "", postal_address: "Box 1" })).toMatchObject({
      published: true,
      postal: "Box 1",
    });
  });

  it("falls back to the operator, and says so when there is nobody at all", () => {
    expect(noticeWay({ operator_name: "Dana", contact_url: "https://x/ask" })).toMatchObject({
      published: false,
      operator: "Dana",
      link: { href: "https://x/ask" },
    });
    expect(noticeWay(null)).toMatchObject({ published: false, operator: null, link: null });
  });
});
