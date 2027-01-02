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
 * **What a change would take is the server's answer (#778).** The page asks
 * `GET …/retention-preview` — the sweep's own selection — so here that is a
 * stub standing in for the sweep, and the tests are about what the page does
 * with its answer: says it exactly, names what it names, asks only about the
 * side that changed, and shows an over-cap refusal before anyone saves.
 *
 * **Nothing here depends on the wall clock.** The stub's sessions are dated
 * 2019 and its answer depends only on the pair it is asked about, never on
 * today's date.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { useCampaignAi } from "../hooks/useCampaignAi.js";
import CampaignSettingsRecording, {
  audioCutoff,
  capState,
  isShorter,
  namesOf,
  retentionProposal,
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
  previewRetention: vi.fn(),
  fetchAiFeatures: vi.fn(),
  setAiFeatures: vi.fn(),
}));
const policiesApi = vi.hoisted(() => ({ fetchPublicPolicies: vi.fn() }));
const recordingTestsApi = vi.hoisted(() => ({
  fetchRecordingTests: vi.fn(() => Promise.resolve([])),
}));
const auth = vi.hoisted(() => ({ user: { id: "u-dana", display_name: "Dana Whitlock", is_admin: false } }));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../api/policies.js", () => policiesApi);
// Test the bot (CAMP-13) mounts inside this page's first section; this suite
// is about the retention form beside it, so its own server is stubbed quiet
// rather than mocked in full.
vi.mock("../api/recordingTests.js", () => recordingTestsApi);
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

const CAMPAIGN = "c1";

/** `GET /api/campaigns/transcription-languages`, as `list_transcription_languages` answers. */
const LANGUAGES = {
  detect: { value: null, label: "Detect automatically", description: "Established once per session." },
  languages: [
    { code: "en", name: "English" },
    { code: "fr", name: "Français" },
  ],
};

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
  ai_enabled: true,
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

/** What the server says a window would take, newest first, as it sends it. */
const CAUGHT = [
  { id: "s3", title: "Kettlebridge", date: "2019-05-04T19:00:00Z" },
  { id: "s2", title: "The assayer’s ledger", date: "2019-04-06T19:00:00Z" },
  { id: "s1", title: "The drowned road", date: "2019-03-02T19:00:00Z" },
];
const NOTHING = { audio: [], transcripts: [], bin_days: 7 };

/**
 * A stand-in for the sweep: a window of 60 days or less, binning on approval,
 * or 12 months or less reaches the three 2019 sessions above; anything longer
 * reaches nothing. It answers from the pair alone — never from today's date.
 */
function sweepStandIn(_campaignId, pair) {
  const audio =
    pair.audio_mode === "trash_after_approval" ||
    (pair.audio_mode === "retain_days" && pair.audio_days <= 60);
  const words = pair.transcript_mode === "retain_months" && pair.transcript_months <= 12;
  return Promise.resolve({
    audio: audio ? CAUGHT : [],
    transcripts: words ? CAUGHT : [],
    // How long the instance's bin keeps either (#680).
    bin_days: 7,
  });
}

const broke = (message = "Server error") => Object.assign(new Error(message), { status: 500 });
const refused = (message) => Object.assign(new Error(message), { status: 400 });
const CAP_REFUSAL =
  "A campaign cannot keep recordings longer than this instance allows: it keeps them for 180 days. An administrator can raise that.";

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
const settled = () => screen.findByLabelText("Email everyone a recap");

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
  // The server's own shape (`GET /api/campaigns/transcription-languages`):
  // an object with the list under `languages`, never a bare array. This stub
  // used to be a bare array, which is how R1-5 reached dev.
  api.fetchTranscriptionLanguages.mockResolvedValue(LANGUAGES);
  api.fetchCampaignAiSettings.mockResolvedValue(aiSettings());
  api.saveCampaignAiSettings.mockImplementation(async () => aiSettings());
  api.clearCampaignAiSettings.mockResolvedValue(undefined);
  api.testCampaignLlm.mockResolvedValue({ ok: true, elapsed_ms: 240, provider: "llamacpp", gaps: [] });
  api.testCampaignAsr.mockResolvedValue({ ok: true, elapsed_ms: 1400, provider: "whisper", gaps: [] });
  api.exportCampaign.mockResolvedValue(undefined);
  api.previewRetention.mockImplementation(sweepStandIn);
  policiesApi.fetchPublicPolicies.mockResolvedValue(policies());
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The pure parts ───────────────────────────────────────────────────────── */

describe("Recording · retention is a pair, not a number", () => {
  const NOW = Date.UTC(2026, 8, 23);

  it("orders the three audio modes the way the server does", () => {
    const bin = audioCutoff("trash_after_approval", null, NOW);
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
    // 90 days to "bin it once approved" is the same number of days and a
    // much shorter life.
    expect(
      isShorter(audioCutoff("retain_days", 90, NOW), audioCutoff("trash_after_approval", 90, NOW)),
    ).toBe(true);
  });

  it("puts a longer window in months above a shorter one", () => {
    expect(
      isShorter(transcriptCutoff("retain_months", 12, NOW), transcriptCutoff("retain_months", 3, NOW)),
    ).toBe(true);
    expect(transcriptCutoff("retain_indefinitely", null, NOW)).toBeNull();
  });

  it("asks about exactly the four fields a save would send", () => {
    expect(
      retentionProposal({
        audioMode: "retain_days",
        audioDays: "30",
        transcriptMode: "",
        transcriptMonths: "12",
      }),
    ).toEqual({
      audio_mode: "retain_days",
      audio_days: 30,
      transcript_mode: null,
      // A number left in a box the mode does not use is not sent.
      transcript_months: null,
    });
  });

  it("names a few sessions as a sentence, and counts the rest", () => {
    expect(namesOf(CAUGHT)).toBe("Kettlebridge, The assayer’s ledger and The drowned road");
    expect(namesOf(CAUGHT.slice(0, 1))).toBe("Kettlebridge");
    const many = Array.from({ length: 9 }, (_, i) => ({ id: `m${i}`, title: `Night ${i + 1}` }));
    expect(namesOf(many)).toBe("Night 1, Night 2, Night 3, Night 4, Night 5 and 4 more");
    expect(namesOf([{ id: "u", title: null, date: null }])).toBe("an untitled session");
  });

  it("knows the three states a side can be in (IS-312)", () => {
    expect(capState("", "", "retain_days", 180)).toBe("default");
    expect(capState("retain_days", 90, "retain_days", 180)).toBe("own");
    expect(capState("retain_days", 180, "retain_days", 180)).toBe("cap");
    // "Keep forever" is no cap, so nothing is held at it.
    expect(capState("retain_indefinitely", null, "retain_indefinitely", null)).toBe("own");
  });
});

/* ── Whose section it is ──────────────────────────────────────────────────── */

describe("Recording · whose section it is", () => {
  it("is not offered to a player at all — not greyed, absent", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false }));
    renderPage();

    expect(await screen.findByText("Not for you")).toBeInTheDocument();
    expect(screen.queryByLabelText("Email everyone a recap")).toBeNull();
    expect(screen.queryByLabelText("Days to keep recordings")).toBeNull();
  });
});

/* ── After a session ──────────────────────────────────────────────────────── */

/* ── R1-5: the page crashed on dev (#729) ─────────────────────────────────── */

describe("Recording · the language list, as the server sends it (R1-5)", () => {
  // "K.map is not a function": the page mapped over the whole response, an
  // object, and the throw took the route down rather than one section.
  it("offers the server's languages, read from under `languages`", async () => {
    renderPage();
    await settled();
    const select = screen.getByLabelText("Spoken at the table");
    await waitFor(() =>
      expect(within(select).getByRole("option", { name: "Français" })).toBeInTheDocument(),
    );
    expect(within(select).getByRole("option", { name: "Work it out" })).toBeInTheDocument();
  });

  it("offers only “Work it out” when the answer holds no list", async () => {
    api.fetchTranscriptionLanguages.mockResolvedValue({ detail: "Upstream said no" });
    renderPage();
    await settled();
    const select = screen.getByLabelText("Spoken at the table");
    expect(within(select).getAllByRole("option")).toHaveLength(1);
    expect(screen.getByRole("radiogroup", { name: "How long recordings are kept" })).toBeInTheDocument();
  });

  // The second bug: the section's boundary was there, but the section's
  // contents were drawn by the form above it, so a throw in them was the
  // form's throw and went past the boundary to the route.
  it("fails one section alone when something inside it cannot be drawn", async () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    api.fetchTranscriptionLanguages.mockResolvedValue({ languages: [null] });
    renderPage();

    expect(await screen.findByText("Wayside Table couldn’t show After a session")).toBeInTheDocument();
    expect(screen.getByRole("radiogroup", { name: "How long recordings are kept" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save recording settings" })).toBeInTheDocument();
    quiet.mockRestore();
  });
});

describe("Recording · starting a recording (IS-440, D123)", () => {
  it("shows the campaign's window, 30 by default", async () => {
    renderPage();
    await settled();
    expect(screen.getByLabelText("How early recording can start")).toHaveValue(30);
    expect(screen.getByRole("heading", { name: /Starting a recording/ })).toBeInTheDocument();
  });

  it("shows a window the campaign has set, and saves a new one", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(campaign({ recording_start_window_minutes: 90 }));
    renderPage();
    await settled();
    const field = screen.getByLabelText("How early recording can start");
    expect(field).toHaveValue(90);
    await user.clear(field);
    await user.type(field, "0");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1]).toMatchObject({ recording_start_window_minutes: 0 });
  });

  it("shows the chime on by default, and on when an older backend says nothing", async () => {
    renderPage();
    await settled();
    expect(screen.getByRole("switch", { name: "Play a chime in the voice channel" })).toBeChecked();
  });

  it("shows the chime off when the campaign says so", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ recording_chime: false }));
    renderPage();
    await settled();
    expect(
      screen.getByRole("switch", { name: "Play a chime in the voice channel" }),
    ).not.toBeChecked();
  });

  it("saves the chime turned off", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();
    await user.click(screen.getByRole("switch", { name: "Play a chime in the voice channel" }));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1]).toMatchObject({ recording_chime: false });
  });

  it("refuses a window outside 0–1440 before anything is sent", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();
    const field = screen.getByLabelText("How early recording can start");
    await user.clear(field);
    await user.type(field, "2000");
    fireEvent.submit(field.closest("form"));
    expect(await screen.findByText("A whole number of minutes, from 0 to 1440.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(api.updateCampaign).not.toHaveBeenCalled();
  });
});

describe("Recording · after a session", () => {
  it("is the three switches, who was there, the language and the quotes", async () => {
    renderPage();

    expect(await screen.findByLabelText("Email everyone a recap")).toBeInTheDocument();
    // The journal entry stopped (D98), so its switch is gone.
    expect(screen.queryByLabelText("Write a journal entry")).toBeNull();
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
      screen.getByText(/Wayside Table skips this until a GM approves a session/),
    ).toBeInTheDocument();
  });

  it("sends what was changed, and nothing another section owns", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByLabelText("Email everyone a recap"));
    await user.click(screen.getByRole("radio", { name: "Fill it in" }));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    const [, body] = api.updateCampaign.mock.calls[0];
    // Only what was changed: another GM may have saved the rest meanwhile (#1633).
    expect(body).toEqual({ recap_email_enabled: false, attendance_autofill: "auto_apply" });
    expect(Object.keys(body)).not.toContain("discord_webhook_url");
    // Not shown any more (D98), so not re-sent either: whatever it holds stays.
    expect(Object.keys(body)).not.toContain("journal_entry_enabled");
    expect(Object.keys(body)).not.toContain("name");
    // Retention nobody touched is not re-sent (#778): see the next test.
    expect(Object.keys(body).filter((k) => k.includes("retention"))).toEqual([]);
  });

  it("saves a toggle on a campaign kept above a cap set after it (#778)", async () => {
    const user = userEvent.setup();
    // Keeping recordings for good, stored before the instance capped at 180
    // days — a preference D24 keeps on purpose. The stand-in server refuses
    // that value if it is sent, as a server that checked every present field
    // used to.
    api.fetchCampaign.mockResolvedValue(
      campaign({ audio_retention_mode: "retain_indefinitely", audio_retention_days: null }),
    );
    api.updateCampaign.mockImplementation(async (_id, body) => {
      if (body.audio_retention_mode === "retain_indefinitely") throw refused(CAP_REFUSAL);
      return campaign({ audio_retention_mode: "retain_indefinitely", ...body });
    });
    renderPage();

    await user.click(await screen.findByLabelText("Email everyone a recap"));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    expect(await screen.findByText("Wayside Table saved the recording settings")).toBeInTheDocument();
    const [, body] = api.updateCampaign.mock.calls[0];
    expect(body.recap_email_enabled).toBe(false);
    expect(Object.keys(body).filter((k) => k.includes("retention"))).toEqual([]);
    expect(screen.queryByText(CAP_REFUSAL)).toBeNull();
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
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    await waitFor(() => expect(land).toBeTypeOf("function"));
    await act(async () => land());

    expect(await screen.findByText("Wayside Table saved the recording settings")).toBeInTheDocument();
    await act(async () => {});
    expect(screen.getByText("Wayside Table saved the recording settings")).toBeInTheDocument();
  });

  it("asks nothing when nothing about retention changed", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByLabelText("Email everyone a recap"));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    // Nothing about retention is asked for a toggle.
    expect(api.previewRetention).not.toHaveBeenCalled();
  });
});

/* ── The cap ──────────────────────────────────────────────────────────────── */

describe("Recording · how summaries are written (#1869)", () => {
  it("starts at the standard length with no instructions", async () => {
    renderPage();
    await settled();
    expect(screen.getByRole("radio", { name: "Standard" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Instructions")).toHaveValue("");
    expect(screen.getByLabelText("Instructions")).toHaveAccessibleDescription(
      "0 of 500. They can change the style and what gets the most space, but not what happened, who did it, or anyone’s pronouns.",
    );
  });

  it("saves the two, and nothing else", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();
    await user.click(screen.getByRole("radio", { name: "Short" }));
    await user.type(screen.getByLabelText("Instructions"), "Present tense. ");
    expect(screen.getByText("15 of 500")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(CAMPAIGN, {
        summary_length: "short",
        summary_instructions: "Present tense.",
      }),
    );
  });

  it("clears instructions that were there", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(
      campaign({ summary_length: "long", summary_instructions: "Write in this style: A bard" }),
    );
    renderPage();
    await settled();
    expect(screen.getByRole("radio", { name: "Long" })).toHaveAttribute("aria-checked", "true");
    await user.clear(screen.getByLabelText("Instructions"));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(CAMPAIGN, { summary_instructions: null }),
    );
  });

  it("is not there while AI features are off", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ ai_enabled: false }));
    api.fetchAiFeatures.mockResolvedValue({ on: false, recordings: false });
    renderPage();
    await settled();
    expect(screen.queryByLabelText("Instructions")).toBeNull();
  });
});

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

  it("says when a recording nobody approves goes, under binning on approval (D414)", async () => {
    api.fetchCampaign.mockResolvedValue(
      campaign({ audio_retention_mode: "trash_after_approval", audio_retention_days: null }),
    );
    renderPage();
    await settled();

    const hint = screen.getByText("Recordings").closest(".ret").querySelector(".form__hint");
    expect(hint).toHaveTextContent("A recording nobody approves goes to the trash after 180 days.");
    await userEvent.setup().click(audioModes().getByRole("radio", { name: "Keep for" }));
    expect(hint).not.toHaveTextContent("nobody approves");
  });

  it("says where the ceiling is, and who can raise it, at the cap", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ audio_retention_days: 180 }));
    renderPage();
    await settled();

    const hint = (await screen.findByText(/180 days is as long as it allows/)).closest(
      ".form__hint",
    );
    expect(hint).toHaveTextContent("An administrator can raise that");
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

describe("Recording · a number too large to keep anything for (#1587)", () => {
  it.each([
    ["Days to keep recordings", 36500],
    ["Months to keep transcripts", 1200],
  ])("says so for “%s”, and asks and saves nothing", async (label, max) => {
    api.fetchCampaign.mockResolvedValue(
      campaign({
        audio_retention_mode: "retain_days",
        audio_retention_days: 30,
        transcript_retention_mode: "retain_months",
        transcript_retention_months: 6,
      }),
    );
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText(label);
    await user.clear(box);
    api.previewRetention.mockClear();
    await user.type(box, String(max + 1));

    expect(await screen.findByText(`${label}: Type a whole number from 1 to ${max}.`)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    expect(api.updateCampaign).not.toHaveBeenCalled();
    expect(
      api.previewRetention.mock.calls.filter(([, pair]) =>
        [pair.audio_days, pair.transcript_months].includes(max + 1),
      ),
    ).toEqual([]);
  });
});

describe("Recording · Keep it, where there is no cap (CA-073)", () => {
  it("is not offered at all while the instance caps this side", async () => {
    renderPage();
    await settled();

    expect(audioModes().getByRole("radio", { name: "The instance’s" })).toBeInTheDocument();
    expect(audioModes().getByRole("radio", { name: "Move it to the trash once approved" })).toBeInTheDocument();
    // Not disabled — absent. An instance with a cap must not offer keeping
    // audio for good as though it would work.
    expect(audioModes().queryByRole("radio", { name: "Keep forever" })).toBeNull();
    expect(transcriptModes().queryByRole("radio", { name: "Keep forever" })).toBeNull();
  });

  it("says how long the trash really keeps audio", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ audio_bin_days: 30 }));
    renderPage();
    expect(await screen.findByText(/moves audio to the trash for 30 days first/)).toBeInTheDocument();
  });

  it("is the fourth choice on an instance that has never set one", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ retention_caps: NO_CAP }));
    policiesApi.fetchPublicPolicies.mockResolvedValue(
      policies({ transcript_mode: "retain_indefinitely", transcript_months: null }),
    );
    renderPage();
    await settled();

    expect(audioModes().getByRole("radio", { name: "Keep forever" })).toBeInTheDocument();
    expect(transcriptModes().getByRole("radio", { name: "Keep forever" })).toBeInTheDocument();
    expect(
      screen.getAllByText(/sets no limit on how long a campaign may keep its own/).length,
    ).toBeGreaterThan(0);
  });

  it("changes nothing for an instance with no cap — every mode stays reachable", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(campaign({ retention_caps: NO_CAP }));
    renderPage();
    await settled();

    await user.click(audioModes().getByRole("radio", { name: "Keep forever" }));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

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
  it("says so while the value is typed, before anyone saves (#778)", async () => {
    const user = userEvent.setup();
    // The preview answers an over-cap pair with the PATCH's own 400.
    api.previewRetention.mockImplementation(async (_id, pair) => {
      if (pair.audio_days > 180) throw refused(CAP_REFUSAL);
      return NOTHING;
    });
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "365");

    expect(await screen.findByText(CAP_REFUSAL)).toBeInTheDocument();
    // Saving is not tried: the answer is already on the page.
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    await act(async () => {});
    expect(api.updateCampaign).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Days to keep recordings")).toHaveValue(365);

    // Back under the cap, and the refusal goes with it.
    await user.clear(days);
    await user.type(days, "120");
    await waitFor(() => expect(screen.queryByText(CAP_REFUSAL)).toBeNull());
  });

  it("shows the save's own refusal, naming the cap, rather than clamping it away", async () => {
    const user = userEvent.setup();
    // The preview let it through and the PATCH did not — an administrator
    // lowered the cap in between, say. The server's sentence is still what is
    // shown (a 500's would not be — SH-7, CA-003).
    api.previewRetention.mockResolvedValue(NOTHING);
    api.updateCampaign.mockRejectedValue(refused(CAP_REFUSAL));
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "365");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    expect(
      await screen.findByText(/A campaign cannot keep recordings longer than this instance allows/),
    ).toBeInTheDocument();
    // What the GM typed is still what the GM typed.
    expect(screen.getByLabelText("Days to keep recordings")).toHaveValue(365);
  });
});

describe("Recording · transcripts (CA-074)", () => {
  it("says a transcript that goes waits in a bin first (#680)", async () => {
    renderPage();
    await settled();
    expect(
      screen.getByText(
        /Wayside Table moves a transcript to the trash first, as it does audio, and tells you 3 days before it deletes it permanently\./,
      ),
    ).toBeInTheDocument();
    // What it used to say, and is no longer true.
    expect(screen.queryByText(/There is no bin behind/)).toBeNull();
  });

  it("sends the months only in the mode that has them", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "6");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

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
  it("says exactly what it would take, and that the transcripts are not touched", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    const ask = await screen.findByRole("dialog", { name: "Keep recordings for 30 days?" });
    expect(ask).toHaveTextContent(
      "3 sessions have audio older than that: Kettlebridge, The assayer’s ledger and The drowned road. It goes to the trash the next time the nightly clean-up runs.",
    );
    expect(ask).toHaveTextContent(
      "It stays in the trash a week, and Wayside Table tells you 3 days before it deletes it permanently. Wayside Table doesn’t touch the transcripts.",
    );
    // The hedge is gone: the count is the sweep's, not "old enough".
    expect(ask.textContent).not.toContain("Any audio they still have");
    // Nothing is written until the question is answered.
    expect(api.updateCampaign).not.toHaveBeenCalled();

    await user.click(within(ask).getByRole("button", { name: "Keep for 30 days" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
  });

  it("asks the server about the value typed, once the typing stops", async () => {
    renderPage();
    const days = await screen.findByLabelText("Days to keep recordings");

    // Three keystrokes in one go: only the last value is asked about.
    fireEvent.change(days, { target: { value: "" } });
    fireEvent.change(days, { target: { value: "3" } });
    fireEvent.change(days, { target: { value: "30" } });

    await waitFor(() => expect(api.previewRetention).toHaveBeenCalled());
    expect(api.previewRetention).toHaveBeenCalledTimes(1);
    expect(api.previewRetention.mock.calls[0][0]).toBe(CAMPAIGN);
    expect(api.previewRetention.mock.calls[0][1]).toEqual({
      audio_mode: "retain_days",
      audio_days: 30,
      transcript_mode: null,
      transcript_months: null,
    });
  });

  it("asks about the side that changed, and only that side", async () => {
    const user = userEvent.setup();
    // The stand-in says the unchanged transcript side would reach sessions
    // too — but nothing about saving the audio side makes that happen.
    api.previewRetention.mockResolvedValue({ audio: CAUGHT, transcripts: CAUGHT });
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    const ask = await screen.findByRole("dialog", { name: "Keep recordings for 30 days?" });
    expect(ask.textContent).not.toContain("Transcripts");
  });

  it("says a binning mode as what happens to the audio, not as a window", async () => {
    const user = userEvent.setup();
    api.previewRetention.mockResolvedValue({ audio: CAUGHT.slice(0, 1), transcripts: [] });
    renderPage();
    await settled();

    await user.click(audioModes().getByRole("radio", { name: "Move it to the trash once approved" }));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    const ask = await screen.findByRole("dialog", {
      name: "Move recordings to the trash once they’re approved?",
    });
    expect(ask).toHaveTextContent(
      "1 session’s audio goes to the trash: Kettlebridge. It goes the next time the nightly clean-up runs.",
    );
  });

  it("says nothing goes when binning on approval finds nothing approved still kept", async () => {
    const user = userEvent.setup();
    api.previewRetention.mockResolvedValue(NOTHING);
    renderPage();
    await settled();

    await user.click(audioModes().getByRole("radio", { name: "Move it to the trash once approved" }));
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    // Not "that old": the mode has no age, it takes every approved one (#834).
    expect(
      await screen.findByText("No approved recording is still being kept, so nothing goes to the trash."),
    ).toBeInTheDocument();
  });

  it("leads with the transcripts when both are shortened, as an ordinary confirmation", async () => {
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    const ask = await screen.findByRole("dialog", { name: "Shorten both?" });
    expect(ask).toHaveTextContent(
      "Transcripts: 3 sessions’ go to the trash: Kettlebridge, The assayer’s ledger and The drowned road.",
    );
    expect(ask).toHaveTextContent("Recordings: 3 sessions’ audio goes to the trash as well.");
    expect(ask).toHaveTextContent(
      "Both stay in the trash a week, and Wayside Table tells you 3 days before it deletes them permanently. Until then nobody can read or search a transcript in the trash, and a GM can restore it from its session’s Review tab.",
    );
    expect(ask).not.toHaveTextContent("for good —");
    expect(ask).not.toHaveTextContent("There is no bin");
    // Transcripts first: where the audio has gone they are the only record.
    expect(ask.textContent.indexOf("Transcripts:")).toBeLessThan(
      ask.textContent.indexOf("Recordings:"),
    );
    // D268: both sides have a bin, so nothing in the question is red.
    expect(within(ask).getByRole("button", { name: "Shorten both" })).not.toHaveClass("btn--danger");
    expect(ask.querySelector(".modal__danger")).toBeNull();
    expect(within(ask).getByRole("button", { name: /Export the campaign/ })).toBeInTheDocument();
  });

  it("names the sessions it would take, not only how many", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    const ask = await screen.findByRole("dialog", { name: "Keep transcripts for 3 months?" });
    expect(ask).toHaveTextContent(
      "3 sessions have transcripts older than that: Kettlebridge, The assayer’s ledger and The drowned road. They go to the trash the next time the nightly clean-up runs.",
    );
    expect(ask).toHaveTextContent(
      "They stay in the trash a week, and Wayside Table tells you 3 days before it deletes them permanently. Until then nobody can read or search them, and a GM can restore one from its session’s Review tab. Wayside Table doesn’t touch the summaries.",
    );
    expect(ask).not.toHaveTextContent("A deleted transcript is gone");
    expect(ask).not.toHaveTextContent("There is no bin");
    // D12's ordinary tier now that a transcript has a bin behind it (D268).
    expect(within(ask).getByRole("button", { name: "Keep for 3 months" })).not.toHaveClass(
      "btn--danger",
    );
  });

  it("says how long the bin keeps them in the instance's own number", async () => {
    // An administrator made the bin's grace a fortnight: the question says so,
    // rather than "a week".
    api.previewRetention.mockImplementation(async (id, pair) => ({
      ...(await sweepStandIn(id, pair)),
      transcripts: [CAUGHT[0]],
      bin_days: 14,
    }));
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    const ask = await screen.findByRole("dialog", { name: "Keep transcripts for 3 months?" });
    expect(ask).toHaveTextContent(
      "1 session has a transcript older than that: Kettlebridge. It goes to the trash the next time the nightly clean-up runs.",
    );
    expect(ask).toHaveTextContent(
      "It stays in the trash 14 days, and Wayside Table tells you 3 days before it deletes it permanently. Until then nobody can read or search it, and a GM can restore it from its session’s Review tab. Wayside Table doesn’t touch the summaries.",
    );
  });

  it("offers a copy before the transcripts go", async () => {
    const user = userEvent.setup();
    renderPage();
    await settled();

    await user.click(transcriptModes().getByRole("radio", { name: "Keep for" }));
    const months = screen.getByLabelText("Months to keep transcripts");
    await user.clear(months);
    await user.type(months, "3");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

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
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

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
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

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
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    // A lengthening was never going to take anything, so it is not told so.
    expect(
      await screen.findByText("The next session this campaign records uses these."),
    ).toBeInTheDocument();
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
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      await screen.findByText("Nothing this campaign holds is that old yet, so nothing goes to the trash."),
    ).toBeInTheDocument();
  });

  it("asks nothing when the server finds nothing to take, whatever the window", async () => {
    const user = userEvent.setup();
    // A newer campaign, say, or one whose old audio has already gone: the
    // window is shorter, and still nothing it holds is caught.
    api.previewRetention.mockResolvedValue(NOTHING);
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      await screen.findByText("Nothing this campaign holds is that old yet, so nothing goes to the trash."),
    ).toBeInTheDocument();
  });

  it("still asks when Save beats the typing pause", async () => {
    const user = userEvent.setup();
    renderPage();
    const days = await screen.findByLabelText("Days to keep recordings");

    // No pause at all between the change and Save: the answer is asked for then.
    fireEvent.change(days, { target: { value: "30" } });
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    expect(
      await screen.findByRole("dialog", { name: "Keep recordings for 30 days?" }),
    ).toBeInTheDocument();
    expect(api.updateCampaign).not.toHaveBeenCalled();
  });

  it("changes nothing when the server would not say what it would take", async () => {
    const user = userEvent.setup();
    api.previewRetention.mockRejectedValue(broke());
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));

    expect(
      await screen.findByText(/the server didn’t say what this would take/),
    ).toBeInTheDocument();
    expect(api.updateCampaign).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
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
    expect(screen.queryByLabelText("Where the summarizer runs")).toBeNull();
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
    expect(screen.queryByLabelText("Where the summarizer runs")).toBeNull();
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
      screen.getByText(/back in use, as you left it\./),
    ).toBeInTheDocument();
  });

  it("says nothing of the sort to a campaign that never saw it off", async () => {
    renderPage();
    await screen.findByLabelText("Where the summarizer runs");
    expect(screen.queryByText("Per-campaign providers are on again")).toBeNull();
  });
});

describe("Recording · whose models each half is using (CA-077, CA-084)", () => {
  it("says it per side, because half of one and half of the other is ordinary", async () => {
    renderPage();

    await screen.findByLabelText("Where the summarizer runs");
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

    await screen.findByLabelText("Where the summarizer runs");
    // The summarizer is this campaign's own, so it has one.
    expect(screen.getByRole("button", { name: "Test the summarizer" })).toBeInTheDocument();
    // The transcriber is the instance's — you cannot test somebody else's key,
    // and the route refuses it, so there is no button rather than a dead one.
    expect(screen.queryByRole("button", { name: "Test the transcriber" })).toBeNull();
  });

  it("says it answered, and that it does everything asked of it", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test the summarizer" }));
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

    await user.click(await screen.findByRole("button", { name: "Test the summarizer" }));
    expect(
      await screen.findByText(/the connection was refused after 5 s\./),
    ).toBeInTheDocument();
  });

  it("names each gap when it answered but can’t do everything", async () => {
    const user = userEvent.setup();
    api.testCampaignLlm.mockResolvedValue({
      ok: true,
      elapsed_ms: 310,
      provider: "ollama",
      gaps: [
        {
          code: "schema_not_enforced",
          title: "The model is not held to the format Wayside Table asks for",
          consequence: "Wiki drafts are read back out of whatever the model wrote.",
        },
        {
          code: "window_needs_chunking",
          title: "A typical session is summarized in 2 passes, not one",
          consequence: "It costs two calls instead of one.",
        },
      ],
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test the summarizer" }));
    expect(
      await screen.findByText(/2 things this campaign asks for it can’t do/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The model is not held to the format Wayside Table asks for"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("A typical session is summarized in 2 passes, not one"),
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

    const key = await screen.findByLabelText("Summarizer key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(
      screen.getByText(/A key is set\. Wayside Table never shows it again, and nobody else can read it/),
    ).toBeInTheDocument();
  });

  it("removes the summarizer's, once asked, and saves nothing else typed (#1687)", async () => {
    const user = userEvent.setup();
    renderPage();

    const where = await screen.findByLabelText("Where the summarizer runs");
    const stored = where.value;
    await user.type(where, "/undecided");
    await user.click(await screen.findByRole("button", { name: "Remove the summarizer key" }));
    expect(api.saveCampaignAiSettings).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(api.saveCampaignAiSettings).toHaveBeenCalled());
    expect(api.saveCampaignAiSettings.mock.calls[0][1].llm_endpoint_url).toBe(stored);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Remove the key" })).toBeNull());
    expect(where).toHaveValue(`${stored}/undecided`);
    expect(api.saveCampaignAiSettings.mock.calls[0][1]).toMatchObject({
      clear_llm_key: true,
      llm_api_key: "",
    });
  });

  it("has nothing of the transcriber's to remove while it has no key (CA-086)", async () => {
    renderPage();
    await screen.findByLabelText("Transcriber key");
    expect(screen.queryByRole("button", { name: "Remove the transcriber key" })).toBeNull();
    expect(screen.getByText("Wayside Table never shows it again once saved.")).toBeInTheDocument();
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
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Remove the transcriber key" }));
    // It asks first (#1687).
    expect(await screen.findByRole("dialog", { name: "Remove the transcriber key?" })).toBeInTheDocument();
    expect(api.saveCampaignAiSettings).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Remove the key" }));
    await waitFor(() =>
      expect(api.saveCampaignAiSettings.mock.calls[0]?.[1]).toMatchObject({ clear_asr_key: true, asr_endpoint_url: "http://10.3.0.28:9000" }),
    );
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
    expect(await screen.findByText("Wayside Table saved the models")).toBeInTheDocument();
  });

  it("says it was not saved, and that nothing was changed", async () => {
    const user = userEvent.setup();
    api.saveCampaignAiSettings.mockRejectedValue(Object.assign(new Error("That endpoint was rejected."), { status: 422 }));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save the models" }));
    expect(await screen.findByText(/That endpoint was rejected\./)).toBeInTheDocument();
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
    expect(api.clearCampaignAiSettings).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Clear both" }));
    await waitFor(() => expect(api.clearCampaignAiSettings).toHaveBeenCalledWith(CAMPAIGN));
    await waitFor(() =>
      expect(screen.getByLabelText("Where the summarizer runs")).toHaveValue(""),
    );
    // Nothing of this campaign's is left to test.
    expect(screen.queryByRole("button", { name: "Test the summarizer" })).toBeNull();
  });

  it("says the AI settings could not be read, without claiming anything changed (#777)", async () => {
    // A network error leaves no answer to read "off" from at all, so this is
    // the one case the old merged wording is kept for.
    api.fetchCampaignAiSettings.mockRejectedValue(broke());
    renderPage();

    const said = await screen.findByText(/Wayside Table couldn’t read this campaign’s AI settings/);
    expect(said).toHaveTextContent(/Anything set here is kept/);
    expect(said).toHaveTextContent(/the address, the model and the key are untouched/);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("saving the recording settings (#1681, #1682)", () => {
  it("says a refused save inside the question it answers", async () => {
    api.updateCampaign.mockRejectedValue(broke());
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    await user.clear(days);
    await user.type(days, "30");
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    const dialog = await screen.findByRole("dialog", { name: "Keep recordings for 30 days?" });
    await user.click(within(dialog).getByRole("button", { name: "Keep for 30 days" }));

    expect(
      await within(dialog).findByText("Wayside Table couldn’t save the recording settings. Nothing changed."),
    ).toBeVisible();
  });

  it("keeps a number typed while the save was on its way", async () => {
    let finish;
    api.updateCampaign.mockImplementation(
      (_id, body) =>
        new Promise((resolve) => {
          finish = () => resolve(campaign(body));
        }),
    );
    const user = userEvent.setup();
    renderPage();

    const days = await screen.findByLabelText("Days to keep recordings");
    fireEvent.change(days, { target: { value: "400" } });
    await user.click(screen.getByRole("button", { name: "Save recording settings" }));
    const dialog = screen.queryByRole("dialog");
    if (dialog) await user.click(within(dialog).getByRole("button", { name: /^Keep for/ }));
    await waitFor(() => expect(finish).toBeTruthy());
    fireEvent.change(days, { target: { value: "500" } });
    await act(async () => finish());

    expect(days).toHaveValue(500);
  });
});

/* ── The campaign's switch for AI features (#1857) ────────────────────────── */

const NEEDS = { title: "AI features need something", text: "Ask Dana.", action: null };

describe("Recording · AI features on or off", () => {
  afterEach(() => useCampaignAi.mockReset());
  const theSwitch = () => screen.findByRole("switch", { name: "Use AI features" });

  it("asks, turns them off, and leaves what works without AI", async () => {
    api.setAiFeatures.mockResolvedValue({ on: false });
    api.fetchAiFeatures.mockResolvedValue({ on: false, recordings: false });
    renderPage();
    await settled();
    expect(await theSwitch()).toBeChecked();
    await userEvent.click(await theSwitch());
    const dialog = await screen.findByRole("dialog", { name: "Turn off AI features" });
    expect(api.setAiFeatures).not.toHaveBeenCalled();
    api.fetchCampaign.mockResolvedValue(campaign({ ai_enabled: false }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn off AI features" }));

    await waitFor(async () => expect(await theSwitch()).not.toBeChecked());
    expect(api.setAiFeatures).toHaveBeenCalledWith(CAMPAIGN, false);
    expect(screen.queryByText("Starting a recording")).toBeNull();
    expect(screen.queryByText("The models that do the work")).toBeNull();
    expect(screen.queryByLabelText("Spoken at the table")).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: "How long recordings are kept" })).toBeNull();
    expect(screen.getByRole("switch", { name: "Players can add loot and XP" })).toBeInTheDocument();
    expect(screen.getByText(/nothing from this campaign goes to any AI/)).toBeInTheDocument();
  });

  it("keeps how long recordings are kept while there are any, and turns on again", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ ai_enabled: false }));
    api.fetchAiFeatures.mockResolvedValue({ on: false, recordings: true });
    api.setAiFeatures.mockResolvedValue({ on: true });
    renderPage();
    expect(await screen.findByRole("radiogroup", { name: "How long recordings are kept" })).toBeInTheDocument();
    expect(api.fetchCampaignAiSettings).not.toHaveBeenCalled();
    await userEvent.click(await theSwitch());
    const dialog = await screen.findByRole("dialog", { name: "Turn on AI features" });
    expect(dialog).toHaveTextContent("Wayside Table tells every member of The Amberwake Accord.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn on AI features" }));
    await waitFor(() => expect(api.setAiFeatures).toHaveBeenCalledWith(CAMPAIGN, true));
  });

  it("waits for a recording that is running, and leads to it", async () => {
    api.setAiFeatures.mockRejectedValue(
      Object.assign(new Error("Session 14 is being recorded."), {
        status: 409,
        body: { session: { id: "s14", name: "Session 14" } },
      }),
    );
    renderPage();
    await settled();
    await userEvent.click(await theSwitch());
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Turn off AI features" }),
    );
    expect(await screen.findByText("Session 14 is being recorded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Session 14" })).toBeInTheDocument();
    expect(await theSwitch()).toBeChecked();
  });

  it("gives an owner who plays the switch and nothing else", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
    renderPage();
    expect(await theSwitch()).toBeChecked();
    expect(screen.queryByLabelText("Email everyone a recap")).toBeNull();
    expect(api.fetchCampaignAiSettings).not.toHaveBeenCalled();
  });

  it("says under the switch why they can't be used now", async () => {
    useCampaignAi.mockReturnValue({ on: true, known: true, writing: NEEDS, recording: NEEDS });
    renderPage();
    expect(await screen.findByText("AI features need something")).toBeInTheDocument();
    expect(screen.getByText("Ask Dana.")).toBeInTheDocument();
  });
});
