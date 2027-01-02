/**
 * Setting up a new server (PUB-8). What is worth a test here is not the copy —
 * it is the six things the surface promises and the two it must never do:
 *
 *   every step can be left as done *and* as skipped, and the leaving is what
 *   is recorded; coming back and doing a step clears its skip; Ready is
 *   reached with steps outstanding and never refuses; the backup step tells
 *   the truth in both of its answers, the good one and #753's; the key step
 *   shows no key material of any kind.
 *
 * Mounted under a real router rather than a mocked `useNavigate`, because the
 * step is an address: a walk through the wizard is a walk through locations,
 * and a test that stubs the navigation is testing something else.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Setup, { ago, bytes } from "./Setup.jsx";
import { SETUP_STEPS } from "../firstRun.js";

const api = vi.hoisted(() => ({
  fetchSetupState: vi.fn(),
  recordSetupStep: vi.fn(),
  finishSetup: vi.fn(),
  fetchBackupConfig: vi.fn(),
  fetchBackupLogs: vi.fn(),
  saveBackupConfig: vi.fn(),
  triggerBackup: vi.fn(),
  verifyBackup: vi.fn(),
  fetchRetentionPolicy: vi.fn(),
  updateRetentionPolicy: vi.fn(),
  fetchBotSettings: vi.fn(),
  fetchSecretsHealth: vi.fn(),
  getBotIdentity: vi.fn(),
  regenerateBotApiKey: vi.fn(),
  saveBotSettings: vi.fn(),
  testLlm: vi.fn(),
  testWhisper: vi.fn(),
  fetchMeta: vi.fn(),
}));

vi.mock("../api/setup.js", () => ({
  fetchSetupState: api.fetchSetupState,
  recordSetupStep: api.recordSetupStep,
  finishSetup: api.finishSetup,
}));
vi.mock("../api/sessions.js", () => ({
  fetchBackupConfig: api.fetchBackupConfig,
  fetchBackupLogs: api.fetchBackupLogs,
  saveBackupConfig: api.saveBackupConfig,
  triggerBackup: api.triggerBackup,
  verifyBackup: api.verifyBackup,
  fetchRetentionPolicy: api.fetchRetentionPolicy,
  updateRetentionPolicy: api.updateRetentionPolicy,
}));
vi.mock("../api/users.js", () => ({
  fetchBotSettings: api.fetchBotSettings,
  fetchSecretsHealth: api.fetchSecretsHealth,
  getBotIdentity: api.getBotIdentity,
  regenerateBotApiKey: api.regenerateBotApiKey,
  saveBotSettings: api.saveBotSettings,
  testLlm: api.testLlm,
  testWhisper: api.testWhisper,
}));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

let mockAuth = {
  user: {
    id: "u1",
    is_admin: true,
    effective_display_name: "Dana",
    email: "dana@amberwake.example",
  },
  loading: false,
};
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => mockAuth }));

const PRISTINE = { done: [], skipped: [], completed_at: null, steps: SETUP_STEPS.map((s) => s.id) };
const state = (done = [], skipped = [], completed_at = null) => ({
  ...PRISTINE,
  done,
  skipped,
  completed_at,
});

function renderSetup(at = "/setup") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route path="/setup" element={<Setup />} />
        <Route path="/dashboard" element={<p>Home is here</p>} />
        <Route path="/admin" element={<p>Admin is here</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  mockAuth = {
    user: {
      id: "u1",
      is_admin: true,
      effective_display_name: "Dana",
      email: "dana@amberwake.example",
    },
    loading: false,
  };
  api.fetchSetupState.mockResolvedValue(state());
  api.recordSetupStep.mockImplementation((step, outcome) =>
    Promise.resolve(state(outcome === "done" ? [step] : [], outcome === "skipped" ? [step] : [])),
  );
  api.finishSetup.mockResolvedValue(state([], [], "2026-09-22T12:00:00Z"));
  api.fetchBackupConfig.mockResolvedValue({
    enabled: true,
    destination_path: "nightly",
    retention_count: 14,
    backup_root: "/app/backups",
    remote: "",
    include_audio: false,
    rclone_available: true,
  });
  api.fetchBackupLogs.mockResolvedValue([]);
  api.saveBackupConfig.mockResolvedValue({});
  api.triggerBackup.mockResolvedValue({ detail: "Backup queued." });
  api.verifyBackup.mockResolvedValue({ verified: true });
  api.fetchRetentionPolicy.mockResolvedValue({
    audio_mode: "trash_after_approval",
    audio_days: 7,
    transcript_mode: "retain_indefinitely",
    transcript_months: 12,
  });
  api.updateRetentionPolicy.mockResolvedValue({});
  api.fetchBotSettings.mockResolvedValue({
    bot_url: "http://bot:8081",
    whisper_endpoint_url: "http://whisper:9000",
    llm_endpoint_url: "http://ollama:11434/v1",
    api_key_configured: false,
  });
  api.fetchSecretsHealth.mockResolvedValue({
    encrypted: ["bot_api_key", "smtp_config"],
    plaintext: [],
    undecryptable: [],
    needs_attention: false,
  });
  api.saveBotSettings.mockResolvedValue({});
  api.regenerateBotApiKey.mockResolvedValue({ api_key: "abc123" });
  api.getBotIdentity.mockResolvedValue({
    reachable: true,
    key_ok: true,
    discord: "ready",
    user: "QuestBoard#0420",
    guild_count: 2,
    detail: null,
  });
  api.testWhisper.mockResolvedValue({ ok: true, elapsed_ms: 1400, gaps: [] });
  api.testLlm.mockResolvedValue({ ok: true, elapsed_ms: 900, gaps: [] });
  // The footer's version is the frame's business and tested there; left
  // pending so it cannot land in the middle of somebody else's assertion.
  api.fetchMeta.mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── Saying how big, and how long ago ─────────────────────────────────────── */

describe("the words for a size and an age", () => {
  it("reports a dump the way a disk does", () => {
    expect(bytes(512)).toBe("512 bytes");
    expect(bytes(1_100_000_000)).toBe("1.1 GB");
    expect(bytes(undefined)).toBeNull();
  });

  it("has nothing to say about a time it cannot read", () => {
    expect(ago("not a time")).toBeNull();
    expect(ago(null)).toBeNull();
  });

  it("says how long ago, in the biggest unit that fits", () => {
    const now = Date.parse("2026-09-22T12:00:00Z");
    expect(ago("2026-09-22T11:56:00Z", now)).toMatch(/4 minutes ago/);
  });
});

/* ── Walking it ───────────────────────────────────────────────────────────── */

/** What a step reads before it can be left as done. The others read nothing. */
const READS = {
  key: "fetchSecretsHealth",
  backups: "fetchBackupConfig",
  retention: "fetchRetentionPolicy",
  ai: "fetchBotSettings",
  discord: "fetchBotSettings",
};

/** The button that leaves a step as done. */
const onward = (step) => (step.id === "you" ? "Continue" : "Save and continue");

describe("every step can be left, either way (D70)", () => {
  for (const step of SETUP_STEPS) {
    it(`records "${step.id}" as done`, async () => {
      const user = userEvent.setup();
      renderSetup(`/setup?step=${step.id}`);
      await screen.findByRole("heading", { level: 1, name: step.title });

      // The key step is the one with a gate, and the gate is a box that says
      // why rather than a button that has gone.
      if (step.id === "key") {
        expect(await screen.findByRole("button", { name: onward(step) })).toHaveAttribute(
          "aria-disabled",
          "true",
        );
        await user.click(await screen.findByRole("checkbox"));
      }
      // Before its settings have arrived, a step refuses to be left as done. It
      // asks for them a tick after it is drawn, so the "Reading" line being
      // absent means nothing until it has asked.
      if (READS[step.id]) {
        await waitFor(() => expect(api[READS[step.id]]).toHaveBeenCalled());
        await act(async () => {});
      }
      await waitFor(() => expect(screen.queryByText(/^(Loading|Checking)/)).toBeNull());

      await user.click(await screen.findByRole("button", { name: onward(step) }));
      await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith(step.id, "done"));
    });

    // Your account has nothing to fill in, so there is nothing to skip.
    if (step.id === "you") continue;
    it(`records "${step.id}" as skipped, without saving anything`, async () => {
      const user = userEvent.setup();
      renderSetup(`/setup?step=${step.id}`);
      await screen.findByRole("heading", { level: 1, name: step.title });

      await user.click(await screen.findByRole("button", { name: "Skip this step" }));
      await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith(step.id, "skipped"));

      // Skipping is not a save. A step nobody filled in must not write the
      // form it never read back.
      expect(api.saveBackupConfig).not.toHaveBeenCalled();
      expect(api.updateRetentionPolicy).not.toHaveBeenCalled();
      expect(api.saveBotSettings).not.toHaveBeenCalled();
    });
  }

  it("saves what the step was for before recording it as done", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=backups");
    await screen.findByLabelText("Folder on this server");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    await waitFor(() => expect(api.saveBackupConfig).toHaveBeenCalled());
    expect(api.saveBackupConfig).toHaveBeenCalledWith(
      expect.objectContaining({ destination_path: "nightly", retention_count: 14 }),
    );
    expect(api.recordSetupStep).toHaveBeenCalledWith("backups", "done");
    // The next step starts at its own title (#1686).
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveFocus());
  });

  it("does not move on when the save failed, and says so", async () => {
    const user = userEvent.setup();
    api.saveBackupConfig.mockRejectedValue(new Error("Backup destination must stay within /app/backups"));
    renderSetup("/setup?step=backups");
    await screen.findByLabelText("Folder on this server");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));

    expect(await screen.findByText("This step wasn’t saved")).toBeInTheDocument();
    expect(
      screen.getByText("Backup destination must stay within /app/backups"),
    ).toBeInTheDocument();
    expect(api.recordSetupStep).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { level: 1, name: "Backups" })).toBeInTheDocument();
  });

  // #1680: a step whose settings never arrived was recorded as done.
  it.each([
    ["backups", "fetchBackupConfig"],
    ["retention", "fetchRetentionPolicy"],
    ["ai", "fetchBotSettings"],
    ["discord", "fetchBotSettings"],
  ])("doesn’t record “%s” as done when its settings never loaded", async (id, read) => {
    api[read].mockRejectedValue(new Error("down"));
    const user = userEvent.setup();
    const step = SETUP_STEPS.find((s) => s.id === id);
    renderSetup(`/setup?step=${id}`);
    await screen.findByRole("heading", { level: 1, name: step.title });

    await user.click(await screen.findByRole("button", { name: onward(step) }));
    expect(await screen.findByText(/This step’s settings haven’t loaded/)).toBeInTheDocument();
    expect(api.recordSetupStep).not.toHaveBeenCalled();
  });

  // #1678: a cleared box went as 1, so the next run removed every older copy.
  it("does not move on with an empty “Number of backups to keep”, and saves nothing", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=backups");
    const keep = await screen.findByLabelText("Number of backups to keep");
    await user.clear(keep);
    await user.click(screen.getByRole("button", { name: "Save and continue" }));

    expect(await screen.findByText("Type a whole number, 1 or more.")).toBeInTheDocument();
    expect(keep).toBeInvalid();
    await user.click(screen.getByRole("button", { name: "Back up now" }));
    expect(await screen.findByText("The backup didn’t finish")).toBeInTheDocument();
    expect(api.saveBackupConfig).not.toHaveBeenCalled();
    expect(api.triggerBackup).not.toHaveBeenCalled();
    expect(api.recordSetupStep).not.toHaveBeenCalled();
  });

  it.each([["Days"], ["Months"]])("does not move on with an empty “%s”, and saves nothing", async (label) => {
    api.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "retain_days",
      audio_days: 7,
      transcript_mode: "retain_months",
      transcript_months: 12,
    });
    const user = userEvent.setup();
    renderSetup("/setup?step=retention");
    const box = await screen.findByLabelText(label);
    await user.clear(box);
    await user.click(screen.getByRole("button", { name: "Save and continue" }));

    expect(await screen.findByText("Type a whole number, 1 or more.")).toBeInTheDocument();
    expect(box).toBeInvalid();
    expect(api.updateRetentionPolicy).not.toHaveBeenCalled();
    expect(api.recordSetupStep).not.toHaveBeenCalled();
  });

  it("opens on the first step the server has not recorded", async () => {
    api.fetchSetupState.mockResolvedValue(state(["you", "backups"], ["key"]));
    renderSetup("/setup");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Recordings and transcripts" }),
    ).toBeInTheDocument();
  });

  it("says in the strip which step this is, and what became of the others", async () => {
    api.fetchSetupState.mockResolvedValue(state(["you"], ["backups"]));
    renderSetup("/setup?step=key");
    const strip = await screen.findByRole("navigation", { name: "Setup steps" });
    expect(await within(strip).findByRole("link", { name: "Your account, done" })).toBeInTheDocument();
    expect(within(strip).getByRole("link", { name: "Backups, skipped" })).toBeInTheDocument();
    expect(within(strip).getByRole("link", { name: "Encryption key" })).toHaveAttribute(
      "aria-current",
      "step",
    );
  });
});

describe("coming back to a step that was skipped", () => {
  it("clears the skip rather than leaving it in both lists", async () => {
    const user = userEvent.setup();
    api.fetchSetupState.mockResolvedValue(state([], ["ai"]));
    // The server replaces an earlier outcome; this is the state it answers with.
    api.recordSetupStep.mockResolvedValue(state(["ai"], []));

    renderSetup("/setup?step=ai");
    const strip = await screen.findByRole("navigation", { name: "Setup steps" });
    expect(within(strip).getByRole("link", { name: "AI" })).toHaveAttribute(
      "aria-current",
      "step",
    );

    await screen.findByRole("heading", { level: 2, name: "Transcription" });
    await user.click(await screen.findByRole("button", { name: "Save and continue" }));
    await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith("ai", "done"));

    // On Discord now, and the strip says AI is done and no longer skipped.
    expect(await screen.findByRole("link", { name: "AI, done" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /skipped/ })).toBeNull();
  });
});

describe("the AI step's context window (#1001, IS-255)", () => {
  const LABEL = "Context window";

  it("asks for it as Admin does, and shows what is in effect", async () => {
    api.fetchBotSettings.mockResolvedValue({
      bot_url: "",
      whisper_endpoint_url: "",
      llm_endpoint_url: "http://ollama:11434/v1",
      llm_context_tokens: 32768,
      api_key_configured: false,
    });
    renderSetup("/setup?step=ai");
    const field = await screen.findByLabelText(LABEL);
    expect(field).toHaveValue(32768);
    expect(field).toHaveAttribute("min", "0");
    expect(screen.getByText(/Now:/)).toHaveTextContent("32,768");
    expect(screen.getByText(/--ctx-size/)).toBeInTheDocument();
  });

  it("saves it with the endpoints when the step is left", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    const field = await screen.findByLabelText(LABEL);
    expect(field).toHaveValue(0);
    await user.clear(field);
    await user.type(field, "16384");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith("ai", "done"));
    expect(api.saveBotSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        llm_endpoint_url: "http://ollama:11434/v1",
        llm_context_tokens: 16384,
      }),
    );
  });

  it("does not move on when the server refuses the value, and says why", async () => {
    // The step surfaces the server's answer rather than recording a step that
    // did not save.
    const user = userEvent.setup();
    api.saveBotSettings.mockRejectedValue(new Error("Input should be a valid integer"));
    renderSetup("/setup?step=ai");
    const field = await screen.findByLabelText(LABEL);
    await user.clear(field);
    await user.type(field, "4096");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    expect(await screen.findByText("This step wasn’t saved")).toBeInTheDocument();
    expect(screen.getByText("Input should be a valid integer")).toBeInTheDocument();
    expect(api.recordSetupStep).not.toHaveBeenCalled();
  });

  // #1622: a cleared box was sent as 0.
  it.each(["", "1.5"])("does not move on or save with %j in it", async (typed) => {
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    const field = await screen.findByLabelText(LABEL);
    await user.clear(field);
    if (typed) await user.type(field, typed);
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    expect(await screen.findByText("Type a whole number, 0 or more.")).toBeInTheDocument();
    expect(api.saveBotSettings).not.toHaveBeenCalled();
    expect(api.recordSetupStep).not.toHaveBeenCalled();
  });

  it("is not sent when nobody changed it, so a guess stays a guess", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    await screen.findByLabelText(LABEL);
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith("ai", "done"));
    expect(api.saveBotSettings).not.toHaveBeenCalled();
  });
});

describe("the AI step's services (#1848)", () => {
  const transcription = () => within(screen.getByRole("heading", { name: "Transcription" }).closest("section"));
  const writing = () => within(screen.getByRole("heading", { name: "Summaries and writing" }).closest("section"));
  const empty = {
    whisper_endpoint_url: "",
    llm_endpoint_url: "",
    llm_context_tokens: 0,
    asr_provider_resolved: "",
    llm_provider_resolved: "",
  };

  it("fills in Claude's address, and asks only for what it can't know", async () => {
    api.fetchBotSettings.mockResolvedValue(empty);
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    await screen.findByRole("heading", { name: "Summaries and writing" });
    await user.selectOptions(writing().getByLabelText("Service"), "Claude");
    expect(writing().queryByLabelText("Address")).toBeNull();
    await user.type(writing().getByLabelText("API key"), "sk-test");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith("ai", "done"));
    expect(api.saveBotSettings).toHaveBeenCalledWith({
      llm_endpoint_url: "https://api.anthropic.com/v1/messages",
      llm_provider: "anthropic",
      llm_model: "claude-sonnet-5-6",
      llm_api_key: "sk-test",
      llm_context_tokens: 1000000,
    });
  });

  it("asks for the address of a server of your own", async () => {
    api.fetchBotSettings.mockResolvedValue(empty);
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    await screen.findByRole("heading", { name: "Transcription" });
    await user.selectOptions(transcription().getByLabelText("Service"), "Whisper on your own server");
    await user.type(transcription().getByLabelText("Address"), "http://gpu:9000");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    await waitFor(() => expect(api.recordSetupStep).toHaveBeenCalledWith("ai", "done"));
    expect(api.saveBotSettings).toHaveBeenCalledWith({
      whisper_endpoint_url: "http://gpu:9000",
      asr_provider: "local_whisper",
      asr_model: "",
      whisper_api_key: "",
    });
  });

  it("tests what is typed without saving it, and only what is set", async () => {
    api.fetchBotSettings.mockResolvedValue(empty);
    api.testLlm.mockResolvedValue({ ok: false, error: "The service refused the API key." });
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    const button = await screen.findByRole("button", { name: "Test it" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.selectOptions(writing().getByLabelText("Service"), "Claude");
    await user.type(writing().getByLabelText("API key"), "wrong");
    await user.click(screen.getByRole("button", { name: "Test it" }));
    expect(await writing().findByText("The service refused the API key.")).toBeInTheDocument();
    expect(api.testLlm).toHaveBeenCalledWith(
      expect.objectContaining({ provider: "anthropic", api_key: "wrong" }),
    );
    expect(api.testWhisper).not.toHaveBeenCalled();
    expect(api.saveBotSettings).not.toHaveBeenCalled();
    // The answer goes as soon as it is about something else.
    await user.type(writing().getByLabelText("API key"), "x");
    expect(writing().queryByText("The service refused the API key.")).toBeNull();
  });

  it("recognizes what is saved, with its key, and can turn it off", async () => {
    api.fetchBotSettings.mockResolvedValue({
      ...empty,
      whisper_endpoint_url: "https://api.eu.assemblyai.com",
      asr_provider_resolved: "assemblyai",
      whisper_api_key_set: true,
    });
    const user = userEvent.setup();
    renderSetup("/setup?step=ai");
    await screen.findByRole("heading", { name: "Transcription" });
    expect(transcription().getByLabelText("Service")).toHaveDisplayValue("AssemblyAI");
    // Not the address the service usually has, so it is shown.
    expect(transcription().getByLabelText("Address")).toHaveValue("https://api.eu.assemblyai.com");
    expect(transcription().getByPlaceholderText(/Saved/)).toBeInTheDocument();
    await user.selectOptions(transcription().getByLabelText("Service"), "None");
    await user.click(screen.getByRole("button", { name: "Save and continue" }));
    await waitFor(() =>
      expect(api.saveBotSettings).toHaveBeenCalledWith(
        expect.objectContaining({ whisper_endpoint_url: "", asr_provider: "auto" }),
      ),
    );
  });
});

describe("your account", () => {
  // #1881: a new folder gives Docker a new, empty database.
  it("says where the old campaigns may be", async () => {
    renderSetup("/setup?step=you");
    expect(await screen.findByRole("link", { name: "How to connect it" })).toHaveAttribute(
      "href",
      expect.stringContaining("#upgrading-in-a-new-folder"),
    );
  });
});

/* ── A server already set up (R1-8, D108) ─────────────────────────────────── */

describe("once the server is set up", () => {
  // The owner: "probably shouldn't be accessible once a server has been set
  // up." Every address of it goes to Admin, where what was skipped waits.
  it.each(["/setup", "/setup?step=you", "/setup?step=backups", "/setup?step=ready"])(
    "%s goes to Admin",
    async (at) => {
      api.fetchSetupState.mockResolvedValue(state(["you"], ["backups"], "2026-09-22T12:00:00Z"));
      renderSetup(at);
      expect(await screen.findByText("Admin is here")).toBeInTheDocument();
      expect(api.recordSetupStep).not.toHaveBeenCalled();
      expect(api.finishSetup).not.toHaveBeenCalled();
    },
  );
});

/* ── Ready (IS-257, IS-258) ───────────────────────────────────────────────── */

describe("Ready", () => {
  it("finishes with steps outstanding, and never refuses", async () => {
    api.fetchSetupState.mockResolvedValue(state(["you", "key", "retention"], ["backups"]));
    api.recordSetupStep.mockResolvedValue(
      state(["you", "key", "retention"], ["backups", "ai", "discord"]),
    );
    api.finishSetup.mockResolvedValue(
      state(["you", "key", "retention"], ["backups", "ai", "discord"], "2026-09-22T12:00:00Z"),
    );

    renderSetup("/setup?step=ready");
    expect(await screen.findByRole("heading", { level: 1, name: "Wayside Table is ready" })).toBeInTheDocument();
    await waitFor(() => expect(api.finishSetup).toHaveBeenCalled());

    // Anything neither done nor skipped when Ready is reached *was* walked
    // past, so it is recorded as a skip — or it would be waiting nowhere.
    expect(api.recordSetupStep).toHaveBeenCalledWith("ai", "skipped");
    expect(api.recordSetupStep).toHaveBeenCalledWith("discord", "skipped");
    expect(api.recordSetupStep).not.toHaveBeenCalledWith("you", "skipped");
  });

  // R1-8, D108: once Ready has finished setup the wizard is closed, so the way
  // to each skipped step is the Admin tab that does its job — not back in.
  it("lists what was skipped, with the way to each in Admin", async () => {
    const done = ["you", "retention", "discord"];
    api.fetchSetupState.mockResolvedValue(state(done, ["backups", "ai", "key"]));
    api.finishSetup.mockResolvedValue(
      state(done, ["backups", "ai", "key"], "2026-09-22T12:00:00Z"),
    );
    renderSetup("/setup?step=ready");

    expect(
      await screen.findByText("You skipped 3 steps. You can do them any time in Admin."),
    ).toBeInTheDocument();
    await waitFor(() => expect(api.finishSetup).toHaveBeenCalled());
    expect(screen.getByText("Nobody has checked this server’s backups.")).toBeInTheDocument();
    expect(screen.getByText(/can’t transcribe or summarize sessions/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up backups" })).toHaveAttribute(
      "href",
      "/admin/backup",
    );
    expect(screen.getByRole("link", { name: "Set up AI" })).toHaveAttribute(
      "href",
      "/admin/ai",
    );
    // The key is only ever asked here, and nothing in Admin does it: said,
    // with no link into a wizard that is now closed.
    expect(screen.getByText(/Save a copy of SECRET_KEY/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /encryption key/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /step=/ })).toBeNull();
    for (const link of screen.getAllByRole("link")) {
      expect(link.getAttribute("href")).not.toMatch(/^\/setup/);
    }
    // And the page stays on Ready: it is this visit that finished it.
    expect(screen.getByRole("heading", { level: 1, name: "Wayside Table is ready" })).toBeInTheDocument();
  });

  it("says nothing was left out when nothing was", async () => {
    api.fetchSetupState.mockResolvedValue(state(SETUP_STEPS.map((s) => s.id), []));
    renderSetup("/setup?step=ready");
    expect(
      await screen.findByText("Everything is set up."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/You skipped/)).toBeNull();
    // Whoever set the server up goes on as its administrator (#1848).
    expect(screen.getByRole("link", { name: "Open Admin" })).toHaveAttribute("href", "/admin");
  });
});

/* ── Backups (IS-252) ─────────────────────────────────────────────────────── */

describe("taking a backup and reading it back", () => {
  it("says what it took and what it read", async () => {
    const user = userEvent.setup();
    api.fetchBackupLogs
      .mockResolvedValueOnce([])
      .mockResolvedValue([{ id: "log-1", status: "success" }]);
    api.verifyBackup.mockResolvedValue({
      verified: true,
      path: "/app/backups/nightly/db.dump",
      size_bytes: 1_100_000_000,
      entries: 214,
      taken_at: new Date(Date.now() - 4 * 60_000).toISOString(),
      detail: null,
    });

    renderSetup("/setup?step=backups");
    await screen.findByLabelText("Folder on this server");
    await user.click(screen.getByRole("button", { name: "Back up now" }));

    expect(
      await screen.findByText(/The backup works: 214 tables, 1\.1 GB, 4 minutes ago\./),
    ).toBeInTheDocument();
    expect(api.verifyBackup).toHaveBeenCalledWith("log-1");
  });

  it("says plainly that there was no local copy to read (#753)", async () => {
    const user = userEvent.setup();
    api.fetchBackupLogs
      .mockResolvedValueOnce([])
      .mockResolvedValue([{ id: "log-2", status: "success" }]);
    api.verifyBackup.mockResolvedValue({
      verified: false,
      path: null,
      size_bytes: null,
      entries: null,
      taken_at: "2026-09-22T12:00:00Z",
      detail:
        "No local copy of this backup was found to read back — it may have been shipped off-host, moved, or deleted.",
    });

    renderSetup("/setup?step=backups");
    await screen.findByLabelText("Folder on this server");
    await user.click(screen.getByRole("button", { name: "Back up now" }));

    expect(await screen.findByText(/couldn’t read it back/)).toBeInTheDocument();
    expect(screen.getByText(/No local copy of this backup was found/)).toBeInTheDocument();
    // And it does not pretend the backup itself failed.
    expect(screen.queryByText("The backup didn’t finish")).toBeNull();
  });

  it("names a run that failed, with a way to try again", async () => {
    const user = userEvent.setup();
    api.fetchBackupLogs
      .mockResolvedValueOnce([])
      .mockResolvedValue([
        { id: "log-3", status: "failed", error_message: "pg_dump: no such host" },
      ]);

    renderSetup("/setup?step=backups");
    await screen.findByLabelText("Folder on this server");
    await user.click(screen.getByRole("button", { name: "Back up now" }));

    expect(await screen.findByText("The backup didn’t finish")).toBeInTheDocument();
    expect(screen.getByText("pg_dump: no such host")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(api.verifyBackup).not.toHaveBeenCalled();
  });
});

/* ── The key (IS-253) ─────────────────────────────────────────────────────── */

describe("the key step", () => {
  it("shows no key material, and offers nothing to copy", async () => {
    renderSetup("/setup?step=key");
    // The heading comes from the address, so wait for the step's own body —
    // otherwise this would be reading an empty card and calling it clean.
    expect(
      await screen.findByText(/Without it, a restored backup can’t read/),
    ).toBeInTheDocument();

    expect(document.body.textContent).not.toMatch(/SECRET_KEY\s*=/);
    expect(screen.queryByRole("button", { name: "Copy" })).toBeNull();
    expect(screen.queryByText(/QB_SECRET_KEY/)).toBeNull();
  });

  it("confirms the key this server runs with can read what was stored", async () => {
    renderSetup("/setup?step=key");
    expect(
      await screen.findByText(
        /This server can read all 2 of its encrypted settings/,
      ),
    ).toBeInTheDocument();
  });

  it("names the settings the key cannot read, rather than a count alone", async () => {
    api.fetchSecretsHealth.mockResolvedValue({
      encrypted: ["smtp_config"],
      plaintext: [],
      undecryptable: ["discord_bot_token", "bot_api_key"],
      needs_attention: true,
    });
    renderSetup("/setup?step=key");
    expect(
      await screen.findByText(/can’t read 2 of its 3 encrypted settings/),
    ).toBeInTheDocument();
    expect(screen.getByText(/the bot’s Discord token and the bot’s key/)).toBeInTheDocument();
  });

  it("says there is nothing to check on a server that has stored nothing", async () => {
    api.fetchSecretsHealth.mockResolvedValue({
      encrypted: [],
      plaintext: [],
      undecryptable: [],
      needs_attention: false,
    });
    renderSetup("/setup?step=key");
    expect(
      await screen.findByText(/hasn’t stored any passwords or keys yet/),
    ).toBeInTheDocument();
  });
});

/* ── Discord (IS-256) ─────────────────────────────────────────────────────── */

describe("the bot's key", () => {
  it("is not made until it is asked for, and is then shown once", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=discord");
    await screen.findByLabelText("The bot’s address");

    expect(api.regenerateBotApiKey).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Make a key" }));

    expect(await screen.findByText("BOT_API_KEY=abc123")).toBeInTheDocument();
    expect(screen.getByText(/shows it\s+only once/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make a key" })).toBeNull();
  });

  it("says when the browser didn't copy it (#1687)", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=discord");
    await user.click(await screen.findByRole("button", { name: "Make a key" }));
    await screen.findByText("BOT_API_KEY=abc123");
    // Plain http: there is no clipboard at all.
    const had = Object.getOwnPropertyDescriptor(navigator, "clipboard");
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
    try {
      await user.click(screen.getByRole("button", { name: "Copy" }));
      expect(await screen.findByText(/Your browser didn’t copy it/)).toBeInTheDocument();
    } finally {
      if (had) Object.defineProperty(navigator, "clipboard", had);
      else delete navigator.clipboard;
    }
  });

  it("warns before replacing a key the running bot is using", async () => {
    api.fetchBotSettings.mockResolvedValue({
      bot_url: "http://bot:8081",
      whisper_endpoint_url: "",
      llm_endpoint_url: "",
      api_key_configured: true,
    });
    renderSetup("/setup?step=discord");
    expect(await screen.findByRole("button", { name: "Make a new key" })).toBeInTheDocument();
    expect(screen.getByText(/the bot stops working until you add it/)).toBeInTheDocument();
  });
});

describe("Discord, since D139 dropped the token field", () => {
  it("has no token field, and checks the bot is signed in instead", async () => {
    const user = userEvent.setup();
    renderSetup("/setup?step=discord");
    await screen.findByLabelText("The bot’s address");

    expect(screen.queryByLabelText(/Discord token/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "Check the bot" }));

    expect(await screen.findByText(/signed in as QuestBoard#0420, in 2 Discord servers/)).toBeInTheDocument();
  });

  it("reports when the bot answered but is not signed in", async () => {
    api.getBotIdentity.mockResolvedValue({
      reachable: true,
      key_ok: true,
      discord: "disabled",
      user: null,
      guild_count: null,
      detail: null,
    });
    const user = userEvent.setup();
    renderSetup("/setup?step=discord");
    await screen.findByLabelText("The bot’s address");

    await user.click(screen.getByRole("button", { name: "Check the bot" }));

    expect(
      await screen.findByText(/it isn’t signed in to Discord\./),
    ).toBeInTheDocument();
  });

  it("names a wrong key rather than saying the bot did not answer", async () => {
    api.getBotIdentity.mockResolvedValue({
      reachable: true,
      key_ok: false,
      discord: null,
      user: null,
      guild_count: null,
      detail: "The bot answered but does not have this server's key.",
    });
    const user = userEvent.setup();
    renderSetup("/setup?step=discord");
    await screen.findByLabelText("The bot’s address");

    await user.click(screen.getByRole("button", { name: "Check the bot" }));

    expect(
      await screen.findByText("The bot answered but does not have this server's key."),
    ).toBeInTheDocument();
  });
});

/* ── Who may read it ──────────────────────────────────────────────────────── */

describe("who this page is for", () => {
  it("sends a member to Home, the way Admin does", async () => {
    mockAuth = { user: { id: "u2", is_admin: false }, loading: false };
    renderSetup("/setup?step=you");
    expect(await screen.findByText("Home is here")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1, name: "Your account" })).toBeNull();
  });
});
