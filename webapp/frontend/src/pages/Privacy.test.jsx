/**
 * Privacy (PUB-12). Most of this page is the same sentences on every server,
 * and the part that is not is the part worth testing: the retention lines are
 * read from the server's settings (`IS-387`), so **each mode gets its own
 * test**. A server keeping recordings for thirty days must not read as one
 * that bins them after processing, and a page that said the same thing
 * whatever the settings were would pass a single test just as happily.
 *
 * After that: the administrator's own words above the standard text, who runs
 * the server when nobody has said (`IS-388`), and the one thing that must
 * never appear — a consent gate. Recording is standing consent by joining a
 * campaign (repo `CLAUDE.md`); this page states it and adds no control.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Privacy, { audioLine, capIsTheDefault, transcriptLine } from "./Privacy.jsx";

const api = vi.hoisted(() => ({ fetchPublicPolicies: vi.fn(), fetchMeta: vi.fn() }));
vi.mock("../api/policies.js", () => ({ fetchPublicPolicies: api.fetchPublicPolicies }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

const AMBERWAKE = {
  operator_name: "Dana",
  contact_email: "dana@amberwake.example",
  contact_url: null,
  privacy_words: null,
  retention: {
    audio_mode: "trash_after_approval",
    audio_days: 7,
    transcript_mode: "retain_indefinitely",
    transcript_months: 12,
    // No cap, which is what every server reads as until an administrator sets
    // one (D24, `IS-311`).
    max_audio_mode: "retain_indefinitely",
    max_audio_days: null,
    max_transcript_mode: "retain_indefinitely",
    max_transcript_months: null,
  },
  notice_contact: null,
};

const GUARANTEE = "A GM can keep less than this. Nobody can keep more.";

const withRetention = (over) => ({
  ...AMBERWAKE,
  retention: { ...AMBERWAKE.retention, ...over },
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/privacy"]}>
      <Privacy />
    </MemoryRouter>,
  );
}

const FOLLOWS_SETTINGS = "These follow this server’s settings, so they are always current:";

/** The "for how long" list, once the server has answered. */
async function howLong() {
  const lead = await screen.findByText(FOLLOWS_SETTINGS);
  return lead.nextElementSibling;
}

beforeEach(() => {
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
  api.fetchPublicPolicies.mockResolvedValue(AMBERWAKE);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Privacy", () => {
  it("says what is kept, and that joining is the consent — with no gate", async () => {
    renderPage();

    expect(
      screen.getByRole("heading", { level: 1, name: "What this server keeps, and who can see it" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/one track per person/)).toHaveTextContent(
      "When you join a campaign, you agree that its GMs can record you during its sessions. When the bot starts recording, it says so in Discord.",
    );

    await screen.findByRole("link", { name: "dana@amberwake.example" });
    // No opt-in, no toggle, nothing to agree to: the page states the consent
    // model, it does not implement a second one.
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /agree|consent|opt/i })).not.toBeInTheDocument();
  });

  it("says pronouns are kept, and that the writing service is told them (#999)", async () => {
    renderPage();
    await screen.findByRole("link", { name: "dana@amberwake.example" });

    // Kept: they are part of the account, and only if the member adds them.
    expect(screen.getByText("Your account").closest("li")).toHaveTextContent(
      "your pronouns if you choose to add them",
    );
    // Sent: the models that write about people are given them, and the service
    // may be somebody else's. A page about what happens to a table's data that
    // left this out would be wrong about the one thing a member typed about
    // themselves.
    const sent = screen.getByText(/writing services this server is set up to use/);
    expect(sent).toHaveTextContent("are sent the recordings and transcripts to work from");
    expect(sent).toHaveTextContent(
      "the pronouns that its members have added for themselves and their characters",
    );
    expect(sent).toHaveTextContent("may be run by another company");
  });

  it("puts the administrator's own words above the standard text, in their name", async () => {
    api.fetchPublicPolicies.mockResolvedValue({
      ...AMBERWAKE,
      privacy_words: "Amberwake is a private server for a few groups of friends.",
    });
    renderPage();

    const quote = await screen.findByText(/Amberwake is a private server/);
    expect(quote.tagName).toBe("BLOCKQUOTE");
    expect(quote).toHaveTextContent("— Dana");
    // Above, not instead of: the standard text is what the software does.
    expect(screen.getByText(/one track per person/)).toBeInTheDocument();
  });

  it("links to this server's own policy when it has one (#1871)", async () => {
    api.fetchPublicPolicies.mockResolvedValue({
      ...AMBERWAKE,
      privacy_url: "https://amberwake.example/privacy",
    });
    renderPage();

    expect(await screen.findByRole("link", { name: "its own privacy policy" })).toHaveAttribute(
      "href",
      "https://amberwake.example/privacy",
    );
  });

  it("says nothing extra when the administrator has written nothing", async () => {
    renderPage();

    await screen.findByRole("link", { name: "dana@amberwake.example" });
    expect(document.querySelector("blockquote")).toBeNull();
    expect(screen.getByRole("heading", { name: "What is kept" })).toBeInTheDocument();
  });

  it("names whoever runs the server", async () => {
    renderPage();

    const link = await screen.findByRole("link", { name: "dana@amberwake.example" });
    expect(link).toHaveAttribute("href", "mailto:dana@amberwake.example");
  });

  it("says nobody has said, rather than drawing an empty link", async () => {
    api.fetchPublicPolicies.mockResolvedValue({
      ...AMBERWAKE,
      operator_name: null,
      contact_email: null,
    });
    renderPage();

    expect(
      await screen.findByText("Not said yet: this server’s administrator has not set a contact."),
    ).toBeInTheDocument();
  });

  it("says it could not read the settings rather than guessing at them", async () => {
    api.fetchPublicPolicies.mockRejectedValue(new Error("no such endpoint"));
    renderPage();

    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("This server’s settings would not load");
    // Nothing invented in their place.
    expect(screen.queryByText(/binned/)).not.toBeInTheDocument();
    expect(screen.queryByText(/kept for/)).not.toBeInTheDocument();
    // …including about the operator: "nobody has said" is a fact about an
    // administrator, and a request that never answered is not one.
    expect(screen.getByText("Not known just now: this server’s settings would not load.")).toBeInTheDocument();
    expect(
      screen.queryByText("Not said yet: this server’s administrator has not set a contact."),
    ).not.toBeInTheDocument();
    // …and the rest of the page is still a privacy policy.
    expect(screen.getByRole("heading", { name: "Who can see it" })).toBeInTheDocument();

    api.fetchPublicPolicies.mockResolvedValue(AMBERWAKE);
    await userEvent.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await howLong()).toHaveTextContent("moved to the trash once the session’s summary is approved.");
  });
});

/* Each retention mode renders its own sentence — the feature, mode by mode. */

describe("for how long, read from the server", () => {
  it("audio: binned once the summary is approved", async () => {
    api.fetchPublicPolicies.mockResolvedValue(withRetention({ audio_mode: "trash_after_approval" }));
    renderPage();

    expect(await howLong()).toHaveTextContent(
      "Recordings — moved to the trash once the session’s summary is approved.",
    );
  });

  it("audio: binned on approval, or at the server's limit if nobody approves it (D414)", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({
        audio_mode: "trash_after_approval",
        max_audio_mode: "retain_days",
        max_audio_days: 90,
      }),
    );
    renderPage();

    expect(await howLong()).toHaveTextContent(
      "Recordings — moved to the trash once the session’s summary is approved, or 90 days after the session is transcribed if nobody approves it.",
    );
  });

  it("audio: kept for a number of days, and it says the number", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({ audio_mode: "retain_days", audio_days: 30 }),
    );
    renderPage();

    const list = await howLong();
    expect(list).toHaveTextContent(
      "Recordings — kept for 30 days after the session is transcribed, then moved to the trash.",
    );
    // The thing that must not happen: a server that keeps audio for a month
    // reading like one that bins it the same night.
    expect(list).not.toHaveTextContent("summary is approved");
  });

  it("audio: one day is a day, not 1 days", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({ audio_mode: "retain_days", audio_days: 1 }),
    );
    renderPage();

    expect(await howLong()).toHaveTextContent("kept for 1 day after the session");
  });

  it("audio: kept until somebody removes it", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({ audio_mode: "retain_indefinitely" }),
    );
    renderPage();

    const list = await howLong();
    expect(list).toHaveTextContent(
      "Recordings — kept until somebody removes them. Wayside Table doesn’t remove them on a timer.",
    );
    expect(list).not.toHaveTextContent("binned once");
  });

  it("transcripts: kept while the campaign exists", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({ transcript_mode: "retain_indefinitely" }),
    );
    renderPage();

    expect(await howLong()).toHaveTextContent("Transcripts — kept while the campaign exists.");
  });

  it("transcripts: kept for a number of months, and says what survives them", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({ transcript_mode: "retain_months", transcript_months: 6 }),
    );
    renderPage();

    const list = await howLong();
    expect(list).toHaveTextContent(
      "Transcripts — kept for 6 months, then removed; the summary made from them stays.",
    );
    expect(list).not.toHaveTextContent("while the campaign exists");
  });

  it("says these follow the settings rather than being written here", async () => {
    renderPage();

    await howLong();
    expect(screen.getByText(FOLLOWS_SETTINGS)).toBeInTheDocument();
    expect(screen.getByText(/A campaign’s GM can set a different span/)).toBeInTheDocument();
  });
});

/* The drawing's guarantee, printed only where the server enforces it (D24). */

describe("nobody can keep more", () => {
  it("says it when this server's cap is its default", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({
        audio_mode: "retain_days",
        audio_days: 30,
        max_audio_mode: "retain_days",
        max_audio_days: 30,
        transcript_mode: "retain_months",
        transcript_months: 12,
        max_transcript_mode: "retain_months",
        max_transcript_months: 12,
      }),
    );
    renderPage();

    expect(await screen.findByText(GUARANTEE)).toBeInTheDocument();
    expect(screen.queryByText(/A campaign’s GM can set a different span/)).toBeNull();
  });

  it("does not say it on a server that has set no cap", async () => {
    // The state every server is in until an administrator sets one — and the
    // state in which a GM can keep audio for good however short the default
    // is. Printing the guarantee here is the drift `IS-387` exists to prevent.
    renderPage();

    await howLong();
    expect(screen.queryByText(GUARANTEE)).toBeNull();
    expect(screen.getByText(/A campaign’s GM can set a different span/)).toBeInTheDocument();
  });

  it("does not say it when the cap leaves room above the default", async () => {
    api.fetchPublicPolicies.mockResolvedValue(
      withRetention({
        audio_mode: "retain_days",
        audio_days: 30,
        max_audio_mode: "retain_days",
        max_audio_days: 180,
      }),
    );
    renderPage();

    await howLong();
    expect(screen.queryByText(GUARANTEE)).toBeNull();
  });

  it("is decided by both halves, not one", () => {
    const capped = {
      audio_mode: "trash_after_approval",
      max_audio_mode: "trash_after_approval",
      transcript_mode: "retain_months",
      transcript_months: 6,
      max_transcript_mode: "retain_months",
      max_transcript_months: 6,
    };
    expect(capIsTheDefault(capped)).toBe(true);
    // The words are as much of it as the audio is.
    expect(capIsTheDefault({ ...capped, max_transcript_months: 24 })).toBe(false);
    expect(capIsTheDefault({ ...capped, max_audio_mode: "retain_indefinitely" })).toBe(false);
    // Nothing read from the server is nothing to promise on.
    expect(capIsTheDefault(undefined)).toBe(false);
  });
});

describe("the retention sentences", () => {
  it("say nothing at all for a mode this build has not heard of", () => {
    expect(audioLine({ audio_mode: "beam_into_the_sun" })).toBeNull();
    expect(transcriptLine({ transcript_mode: "beam_into_the_sun" })).toBeNull();
    expect(audioLine(undefined)).toBeNull();
    expect(transcriptLine(undefined)).toBeNull();
  });

  it("say nothing rather than a nonsense span", () => {
    expect(audioLine({ audio_mode: "retain_days", audio_days: 0 })).toBeNull();
    expect(transcriptLine({ transcript_mode: "retain_months", transcript_months: null })).toBeNull();
  });
});
