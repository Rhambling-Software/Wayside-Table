/**
 * Every public page at once (lane 2, #728), for the things that have to be
 * true of all of them rather than of one.
 *
 * **No working notes in the words (R1-3).** An issue number — "(#367)" — was
 * on the Accessibility page, in the text a reader sees. Issue numbers and
 * decision ids (D4, D62…) belong in code comments and commit messages; on a
 * page they are noise to a reader who has no idea what they point at. So
 * every public page is drawn with the server answering as a real one would,
 * and its visible text is checked for either.
 *
 * The pages are drawn directly, each at its own address, with the server
 * stubbed — not through the app's route table, which would drag the whole
 * signed-in app in with them.
 */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import Front from "./Front.jsx";
import Login from "./Login.jsx";
import HelpPage, { GUIDES } from "./HelpPage.jsx";
import NotFound from "./NotFound.jsx";
import AuthError from "./AuthError.jsx";
import Privacy from "./Privacy.jsx";
import Licences from "./Licences.jsx";
import Accessibility from "./Accessibility.jsx";
import JoinCampaign from "./JoinCampaign.jsx";
import PublicAnalytics from "./PublicAnalytics.jsx";
import { AuthContext } from "../hooks/authContext.js";

/* Who is signed in is the real context, provided around each page, rather
   than a mocked `useAuth`: the frame reads the context itself (D109), so a
   stubbed hook would tell the page one thing and the wordmark another. */
const auth = { value: { user: null, loading: false } };

const api = vi.hoisted(() => ({
  fetchMeta: vi.fn(),
  fetchPublicSite: vi.fn(),
  fetchPublicPolicies: vi.fn(),
  fetchInvite: vi.fn(),
  fetchCampaigns: vi.fn(),
  joinCampaign: vi.fn(),
  fetchPublicAnalytics: vi.fn(),
}));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));
const ways = vi.hoisted(() => ({ fetchWays: vi.fn() }));
vi.mock("../api/auth.js", () => ways);
vi.mock("../api/site.js", () => ({ fetchPublicSite: api.fetchPublicSite }));
vi.mock("../api/policies.js", () => ({ fetchPublicPolicies: api.fetchPublicPolicies }));
vi.mock("../api/invites.js", () => ({ fetchInvite: api.fetchInvite }));
vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  joinCampaign: api.joinCampaign,
  fetchPublicAnalytics: api.fetchPublicAnalytics,
}));

const RETENTION = {
  audio_mode: "retain_days",
  audio_days: 30,
  transcript_mode: "retain_months",
  transcript_months: 12,
  max_audio_mode: "retain_indefinitely",
  max_audio_days: null,
  max_transcript_mode: "retain_indefinitely",
  max_transcript_months: null,
};

const member = (name, role = "player") => ({
  user_id: name,
  display_name: name,
  role,
  sessions_eligible: 13,
  sessions_attended: 11,
  attendance_rate: 0.85,
  vote_sessions_eligible: 13,
  vote_sessions_participated: 12,
  vote_participation_rate: 0.92,
});

beforeEach(() => {
  ways.fetchWays.mockResolvedValue({ email: false, provider: true, provider_name: "" });
  auth.value = { user: null, loading: false };
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
  api.fetchPublicSite.mockResolvedValue({
    server_name: "Amberwake",
    operator_name: "Dana",
    blurb: "for a few groups of friends",
    contact_email: "dana@amberwake.example",
    contact_url: null,
    numbers: { campaigns_running: 2, sessions_played: 45, running_since: "2026-01-14" },
  });
  api.fetchPublicPolicies.mockResolvedValue({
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
  });
  api.fetchInvite.mockResolvedValue({
    campaign_id: "c1",
    campaign_name: "The Amberwake Accord",
    gm_display_name: "Dana",
    member_count: 6,
    game_system: "Pathfinder 2e",
    records_sessions: true,
  });
  api.fetchCampaigns.mockResolvedValue([]);
  api.fetchPublicAnalytics.mockResolvedValue({
    campaign_name: "The Amberwake Accord",
    total_sessions: 14,
    proposed_sessions: 0,
    confirmed_sessions: 1,
    completed_sessions: 13,
    cancelled_sessions: 0,
    average_gap_days: 13,
    sessions_last_30_days: 2,
    sessions_last_12_months: 13,
    members: [member("Dana", "gm"), member("Priya"), member("Ines")],
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

/**
 * [name, address, route pattern, element, a piece of text that is only there
 * once the page has its data].
 */
const PAGES = [
  ["the front page", "/", "/", <Front key="f" />, /Amberwake/],
  ["sign in", "/login", "/login", <Login key="l" />, /Sign in/],
  ["the help index", "/help", "/help", <HelpPage key="h" />, new RegExp(GUIDES.player.title)],
  ...Object.entries(GUIDES).map(([key, g]) => [
    `the help guide “${g.title}”`,
    `/help/${key}`,
    "/help/:guide",
    <HelpPage key={`h-${key}`} />,
    new RegExp(g.title),
  ]),
  ["not found", "/nowhere", "*", <NotFound key="n" />, /./],
  ["a failed sign-in", "/auth-error", "/auth-error", <AuthError key="ae" />, /Sign-in failed/],
  ["privacy", "/privacy", "/privacy", <Privacy key="p" />, /dana@amberwake\.example/],
  ["licences & notices", "/licences", "/licences", <Licences key="li" />, /notices@amberwake\.example/],
  ["accessibility", "/accessibility", "/accessibility", <Accessibility key="a" />, /WCAG 2\.2 AA/],
  ["the invitation", "/join/ABC123", "/join/:code", <JoinCampaign key="j" />, /The Amberwake Accord/],
  [
    "shared analytics",
    "/analytics/share/tok",
    "/analytics/share/:token",
    <PublicAnalytics key="s" />,
    /Priya/,
  ],
];

function renderAt(path, pattern, element) {
  return render(
    <AuthContext.Provider value={{ ...auth.value, setUser: () => {}, refreshUser: () => {} }}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={pattern} element={element} />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

/** An issue number (#367) or a decision id (D62) — never a reader's business. */
const WORKING_NOTE = /#\d{2,}|\bD\d{2,}\b/;

describe("no public page says an issue number or a decision id (R1-3)", () => {
  it.each(PAGES)("%s", async (_name, path, pattern, element, ready) => {
    const { container } = renderAt(path, pattern, element);
    await waitFor(() => expect(container).toHaveTextContent(ready));
    // Once the version has landed too: the footer is part of the page.
    await screen.findByText(/4\.5\.0/);
    expect(container.textContent).not.toMatch(WORKING_NOTE);
  });
});

/* ── The wordmark leads home (R1-4, D109) ─────────────────────────────────── */

describe("on every public page the wordmark is a way home (R1-4, D109)", () => {
  // The owner: "There's no way back to the rest of Wayside Table from the
  // accessibility, privacy, or licenses & notices pages." The wordmark was a
  // link only on shared analytics and in the crumb heads.
  it.each(PAGES)("%s, signed out: to the front page", async (_name, path, pattern, element, ready) => {
    const { container } = renderAt(path, pattern, element);
    await waitFor(() => expect(container).toHaveTextContent(ready));
    expect(screen.getByRole("link", { name: "Wayside Table, home" })).toHaveAttribute("href", "/");
  });

  // Front and Sign in send somebody signed in straight on to Home, so they are
  // not pages a signed-in reader stands on.
  const STAYS = PAGES.filter(([, path]) => path !== "/" && path !== "/login");

  it.each(STAYS)("%s, signed in: to Home", async (_name, path, pattern, element, ready) => {
    auth.value = { user: { id: "u1", display_name: "Dana" }, loading: false };
    const { container } = renderAt(path, pattern, element);
    await waitFor(() => expect(container).toHaveTextContent(ready));
    expect(screen.getByRole("link", { name: "Wayside Table, home" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });
});
