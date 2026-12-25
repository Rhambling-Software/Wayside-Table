/**
 * ADMIN-5/6 · Recording & retention — the cap confirm (IS-311) runs against
 * the preview endpoint before every save, and the on-disk table's actions.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminRecording from "./AdminRecording.jsx";

const api = vi.hoisted(() => ({
  fetchRetentionPolicy: vi.fn(),
  fetchAudioRetention: vi.fn(),
  previewRetentionCap: vi.fn(),
  updateRetentionPolicy: vi.fn(),
  setAudioRetention: vi.fn(),
  fetchAdminRecordings: vi.fn(),
  adminRestoreAudio: vi.fn(),
  adminRetryAudio: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const POLICY = {
  audio_mode: "trash_after_approval",
  audio_days: 30,
  transcript_mode: "retain_indefinitely",
  transcript_months: 6,
  max_audio_mode: "retain_indefinitely",
  max_audio_days: null,
  max_transcript_mode: "retain_indefinitely",
  max_transcript_months: null,
};

const RECORDING = (over = {}) => ({
  session_id: "s1",
  session_title: "Session 8",
  campaign_id: "c1",
  campaign_name: "Hollow & Ash",
  audio_processing_status: "failed",
  audio_processing_error: "model not loaded",
  audio_trashed_at: null,
  audio_trashed_by_display_name: null,
  permanent_deletion_at: null,
  audio_file_path: "/audio/s1",
  ...over,
});

function renderPage() {
  render(
    <MemoryRouter>
      <AdminRecording />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRetentionPolicy.mockResolvedValue(POLICY);
  api.fetchAudioRetention.mockResolvedValue({ days: 7 });
  api.previewRetentionCap.mockResolvedValue([]);
  api.updateRetentionPolicy.mockResolvedValue(POLICY);
  api.setAudioRetention.mockResolvedValue({ days: 7 });
  api.fetchAdminRecordings.mockResolvedValue([RECORDING()]);
  api.adminRetryAudio.mockResolvedValue({ detail: "queued" });
  api.adminRestoreAudio.mockResolvedValue({ detail: "restored" });
});

describe("AdminRecording", () => {
  // #879 item 4: retention parity — both sides (audio, transcript), both
  // shapes (default, cap) and the bin, loaded and saved together as one D8
  // setting rather than the legacy's two independent tabs.

  it("loads the current policy, both defaults and caps, into the form", async () => {
    api.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "retain_days",
      audio_days: 14,
      transcript_mode: "retain_months",
      transcript_months: 3,
      max_audio_mode: "retain_days",
      max_audio_days: 90,
      max_transcript_mode: "retain_months",
      max_transcript_months: 12,
    });
    api.fetchAudioRetention.mockResolvedValue({ days: 9 });
    renderPage();

    expect(await screen.findByLabelText("Days")).toHaveValue(14);
    expect(screen.getByLabelText("Months")).toHaveValue(3);
    expect(screen.getByLabelText("The trash keeps audio for")).toHaveValue(9);
    expect(
      screen.getByRole("spinbutton", { name: /No campaign may keep it longer than/ }),
    ).toHaveValue(90);
    expect(
      screen.getByRole("spinbutton", { name: /No campaign may keep them longer than/ }),
    ).toHaveValue(12);
  });

  it("hides the day/month default inputs for modes that don't need a count", async () => {
    api.fetchRetentionPolicy.mockResolvedValue({
      ...POLICY,
      audio_mode: "trash_after_approval",
      transcript_mode: "retain_indefinitely",
    });
    renderPage();
    await screen.findByRole("button", { name: "Save" });

    expect(screen.queryByLabelText("Days")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Months")).not.toBeInTheDocument();
  });

  it("shows an uncapped default and cap as 'No limit', disabled", async () => {
    renderPage();
    await screen.findByRole("button", { name: "Save" });

    const noLimitButtons = screen.getAllByRole("button", { name: "No limit", pressed: true });
    expect(noLimitButtons).toHaveLength(2);
  });

  it("saves every field together — both defaults, both caps and the bin, in one submit", async () => {
    api.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "retain_days",
      audio_days: 14,
      transcript_mode: "retain_months",
      transcript_months: 3,
      max_audio_mode: "retain_days",
      max_audio_days: 90,
      max_transcript_mode: "retain_months",
      max_transcript_months: 12,
    });
    api.fetchAudioRetention.mockResolvedValue({ days: 9 });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.updateRetentionPolicy).toHaveBeenCalledWith({
        audio_mode: "retain_days",
        audio_days: 14,
        transcript_mode: "retain_months",
        transcript_months: 3,
        max_audio_mode: "retain_days",
        max_audio_days: 90,
        max_transcript_mode: "retain_months",
        max_transcript_months: 12,
      }),
    );
    expect(api.setAudioRetention).toHaveBeenCalledWith(9);
  });

  it("shows a banner that promises nothing when one of the two saves fails", async () => {
    api.updateRetentionPolicy.mockRejectedValue(new Error("boom"));
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Not everything was saved")).toBeVisible());
  });

  it("saves straight away when the cap catches nothing new", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    const [asked] = api.previewRetentionCap.mock.calls[0];
    const [saved] = api.updateRetentionPolicy.mock.calls[0];
    // The default is asked about too: campaigns that set nothing follow it.
    expect(asked.audioMode).toBe(saved.audio_mode);
    expect(asked.audioDays).toBe(saved.audio_days);
    expect(asked.transcriptMode).toBe(saved.transcript_mode);
    expect(asked.transcriptMonths).toBe(saved.transcript_months);
    expect(api.setAudioRetention).toHaveBeenCalledWith(7);
    await user.type(screen.getByLabelText("The trash keeps audio for"), "1");
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("confirms first when the cap would catch a campaign, and saves once confirmed", async () => {
    api.previewRetentionCap.mockResolvedValue([
      {
        campaign_id: "camp-1",
        name: "The Salt Crown",
        owner_name: "Rook Tallis",
        owner_last_seen_at: null,
        audio_sessions: 0,
        transcript_sessions: 9,
      },
    ]);
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Save" }));

    const dialog = await screen.findByRole("dialog", { name: "Shorten retention now?" });
    expect(within(dialog).getByText("The Salt Crown")).toBeVisible();
    expect(api.updateRetentionPolicy).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole("button", { name: "Shorten it" }));
    await waitFor(() => expect(api.updateRetentionPolicy).toHaveBeenCalled());
  });

  it("retries a failed recording", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.adminRetryAudio).toHaveBeenCalledWith("s1"));
  });

  it("adds a full stop after a quoted error only when it has none", async () => {
    api.fetchAdminRecordings.mockResolvedValue([
      RECORDING({ session_id: "s1", audio_processing_error: "model not loaded" }),
      RECORDING({
        session_id: "s2",
        session_title: "Session 9",
        audio_processing_error: "Transcription failed: the speech server did not answer.",
      }),
      RECORDING({ session_id: "s3", session_title: "Session 10", audio_processing_error: "Did it hear?" }),
    ]);
    renderPage();

    expect(
      await screen.findByText("The transcriber answered with an error: “model not loaded”. The audio is safe.", {
        exact: false,
      }),
    ).toBeVisible();
    expect(
      screen.getByText(
        "The transcriber answered with an error: “Transcription failed: the speech server did not answer.” The audio is safe.",
        { exact: false },
      ),
    ).toBeVisible();
    expect(screen.getByText(/“Did it hear\?” The audio is safe\./)).toBeVisible();
    expect(screen.queryByText(/\.”\./)).toBeNull();
  });

  it("scrolls inside a named, keyboard-reachable region", async () => {
    renderPage();
    const region = await screen.findByRole("region", { name: "Every recording on disk" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region.querySelector("table")).toHaveClass("atbl--recs");
  });

  it("puts a binned recording back, and says who binned it and when it goes for good", async () => {
    api.fetchAdminRecordings.mockResolvedValue([
      RECORDING({
        audio_processing_status: "trashed",
        audio_processing_error: null,
        audio_trashed_by_display_name: "Tomás",
        audio_trashed_at: "2026-09-14T00:00:00Z",
        permanent_deletion_at: "2026-09-21T00:00:00Z",
      }),
    ]);
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText(/Moved to the trash by Tomás/)).toBeVisible();
    expect(screen.getByText(/goes for good/)).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Put it back" }));
    await waitFor(() => expect(api.adminRestoreAudio).toHaveBeenCalledWith("s1"));
    expect(screen.queryByText("Put back for tonight only")).not.toBeInTheDocument();
  });

  it("says so when the campaign’s window will bin it again tonight", async () => {
    api.fetchAdminRecordings.mockResolvedValue([
      RECORDING({ audio_processing_status: "trashed", audio_processing_error: null }),
    ]);
    api.adminRestoreAudio.mockResolvedValue({
      detail: "The audio is out of the trash. It goes back tonight.",
      returns_to_bin: true,
    });
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Put it back" }));

    const note = (await screen.findByText("Put back for tonight only")).closest(".banner");
    expect(note).toHaveTextContent("It goes back tonight.");
  });

  // #872 (ADMIN-6): "Kept 90 days, as the campaign asks: until 23 November".
  describe("when a recording goes", () => {
    const EXPIRES = "2026-11-23T12:00:00Z";
    const day = new Date(EXPIRES).toLocaleDateString(undefined, { day: "numeric", month: "long" });
    const ready = (over) =>
      RECORDING({
        audio_processing_status: "ready",
        audio_processing_error: null,
        audio_expires_at: EXPIRES,
        audio_retention_mode: "retain_days",
        audio_retention_days: 90,
        audio_retention_source: "campaign",
        content_approved: false,
        ...over,
      });
    const show = async (row) => {
      api.fetchAdminRecordings.mockResolvedValue([row]);
      renderPage();
      await screen.findByText(/Hollow & Ash/);
    };

    it("says the days, whose setting it is, and the day, as the drawing does", async () => {
      await show(ready());
      expect(screen.getByText(`Kept 90 days, as the campaign asks: until ${day}`)).toBeVisible();
    });

    it("says it is the instance's when the campaign uses the instance's", async () => {
      await show(ready({ audio_retention_days: 30, audio_retention_source: "instance" }));
      expect(screen.getByText(`Kept 30 days, as the instance asks: until ${day}`)).toBeVisible();
    });

    it("says the instance allows it when its cap narrowed the campaign's own", async () => {
      await show(ready({ audio_retention_days: 60, audio_retention_source: "cap" }));
      expect(screen.getByText(`Kept 60 days, as the instance allows: until ${day}`)).toBeVisible();
    });

    it("says kept for good when nothing will remove it", async () => {
      await show(
        ready({ audio_expires_at: null, audio_retention_mode: "retain_indefinitely", audio_retention_days: 30 }),
      );
      expect(screen.getByText("Kept for good, as the campaign asks.")).toBeVisible();
    });

    it("waits on the approval, with no date, under bin-once-approved", async () => {
      await show(ready({ audio_expires_at: null, audio_retention_mode: "trash_after_approval" }));
      expect(screen.getByText("Waiting to be approved.")).toBeVisible();
      expect(screen.queryByText(/Kept \d+ days/)).toBeNull();
    });

    it("says when an unapproved one goes anyway, under the instance's limit (D414)", async () => {
      await show(ready({ audio_retention_mode: "trash_after_approval" }));
      expect(
        screen.getByText(`Waiting to be approved. Goes to the trash on ${day} if nobody approves it.`),
      ).toBeVisible();
    });

    it("says an approved recording goes at the next clean-up under bin-once-approved", async () => {
      await show(ready({ audio_retention_mode: "trash_after_approval", content_approved: true }));
      expect(screen.getByText(/Approved, so it goes to the trash at the next nightly clean-up/)).toBeVisible();
    });

    it("leaves a binned recording to its own words", async () => {
      await show(
        ready({
          audio_processing_status: "trashed",
          audio_expires_at: null,
          audio_trashed_at: "2026-09-14T00:00:00Z",
          permanent_deletion_at: "2026-09-21T00:00:00Z",
        }),
      );
      expect(screen.getByText(/goes for good/)).toBeVisible();
      expect(screen.queryByText(/Kept 90 days/)).toBeNull();
    });
  });

  // #1678: a cleared box was saved as 1, for the whole server.
  const LIMITED = {
    ...POLICY,
    audio_mode: "retain_days",
    transcript_mode: "retain_months",
    max_audio_mode: "retain_days",
    max_audio_days: 180,
    max_transcript_mode: "retain_months",
    max_transcript_months: 12,
  };

  it.each([
    ["Days", 1, 36500],
    ["No campaign may keep it longer than days", 1, 36500],
    ["The trash keeps audio for", 7, 36500],
    ["Months", 1, 1200],
    ["No campaign may keep them longer than months", 1, 1200],
  ])("refuses an empty box, or too large a number, for “%s”, and asks and saves nothing", async (label, min, max) => {
    api.fetchRetentionPolicy.mockResolvedValue(LIMITED);
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText(label);
    await user.clear(box);
    await user.click(screen.getByRole("button", { name: "Save" }));

    const says = `Type a whole number from ${min} to ${max}.`;
    expect(await screen.findByText(says)).toBeVisible();
    expect(box).toBeInvalid();
    expect(box).toHaveAccessibleDescription(expect.stringContaining(says));

    await user.type(box, String(max + 1));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(says)).toBeVisible();

    expect(api.previewRetentionCap).not.toHaveBeenCalled();
    expect(api.updateRetentionPolicy).not.toHaveBeenCalled();
    expect(api.setAudioRetention).not.toHaveBeenCalled();
  });

  it("sends the stored number for a box its choice has put away, whatever was typed in it", async () => {
    api.fetchRetentionPolicy.mockResolvedValue(LIMITED);
    const user = userEvent.setup();
    renderPage();
    await user.clear(await screen.findByLabelText("Days"));
    await user.click(screen.getByRole("radio", { name: /Moving it to the trash once approved/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.updateRetentionPolicy).toHaveBeenCalledWith(
        expect.objectContaining({ audio_mode: "trash_after_approval", audio_days: 30, max_audio_days: 180 }),
      ),
    );
  });
});

describe("when the recordings can’t be read again (#1681)", () => {
  it("keeps the ones on screen and says so", async () => {
    const user = userEvent.setup();
    renderPage();

    const again = await screen.findByRole("button", { name: "Try again" });
    api.fetchAdminRecordings.mockRejectedValue(new Error("down"));
    await user.click(again);

    expect(await screen.findByText("Wayside Table couldn’t load the recordings")).toBeVisible();
    expect(screen.getByText(/Session 8/)).toBeVisible();
  });
});
