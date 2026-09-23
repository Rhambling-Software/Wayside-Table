/**
 * Settings → Recording, retention & AI (CAMP-13), with the server stubbed.
 *
 * The weight is on the two things this section is for. **The cap** (D24,
 * `IS-311`, `IS-312`, `CA-073`): all three of its states, "Keep it" offered
 * only where there is no cap, an instance that has never set one behaving
 * exactly as it did, and the server's refusal reaching the reader rather than
 * being clamped away. And **the question a shortening asks** (`IS-313`, D12),
 * including the state a naive build never reaches: nothing old enough, so
 * nothing asked.
 *
 * **Nothing here depends on the wall clock.** Every fixture session is either
 * dated 2019 — older than any window this file sets, and still older in ten
 * years — or has no confirmed time at all, so no assertion can drift between
 * one run and the next. The one "shortening that catches nothing" is a window
 * of 9,000 days over a 2019 session, which is a shortening from "for good"
 * and catches nothing until 2043.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsRecording, {
  audioCutoff,
  capState,
  caughtBy,
  isShorter,
  transcriptCutoff,
} from "./CampaignSettingsRecording.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  updateCampaign: vi.fn(),
  fetchTranscriptionLanguages: vi.fn(),
  fetchCampaignAiSettings: vi.fn(),
  saveCampaignAiSettings: vi.fn(),
  clearCampaignAiSettings: vi.fn(),
  testCampaignLlm: vi.fn(),
  testCampaignAsr: vi.fn(),
  exportCampaign: vi.fn(),
}));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn() }));
const policiesApi = vi.hoisted(() => ({ fetchPublicPolicies: vi.fn() }));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../api/sessions.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...sessionsApi,
}));
vi.mock("../api/policies.js", () => policiesApi);

const CAMPAIGN = "c1";

/** An instance that caps: 30 days / 12 months by default, 180 / 24 at most. */
const CAPS = {
  audio_mode: "retain_days",
  audio_days: 180,
  transcript_mode: "retain_months",
  transcript_months: 24,
};
/** And one that has never set a cap, which is every instance that predates D24. */
const NO_CAP = {
  audio_mode: "retain_indefinitely",
  audio_days: null,
  transcript_mode: "retain_indefinitely",
  transcript_months: null,
};

const policies = (over = {}) => ({
  retention: {
    audio_mode: "retain_days",
    audio_days: 30,
    transcript_mode: "retain_months",
    transcript_months: 12,
    ...over,
  },
});

const campaign = (over = {}) => ({
  id: CAMPAIGN,
  name: "The Amberwake Accord",
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  is_owner: true,
  journal_entry_enabled: true,
  recap_email_enabled: true,
  recap_in_reminder: true,
  players_can_add_loot: true,
  attendance_autofill: "propose",
  transcription_language: "en",
  highlights_max_quotes: 8,
  highlights_in_discord: true,
  audio_retention_mode: "retain_days",
  audio_retention_days: 90,
  transcript_retention_mode: null,
  transcript_retention_months: null,
  retention_caps: CAPS,
  ...over,
});

const aiSettings = (over = {}) => ({
  llm_endpoint_url: "http://10.3.0.28:8090/v1",
  llm_api_key_set: true,
  llm_model: "qwen3.5-32b",
  llm_provider: "llamacpp",
  llm_provider_choices: ["llamacpp", "ollama", "openai"],
  llm_context_tokens: 32768,
  llm_using_instance_default: false,
  asr_endpoint_url: "",
  asr_api_key_set: false,
  asr_provider: "",
  asr_provider_choices: ["whisper", "openai"],
  asr_model: "",
  asr_using_instance_default: true,
  updated_at: "2026-09-01T10:00:00Z",
  overrides_allowed: true,
  ...over,
});

/** Played long ago enough that no window this file sets can spare them. */
const OLD_SESSIONS = [
  { id: "s1", title: "The drowned road", confirmed_time: "2019-03-02T19:00:00Z" },
  { id: "s2", title: "The assayer’s ledger", confirmed_time: "2019-04-06T19:00:00Z" },
  { id: "s3", title: "Kettlebridge", confirmed_time: "2019-05-04T19:00:00Z" },
];
/** A newer campaign: sessions exist, none has been played. */
const UNPLAYED = [{ id: "s9", title: "The first one", confirmed_time: null }];

const broke = (message = "Server error") => Object.assign(new Error(message), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/recording`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/recording" element={<CampaignSettingsRecording />} />
        <Route path="/campaigns/:id" element={<p>This week</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

/** The page is settled once its first control is on screen. */
const settled = () => screen.findByLabelText("Write a journal entry");

// "The instance's" and "Keep for" are choices in **both** retention strips, so
// every query for one says which strip it means. Each strip is one radio
// group with a name of its own, which is what makes that possible.
const audioModes = () =>
  within(screen.getByRole("radiogroup", { name: "How long recordings are kept" }));
const transcriptModes = () =>
  within(screen.getByRole("radiogroup", { name: "How long transcripts are kept" }));

beforeEach(() => {
  localStorage.clear();
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue(campaign());
  api.updateCampaign.mockImplementation(async (_id, body) => campaign(body));
  api.fetchTranscriptionLanguages.mockResolvedValue([
    { code: "en", name: "English" },
    { code: "fr", name: "Français" },
  ]);
  api.fetchCampaignAiSettings.mockResolvedValue(aiSettings());
  api.saveCampaignAiSettings.mockImplementation(async () => aiSettings());
  api.clearCampaignAiSettings.mockResolvedValue(undefined);
  api.testCampaignLlm.mockResolvedValue({ ok: true, elapsed_ms: 240, provider: "llamacpp", gaps: [] });
  api.testCampaignAsr.mockResolvedValue({ ok: true, elapsed_ms: 1400, provider: "whisper", gaps: [] });
  api.exportCampaign.mockResolvedValue(undefined);
  sessionsApi.fetchSessions.mockResolvedValue(OLD_SESSIONS);
  policiesApi.fetchPublicPolicies.mockResolvedValue(policies());
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The pure parts ───────────────────────────────────────────────────────── */

describe("Recording · retention is a pair, not a number", () => {
  const NOW = Date.UTC(2026, 8, 23);

  it("orders the three audio modes the way the server does", () => {
    const bin = audioCutoff("trash_after_processing", null, NOW);
    const days = audioCutoff("retain_days", 30, NOW);
    const forGood = audioCutoff("retain_indefinitely", null, NOW);
    // Later cutoff = less kept.
    expect(bin).toBeGreaterThan(days);
    expect(forGood).toBeNull();
    expect(isShorter(forGood, days)).toBe(true);
    expect(isShorter(days, bin)).toBe(true);
    expect(isShorter(bin, days)).toBe(false);
    expect(isShorter(days, forGood)).toBe(false);
  });

  it("counts a change of mode as a shortening, not only a smaller number", () => {
    // 90 days to "bin it once transcribed" is the same number of days and a
    // much shorter life.
    expect(
      isShorter(audioCutoff("retain_days", 90, NOW), audioCutoff("trash_after_processing", 90, NOW)),
    ).toBe(true);
  });

  it("puts a longer window in months above a shorter one", () => {
    expect(
      isShorter(transcriptCutoff("retain_months", 12, NOW), transcriptCutoff("retain_months", 3, NOW)),
    ).toBe(true);
    expect(transcriptCutoff("retain_indefinitely", null, NOW)).toBeNull();
  });

  it("catches only sessions that have been played and are past the cutoff", () => {
    const cutoff = Date.UTC(2019, 3, 15);
    expect(caughtBy(OLD_SESSIONS, cutoff).map((s) => s.id)).toEqual(["s2", "s1"]);
    expect(caughtBy(UNPLAYED, cutoff)).toEqual([]);
    expect(caughtBy(OLD_SESSIONS, null)).toEqual([]);
  });

  it("knows the three states a side can be in (IS-312)", () => {
    expect(capState("", "", "retain_days", 180)).toBe("default");
    expect(capState("retain_days", 90, "retain_days", 180)).toBe("own");
    expect(capState("retain_days", 180, "retain_days", 180)).toBe("cap");
    // The cap's own mode, with nothing to compare: at it.
    expect(capState("retain_indefinitely", null, "retain_indefinitely", null)).toBe("cap");
  });
});

/* ── Whose section it is ──────────────────────────────────────────────────── */

describe("Recording · whose section it is", () => {
  it("is not offered to a player at all — not greyed, absent", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false }));
    renderPage();

    expect(await screen.findByText("Not for you")).toBeInTheDocument();
    expect(screen.queryByLabelText("Write a journal entry")).toBeNull();
    expect(screen.queryByLabelText("Days to keep recordings")).toBeNull();
  });
});

/* ── After a session ──────────────────────────────────────────────────────── */

describe("Recording · after a session", () => {
  it("is the four switches, who was there, the language and the quotes", async () => {
    renderPage();

    expect(await screen.findByLabelText("Write a journal entry")).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(screen.getByLabelText("Email everyone a recap")).toBeInTheDocument();
    expect(screen.getByLabelText("Open the next session with “previously on”")).toBeInTheDocument();
    expect(screen.getByLabelText("Players can add loot and XP")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Suggest it to me" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await waitFor(() => expect(screen.getByLabelText("Spoken at the table")).toHaveValue("en"));
    expect(screen.getByLabelText("Quotes kept per session")).toHaveValue(8);
    expect(screen.getByLabelText("Put one in the Discord recap")).toBeInTheDocument();
  });

  it("says “previously on” is skipped until something has been approved (CA-069)", async () => {
    renderPage();
    await settled();
    expect(
      screen.getByText(/Skipped until a session has been approved/),
    ).toBeInTheDocument();
  });

  it("sends what the form holds, and nothing another section owns", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByLabelText("Email everyone a recap"));
    await user.click(screen.getByRole("radio", { name: "Fill it in" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    const [, body] = api.updateCampaign.mock.calls[0];
    expect(body).toMatchObject({
      journal_entry_enabled: true,
      recap_email_enabled: false,
      attendance_autofill: "auto_apply",
      transcription_language: "en",
      highlights_max_quotes: 8,
      audio_retention_mode: "retain_days",
      audio_retention_days: 90,
      transcript_retention_mode: null,
    });
    expect(Object.keys(body)).not.toContain("discord_webhook_url");
    expect(Object.keys(body)).not.toContain("name");
  });

  // J1 found the same fault on Discord (#729): re-reading the campaign after a
  // save went back through "Loading…", took the form down and drew a fresh
  // one — so "Saved" was gone before anybody could read it. The re-read here
  // takes as long as a real request; resolved at once, it lands in the same
  // render as its own start and the fault never shows.
  it("still says Saved once the campaign has been re-read behind it", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByLabelText("Email everyone a recap"));
    let land;
    api.fetchCampaign.mockImplementation(
      () =>
        new Promise((resolve) => {
          land = () => resolve(campaign({ recap_email_enabled: false }));
        }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(land).toBeTypeOf("function"));
    await act(async () => land());

    expect(await screen.findByText("Saved")).toBeInTheDocument();
    await act(async () => {});
    expect(screen.getByText("Saved")).toBeInTheDocument();
  });

  it("asks nothing when nothing about retention changed", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByLabelText("Email everyone a recap"));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    // No session list is fetched for a toggle.
    expect(sessionsApi.fetchSessions).not.toHaveBeenCalled();
  });
});

/* ── The cap ──────────────────────────────────────────────────────────────── */

describe("Recording · the cap, in each of its states (IS-312)", () => {
  it("names the instance's own and the room above it while using its own value", async () => {
    renderPage();
    await settled();

    expect(await screen.findByText(/This instance keeps recordings/)).toHaveTextContent(
      "This instance keeps recordings 30 days. A campaign may keep its own for up to 180 days.",
    );
  });

  it("names no number at all until the instance has answered with one", async () => {
    // A sentence naming a default nobody has answered with yet is the one
    // thing this line must not do. The cap is on the campaign payload, so it
    // carries the row on its own in the meantime.
    policiesApi.fetchPublicPolicies.mockReturnValue(new Promise(() => {}));
    renderPage();
    await settled();

    // Both rows say it, of their own side, so this asks the audio row.
    const hint = screen.getByText("Recordings").closest(".ret").querySelector(".form__hint");
    expect(hint).toHaveTextContent("A campaign may keep its own for up to 180 days.");
    expect(hint.textContent).not.toContain("This instance keeps recordings");
  });

  it("says it is using the instance's, and the room it would have", async () => {
    api.fetchCampaign.mockResolvedValue(
      campaign({ audio_retention_mode: null, audio_retention_days: null }),
    );
    renderPage();
    await settled();

    expect(await screen.findByText(/Using this instance’s:/)).toHaveTextContent(
      "Using this instance’s: 30 days. A campaign may keep its own for up to 180 days.",
    );
    expect(audioModes().getByRole("radio", { name: "The instance’s" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  it("says where the ceiling is, and who can raise it, at the cap", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ audio_retention_days: 180 }));
    renderPage();
    await settled();

    const hint = (await screen.findByText(/180 days is as long as it allows/)).closest(
      ".form__hint",
    );
    expect(hint).toHaveTextContent("an administrator can raise that");
    // And it is not the "room above you" wording, which would be false here.
    expect(hint.textContent).not.toContain("for up to");
  });

  it("reaches the cap state from a number the GM types, not only from the stored one", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "180");

    expect(await screen.findByText(/180 days is as long as it allows/)).toBeInTheDocument();
  });
});

describe("Recording · Keep it, where there is no cap (CA-073)", () => {
  it("is not offered at all while the instance caps this side", async () => {
    renderPage();
    await settled();

    expect(audioModes().getByRole("radio", { name: "The instance’s" })).toBeInTheDocument();
    expect(audioModes().getByRole("radio", { name: "Bin it once transcribed" })).toBeInTheDocument();
    // Not disabled — absent. An instance with a cap must not offer keeping
    // audio for good as though it would work.
    expect(audioModes().queryByRole("radio", { name: "Keep it" })).toBeNull();
    expect(transcriptModes().queryByRole("radio", { name: "Keep them" })).toBeNull();
  });

  it("is the fourth choice on an instance that has never set one", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ retention_caps: NO_CAP }));
    policiesApi.fetchPublicPolicies.mockResolvedValue(
      policies({ transcript_mode: "retain_indefinitely", transcript_months: null }),
    );
    renderPage();
    await settled();

    expect(audioModes().getByRole("radio", { name: "Keep it" })).toBeInTheDocument();
    expect(transcriptModes().getByRole("radio", { name: "Keep them" })).toBeInTheDocument();
    expect(
      screen.getAllByText(/sets no limit on how long a campaign may keep its own/).length,
    ).toBeGreaterThan(0);
  });

  it("changes nothing for an instance with no cap — every mode stays reachable", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(campaign({ retention_caps: NO_CAP }));
    renderPage();
    await settled();

    await user.click(audioModes().getByRole("radio", { name: "Keep it" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1]).toMatchObject({
      audio_retention_mode: "retain_indefinitely",
      audio_retention_days: null,
    });
    // Keeping it for good takes nothing, so there is nothing to ask about.
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("Recording · the server refuses an over-cap override (D24)", () => {
  it("shows the refusal, naming the cap, rather than clamping it away", async () => {
    const user = userEvent.setup();
    // A 400, as `update_campaign` sends it: the server's own sentence for a
    // person, which is shown (a 500's would not be — SH-7, CA-003).
    api.updateCampaign.mockRejectedValue(
      Object.assign(
        new Error(
          "A campaign cannot keep recordings longer than this instance allows: it keeps them for 180 days. An administrator can raise that.",
        ),
        { status: 400 },
      ),
    );
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "365");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText(/A campaign cannot keep recordings longer than this instance allows/),
    ).toBeInTheDocument();
    // What the GM typed is still what the GM typed.
    expect(screen.getByLabelText("Days to keep recordings")).toHaveValue(365);
  });
});

describe("Recording · transcripts (CA-074)", () => {
  it("says there is no bin behind a deleted one", async () => {
    renderPage();
    await settled();
    expect(
      screen.getByText(/There is no bin behind a deleted transcript, the way there is for audio\./),
    ).toBeInTheDocument();
  });

  it("sends the months only in the mode that has them", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "6");
    await user.click(screen.getByRole("button", { name: "Save" }));

    // A shortening from the instance's 12 months to 6, so it asks first.
    await user.click(await screen.findByRole("button", { name: "Keep for 6 months" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1]).toMatchObject({
      transcript_retention_mode: "retain_months",
      transcript_retention_months: 6,
    });
  });
});

/* ── The question a shortening asks ───────────────────────────────────────── */

describe("Recording · shortening asks first (IS-313, D12)", () => {
  it("counts what it would catch, and says the transcripts are not touched", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const ask = await screen.findByRole("dialog", { name: "Keep recordings for 30 days?" });
    expect(ask).toHaveTextContent("Recordings: 3 sessions");
    expect(ask).toHaveTextContent(/goes to the bin for a week, with three days’ warning/);
    expect(ask).toHaveTextContent("The transcripts are not touched.");
    // Nothing is written until the question is answered.
    expect(api.updateCampaign).not.toHaveBeenCalled();

    await user.click(within(ask).getByRole("button", { name: "Keep for 30 days" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
  });

  it("leads with the transcripts when both are shortened, and arms the danger button", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const ask = await screen.findByRole("dialog", { name: "Shorten both?" });
    expect(ask).toHaveTextContent("Transcripts: 3 sessions’ go for good");
    expect(ask).toHaveTextContent("There is no bin behind a transcript.");
    expect(ask).toHaveTextContent("Recordings: 3 sessions");
    expect(within(ask).getByRole("button", { name: "Shorten both" })).toHaveClass("btn--danger");
  });

  it("names the sessions it would take, not only how many", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const ask = await screen.findByRole("dialog");
    expect(ask).toHaveTextContent("Kettlebridge");
    expect(ask).toHaveTextContent("The drowned road");
  });

  it("offers a copy before the irreversible side goes", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const ask = await screen.findByRole("dialog");
    await user.click(within(ask).getByRole("button", { name: /Export the campaign/ }));
    await waitFor(() => expect(api.exportCampaign).toHaveBeenCalledWith(CAMPAIGN, "The Amberwake Accord"));
  });

  it("offers no copy when only the audio is affected — it has a bin behind it", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const ask = await screen.findByRole("dialog");
    expect(within(ask).queryByRole("button", { name: /Export the campaign/ })).toBeNull();
    expect(within(ask).getByRole("button", { name: "Keep for 30 days" })).not.toHaveClass(
      "btn--danger",
    );
  });

  it("changes nothing on Cancel", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const ask = await screen.findByRole("dialog");
    await user.click(within(ask).getByRole("button", { name: "Cancel" }));
    expect(api.updateCampaign).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Days to keep recordings")).toHaveValue(30);
  });

  it("asks nothing when the window gets longer", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "120");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("asks nothing when nothing is old enough, and says why nothing went", async () => {
    const user = userEvent.setup();
    // Using the instance's, which keeps audio for good here: any window at all
    // is a shortening, and a 9,000-day one still catches nothing.
    api.fetchCampaign.mockResolvedValue(
      campaign({
        audio_retention_mode: null,
        audio_retention_days: null,
        retention_caps: NO_CAP,
      }),
    );
    policiesApi.fetchPublicPolicies.mockResolvedValue(
      policies({ audio_mode: "retain_indefinitely", audio_days: null }),
    );
    renderPage();
    await settled();

    await user.click(audioModes().getByRole("radio", { name: "Keep for" }));
    const days = screen.getByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "9000");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      await screen.findByText("Nothing this campaign holds is that old yet, so nothing goes."),
    ).toBeInTheDocument();
  });

  it("treats a campaign that has played nothing the same way", async () => {
    const user = userEvent.setup();
    sessionsApi.fetchSessions.mockResolvedValue(UNPLAYED);
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("changes nothing when the list of sessions would not load", async () => {
    const user = userEvent.setup();
    sessionsApi.fetchSessions.mockRejectedValue(broke());
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText(/the list of sessions would not load/),
    ).toBeInTheDocument();
    expect(api.updateCampaign).not.toHaveBeenCalled();
  });
});

/* ── The models ───────────────────────────────────────────────────────────── */

describe("Recording · the models, while they are still coming (CA-076)", () => {
  it("says the AI settings are loading", async () => {
    api.fetchCampaignAiSettings.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading AI settings…")).toBeInTheDocument();
  });
});

describe("Recording · switched off instance-wide (D25, IS-314, AD-075, #777)", () => {
  it("shows no panel at all when nothing was ever set up here", async () => {
    api.fetchCampaignAiSettings.mockResolvedValue(
      aiSettings({
        overrides_allowed: false,
        llm_endpoint_url: "",
        llm_model: "",
        llm_api_key_set: false,
        llm_using_instance_default: true,
        asr_endpoint_url: "",
        asr_model: "",
        asr_api_key_set: false,
        asr_using_instance_default: true,
      }),
    );
    renderPage();
    await settled();
    await screen.findByRole("heading", { name: "The models that do the work" });

    expect(screen.queryByText("Turned off for this instance")).toBeNull();
    expect(screen.queryByLabelText("Where the summariser runs")).toBeNull();
    // The GET is still made — reading is allowed while the switch is off.
    expect(api.fetchCampaignAiSettings).toHaveBeenCalled();
  });

  it("names what is kept, and never a key's value, once something was set up here", async () => {
    api.fetchCampaignAiSettings.mockResolvedValue(aiSettings({ overrides_allowed: false }));
    renderPage();
    await settled();

    expect(await screen.findByText("Turned off for this instance")).toBeInTheDocument();
    const said = screen.getByText(/An administrator has turned per-campaign AI providers off/);
    expect(said).toHaveTextContent("What you set is kept");
    expect(said).toHaveTextContent(/applies again the moment that switch goes back on/);
    // The address and model the fixture carries.
    expect(screen.getByText(/http:\/\/10\.3\.0\.28:8090\/v1/)).toBeInTheDocument();
    expect(screen.getByText(/qwen3\.5-32b/)).toBeInTheDocument();
    // A key is noted as present, never shown.
    expect(screen.getByText(/a key is stored/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/sk-|api[_-]?key.{0,20}[:=]\s*\S/i);
    // No editable form at all while the switch is off.
    expect(screen.queryByLabelText("Where the summariser runs")).toBeNull();
  });

  it("says so once when an administrator turns it back on", async () => {
    api.fetchCampaignAiSettings.mockResolvedValue(aiSettings({ overrides_allowed: false }));
    const first = render(
      <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/recording`]}>
        <Routes>
          <Route
            path="/campaigns/:id/settings/recording"
            element={<CampaignSettingsRecording />}
          />
        </Routes>
      </MemoryRouter>,
    );
    await screen.findByText("Turned off for this instance");
    first.unmount();

    api.fetchCampaignAiSettings.mockResolvedValue(aiSettings({ overrides_allowed: true }));
    renderPage();

    expect(await screen.findByText("Per-campaign providers are on again")).toBeInTheDocument();
    expect(
      screen.getByText(/back in use, as you left it\. Nothing had to be set up again\./),
    ).toBeInTheDocument();
  });

  it("says nothing of the sort to a campaign that never saw it off", async () => {
    renderPage();
    await screen.findByLabelText("Where the summariser runs");
    expect(screen.queryByText("Per-campaign providers are on again")).toBeNull();
  });
});

describe("Recording · whose models each half is using (CA-077, CA-084)", () => {
  it("says it per side, because half of one and half of the other is ordinary", async () => {
    renderPage();

    await screen.findByLabelText("Where the summariser runs");
    const llm = screen.getByRole("heading", { name: "Summaries, recaps and wiki drafts" }).closest(".spread");
    const asr = screen.getByRole("heading", { name: "Turning speech into text" }).closest(".spread");
    expect(within(llm).getByText("This campaign’s own")).toBeInTheDocument();
    expect(within(asr).getByText("The instance’s")).toBeInTheDocument();
  });

  it("warns that the players' voices go wherever the transcriber points (CA-085)", async () => {
    renderPage();
    expect(
      await screen.findByText("Every recording this campaign makes is uploaded to this address."),
    ).toBeInTheDocument();
  });
});

describe("Recording · testing a provider (CA-083, CA-089)", () => {
  it("has no Test at all on the side that is the instance's", async () => {
    renderPage();

    await screen.findByLabelText("Where the summariser runs");
    // The summariser is this campaign's own, so it has one.
    expect(screen.getByRole("button", { name: "Test it" })).toBeInTheDocument();
    // The transcriber is the instance's — you cannot test somebody else's key,
    // and the route refuses it, so there is no button rather than a dead one.
    expect(screen.queryByRole("button", { name: "Test the transcriber" })).toBeNull();
  });

  it("says it answered, and that it does everything asked of it", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test it" }));
    expect(
      await screen.findByText(/Answered in 240 ms · llamacpp · does everything this campaign asks of it/),
    ).toBeInTheDocument();
  });

  it("gives the server's own reason when it would not answer", async () => {
    const user = userEvent.setup();
    api.testCampaignLlm.mockResolvedValue({
      ok: false,
      error: "Could not reach it — the connection was refused after 5 s.",
      gaps: [],
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test it" }));
    expect(
      await screen.findByText(/the connection was refused after 5 s\./),
    ).toBeInTheDocument();
  });

  it("names each gap when it answered but cannot do everything", async () => {
    const user = userEvent.setup();
    api.testCampaignLlm.mockResolvedValue({
      ok: true,
      elapsed_ms: 310,
      provider: "ollama",
      gaps: [
        {
          code: "schema_not_enforced",
          title: "The model is not held to the format Quest Board asks for",
          consequence: "Wiki drafts are read back out of whatever the model wrote.",
        },
        {
          code: "window_needs_chunking",
          title: "A typical session is summarised in 2 passes, not one",
          consequence: "It costs two calls instead of one.",
        },
      ],
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test it" }));
    expect(
      await screen.findByText(/2 things this campaign asks for it cannot do/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The model is not held to the format Quest Board asks for"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("A typical session is summarised in 2 passes, not one"),
    ).toBeInTheDocument();
  });

  it("offers the transcriber its own Test once it is the campaign's own", async () => {
    api.fetchCampaignAiSettings.mockResolvedValue(
      aiSettings({
        asr_endpoint_url: "http://10.3.0.28:9000",
        asr_using_instance_default: false,
        asr_api_key_set: true,
        asr_model: "large-v3",
      }),
    );
    renderPage();
    expect(
      await screen.findByRole("button", { name: "Test the transcriber" }),
    ).toBeInTheDocument();
  });
});

describe("Recording · the keys (CA-079, CA-086)", () => {
  it("never shows one, and says one is set", async () => {
    renderPage();

    const key = await screen.findByLabelText("Summariser key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(
      screen.getByText(/A key is set\. It is never shown again, and nobody else can read it/),
    ).toBeInTheDocument();
  });

  it("removes the summariser's, as its own gesture", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(api.saveCampaignAiSettings).toHaveBeenCalled());
    expect(api.saveCampaignAiSettings.mock.calls[0][1]).toMatchObject({
      clear_llm_key: true,
      llm_api_key: "",
    });
  });

  it("has nothing of the transcriber's to remove while it has no key (CA-086)", async () => {
    renderPage();
    await screen.findByLabelText("Transcriber key");
    expect(screen.queryByRole("button", { name: "Remove the transcriber key" })).toBeNull();
    expect(screen.getByText("Never shown again once saved.")).toBeInTheDocument();
  });

  it("offers the transcriber its own remove once it has one (CA-086)", async () => {
    api.fetchCampaignAiSettings.mockResolvedValue(
      aiSettings({
        asr_api_key_set: true,
        asr_endpoint_url: "http://10.3.0.28:9000",
        asr_using_instance_default: false,
      }),
    );
    renderPage();
    expect(
      await screen.findByRole("button", { name: "Remove the transcriber key" }),
    ).toBeInTheDocument();
  });
});

describe("Recording · saving the models (CA-090, CA-091)", () => {
  it("sends both halves, with the window as a number", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save the models" }));
    await waitFor(() => expect(api.saveCampaignAiSettings).toHaveBeenCalled());
    expect(api.saveCampaignAiSettings.mock.calls[0][1]).toMatchObject({
      llm_endpoint_url: "http://10.3.0.28:8090/v1",
      llm_model: "qwen3.5-32b",
      llm_context_tokens: 32768,
      asr_endpoint_url: "",
    });
  });

  it("says it is saving, then that it saved", async () => {
    const user = userEvent.setup();
    let release;
    api.saveCampaignAiSettings.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve(aiSettings());
      }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save the models" }));
    expect(await screen.findByRole("button", { name: /Saving…/ })).toHaveAttribute(
      "aria-busy",
      "true",
    );

    release();
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("says it was not saved, and that nothing was changed", async () => {
    const user = userEvent.setup();
    api.saveCampaignAiSettings.mockRejectedValue(broke("That endpoint was rejected."));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save the models" }));
    expect(await screen.findByText(/Not saved — That endpoint was rejected\./)).toBeInTheDocument();
  });

  it("clears both sides, keys included, and reads back what is left", async () => {
    const user = userEvent.setup();
    api.fetchCampaignAiSettings
      .mockResolvedValueOnce(aiSettings())
      .mockResolvedValue(
        aiSettings({
          llm_endpoint_url: "",
          llm_api_key_set: false,
          llm_model: "",
          llm_using_instance_default: true,
        }),
      );
    renderPage();

    await user.click(
      await screen.findByRole("button", { name: "Clear both and use the instance’s" }),
    );
    await waitFor(() => expect(api.clearCampaignAiSettings).toHaveBeenCalledWith(CAMPAIGN));
    await waitFor(() =>
      expect(screen.getByLabelText("Where the summariser runs")).toHaveValue(""),
    );
    // Nothing of this campaign's is left to test.
    expect(screen.queryByRole("button", { name: "Test it" })).toBeNull();
  });

  it("says the AI settings could not be read, without claiming anything changed (#777)", async () => {
    // A network error leaves no answer to read "off" from at all, so this is
    // the one case the old merged wording is kept for.
    api.fetchCampaignAiSettings.mockRejectedValue(broke());
    renderPage();

    const said = await screen.findByText(/This campaign’s AI settings could not be read just now/);
    expect(said).toHaveTextContent(/Anything set here is kept/);
    expect(said).toHaveTextContent(/Nothing has been lost/);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
