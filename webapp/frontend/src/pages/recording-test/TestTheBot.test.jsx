/**
 * "Test the bot" (CAMP-13, D124, #824): the launch, the running stages, the
 * result and the kept list.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TestTheBot from "./TestTheBot.jsx";
import * as api from "../../api/recordingTests.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/recordingTests.js", () => ({
  startRecordingTest: vi.fn(),
  fetchRecordingTests: vi.fn(),
  fetchRecordingTest: vi.fn(),
  stopRecordingTest: vi.fn(),
  deleteRecordingTest: vi.fn(),
}));

const auth = vi.hoisted(() => ({ user: { id: "u-dana", display_name: "Dana Whitlock", is_admin: false } }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

const CAMPAIGN = { id: "camp-1", name: "The Amberwake Accord", guild_id: "g-1" };

function renderIt(campaign = CAMPAIGN) {
  return render(<TestTheBot campaignId={campaign.id} campaign={campaign} />);
}

beforeEach(() => {
  api.fetchRecordingTests.mockResolvedValue([]);
  auth.user = { id: "u-dana", display_name: "Dana Whitlock", is_admin: false };
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("the launch", () => {
  it("offers the launch by default, delete-when-closed chosen", async () => {
    renderIt();
    expect(await screen.findByRole("heading", { name: "Test the bot" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Delete the results/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Keep them as a test run/ })).not.toBeChecked();
  });

  it("is off with a reason when the campaign has no Discord server", async () => {
    renderIt({ ...CAMPAIGN, guild_id: null });
    const btn = await screen.findByRole("button", { name: /Test the bot/ });
    expect(btn).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText(/No Discord server is set up/)).toBeInTheDocument();
  });

  it("starts a test and moves to the running view", async () => {
    api.startRecordingTest.mockResolvedValue({
      id: "t-1",
      keep: false,
      status: "recording",
      stages: {},
      started_by_name: "Dana",
      created_at: "2026-09-27T19:00:00Z",
    });
    api.fetchRecordingTest.mockResolvedValue({
      id: "t-1",
      keep: false,
      status: "recording",
      stages: { recording: { started_at: "2026-09-27T19:00:00Z" } },
      started_by_name: "Dana",
      created_at: "2026-09-27T19:00:00Z",
      live: { elapsed_seconds: 4, heard: {} },
    });
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
    const title = await screen.findByRole("heading", { name: "Testing the bot" });
    expect(screen.getByText(/Started by Dana/)).toBeInTheDocument();
    // The button that started it is gone, so its title has the focus (#1686).
    await waitFor(() => expect(title).toHaveFocus());
  });

  it("shows the server's own refusal after a press (409)", async () => {
    api.startRecordingTest.mockRejectedValue(
      new ApiError("Nobody is in a voice channel. Join one, then test.", 409, {}),
    );
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
    expect(await screen.findByText("Nobody is in a voice channel. Join one, then test.")).toBeInTheDocument();
  });

  it("D223: an administrator reads a server matter as their own to fix, with a way into Admin", async () => {
    auth.user = { ...auth.user, is_admin: true };
    api.startRecordingTest.mockRejectedValue(
      new ApiError("The bot isn't set up on this server. Only Dana can set it up.", 503, {}),
    );
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
    expect(await screen.findByText("You run this server.")).toBeInTheDocument();
    expect(screen.queryByText(/Only Dana can set it up/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Admin → Discord" })).toHaveAttribute("href", "/admin/discord");
  });

  it("D223: an administrator still reads the plain sentence for a refusal that isn't the server's", async () => {
    auth.user = { ...auth.user, is_admin: true };
    api.startRecordingTest.mockRejectedValue(
      new ApiError("Nobody is in a voice channel. Join one, then test.", 409, {}),
    );
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
    expect(await screen.findByText("Nobody is in a voice channel. Join one, then test.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin → Discord" })).not.toBeInTheDocument();
  });

  it("D223: a non-administrator reads the server's own sentence, never the short one", async () => {
    api.startRecordingTest.mockRejectedValue(
      new ApiError("The bot needs updating before it can run a test.", 409, {}),
    );
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
    expect(await screen.findByText("The bot needs updating before it can run a test.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin → Discord" })).not.toBeInTheDocument();
  });
});

describe("a run already going", () => {
  it("picks up a running test on load, and offers Stop early", async () => {
    api.fetchRecordingTests.mockResolvedValue([
      { id: "t-2", keep: true, status: "recording", stages: {}, started_by_name: "Dana", created_at: "2026-09-27T19:00:00Z" },
    ]);
    api.fetchRecordingTest.mockResolvedValue({
      id: "t-2",
      keep: true,
      status: "recording",
      stages: {},
      started_by_name: "Dana",
      created_at: "2026-09-27T19:00:00Z",
      live: { elapsed_seconds: 12, heard: {} },
    });
    renderIt();
    expect(await screen.findByRole("button", { name: "Stop early" })).toBeInTheDocument();
  });
});

describe("the result", () => {
  const DONE = {
    id: "t-3",
    keep: false,
    status: "done",
    failed_stage: null,
    error: null,
    stages: {
      recording: { started_at: "2026-09-27T19:00:00Z", finished_at: "2026-09-27T19:00:30Z" },
      handing_over: { started_at: "2026-09-27T19:00:30Z", finished_at: "2026-09-27T19:00:32Z" },
      transcribing: { started_at: "2026-09-27T19:00:32Z", finished_at: "2026-09-27T19:00:46Z" },
      summarising: { started_at: "2026-09-27T19:00:46Z", finished_at: "2026-09-27T19:00:49Z" },
    },
    started_by_name: "Dana",
    created_at: "2026-09-27T19:00:00Z",
    transcript: "Dana: can everyone hear me?",
    summary: "Dana checked the table could be heard before Session 14.",
  };

  // An unkept, finished test never comes back from `GET …/recording-tests`
  // (the server returns only the kept ones and any still running), so these
  // reach the result view the way the page actually would: through the start
  // that put it in view in the first place, not by pre-seeding the list.
  async function reachResult(test) {
    api.startRecordingTest.mockResolvedValue({ id: test.id, keep: test.keep, status: "recording", stages: {} });
    api.fetchRecordingTest.mockResolvedValue(test);
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
  }

  it("shows every stage done, the transcript and the summary, deleted by default", async () => {
    await reachResult(DONE);
    expect(await screen.findByRole("heading", { name: "The test worked" })).toBeInTheDocument();
    expect(screen.getByText(DONE.summary)).toBeInTheDocument();
    expect(screen.getByText("Deleted when you close this.")).toBeInTheDocument();
  });

  it("says when the test ran but the audio didn't decode (#1492)", async () => {
    await reachResult({ ...DONE, heard: { speakers: [], silent: [], unlinked: 0, audio_damaged: true } });
    expect(
      await screen.findByRole("heading", { name: "The test ran, but the audio was garbled" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The audio isn’t coming through clearly")).toBeInTheDocument();
  });

  it("says when the test worked but real recordings aren't processed (#1877)", async () => {
    await reachResult({ ...DONE, heard: { ...DONE.heard, recordings_off: true } });
    expect(
      await screen.findByRole("heading", { name: "The test worked, but a real recording would wait" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The server isn’t processing recordings")).toBeInTheDocument();
  });

  it("warns while it records when the audio isn't decoding (#1492)", async () => {
    api.startRecordingTest.mockResolvedValue({ id: "t-4", keep: false, status: "recording", stages: {} });
    api.fetchRecordingTest.mockResolvedValue({
      id: "t-4",
      keep: false,
      status: "recording",
      stages: {},
      started_by_name: "Dana",
      created_at: "2026-09-27T19:00:00Z",
      live: { elapsed_seconds: 20, heard: {}, audio_damaged: true },
    });
    renderIt();
    await userEvent.click(await screen.findByRole("button", { name: /Test the bot/ }));
    expect(await screen.findByText("The audio isn’t coming through clearly")).toBeInTheDocument();
    expect(screen.getByText(/Let the test finish/)).toBeInTheDocument();
  });

  it("closing an unkept result deletes it", async () => {
    api.deleteRecordingTest.mockResolvedValue(undefined);
    await reachResult(DONE);
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(api.deleteRecordingTest).toHaveBeenCalledWith("camp-1", "t-3"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Test the bot" })).toHaveFocus());
  });

  it("says when closing an unkept result couldn’t delete it, and keeps it open (#1681)", async () => {
    api.deleteRecordingTest.mockRejectedValue(new ApiError("down", 502));
    await reachResult(DONE);
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    expect(await screen.findByText("Wayside Table couldn’t delete the test.")).toBeVisible();
    expect(screen.getByRole("heading", { name: "The test worked" })).toBeInTheDocument();
  });

  it("closes a result that is already gone (#1681)", async () => {
    api.deleteRecordingTest.mockRejectedValue(new ApiError("gone", 404));
    await reachResult(DONE);
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "The test worked" })).not.toBeInTheDocument());
  });

  it("names who can fix a stopped-at-transcription failure", async () => {
    const failed = {
      ...DONE,
      status: "failed",
      failed_stage: "transcribing",
      error: "It didn't answer within 60 seconds.",
      transcript: null,
      summary: null,
    };
    await reachResult(failed);
    expect(await screen.findByText(/its administrators can fix it/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin → AI" })).not.toBeInTheDocument();
  });

  it("D223: an administrator reads a stopped-at-transcription failure as their own, with a way into Admin", async () => {
    auth.user = { ...auth.user, is_admin: true };
    const failed = {
      ...DONE,
      status: "failed",
      failed_stage: "transcribing",
      error: "It didn't answer within 60 seconds.",
      transcript: null,
      summary: null,
    };
    await reachResult(failed);
    expect(await screen.findByText(/and you run this server/)).toBeInTheDocument();
    expect(screen.queryByText(/its administrators can fix it/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Admin → AI" })).toHaveAttribute("href", "/admin/ai");
  });

  it("D223 doesn't apply to a summariser failure — it's the campaign's own, admin or not", async () => {
    auth.user = { ...auth.user, is_admin: true };
    const failed = {
      ...DONE,
      status: "failed",
      failed_stage: "summarising",
      error: "That model isn't loaded.",
      transcript: null,
      summary: null,
    };
    await reachResult(failed);
    expect(await screen.findByText(/models that do the work/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin → AI" })).not.toBeInTheDocument();
  });
});

describe("the kept list", () => {
  it("says none kept when there are none", async () => {
    renderIt();
    expect(await screen.findByText(/None kept/)).toBeInTheDocument();
  });

  it("lists a kept run, and Open shows its result again", async () => {
    const kept = {
      id: "t-9",
      keep: true,
      status: "done",
      failed_stage: null,
      stages: {},
      started_by_name: "Dana",
      created_at: "2026-09-27T19:00:00Z",
      transcript: "…",
      summary: "…",
    };
    api.fetchRecordingTests.mockResolvedValue([kept]);
    api.fetchRecordingTest.mockResolvedValue(kept);
    renderIt();
    const row = await screen.findByText(/Dana · worked/);
    await userEvent.click(within(row.closest("li")).getByRole("button", { name: "Open" }));
    const title = await screen.findByRole("heading", { name: "The test worked" });
    await waitFor(() => expect(title).toHaveFocus());
  });

  it("asks before deleting a kept run, and names what goes (D12)", async () => {
    const kept = {
      id: "t-9",
      keep: true,
      status: "done",
      failed_stage: null,
      stages: {},
      started_by_name: "Dana",
      created_at: "2026-09-27T19:00:00Z",
    };
    api.fetchRecordingTests.mockResolvedValue([kept]);
    api.deleteRecordingTest.mockResolvedValue(undefined);
    renderIt();
    const row = await screen.findByText(/Dana · worked/);
    await userEvent.click(within(row.closest("li")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Delete this test run?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete it" }));
    await waitFor(() => expect(api.deleteRecordingTest).toHaveBeenCalledWith("camp-1", "t-9"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Test runs" })).toHaveFocus());
  });

  it("says a refused delete inside the question it answers (#1681)", async () => {
    api.fetchRecordingTests.mockResolvedValue([
      {
        id: "t-9",
        keep: true,
        status: "done",
        failed_stage: null,
        stages: {},
        started_by_name: "Dana",
        created_at: "2026-09-27T19:00:00Z",
      },
    ]);
    api.deleteRecordingTest.mockRejectedValue(new ApiError("down", 502));
    renderIt();
    const row = await screen.findByText(/Dana · worked/);
    await userEvent.click(within(row.closest("li")).getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete it" }));
    expect(await within(dialog).findByText("Wayside Table couldn’t delete the test.")).toBeVisible();
  });
});

it("says a running test could not be read, not that there is none (#1687)", async () => {
  const running = { id: "t-1", keep: false, status: "recording", stages: {}, started_by_name: "Dana", created_at: "2026-09-27T19:00:00Z" };
  api.fetchRecordingTests.mockResolvedValue([running]);
  api.fetchRecordingTest.mockRejectedValueOnce(new Error("lost"));
  renderIt();
  expect(await screen.findByText("Wayside Table couldn’t load this test run.")).toBeInTheDocument();
  expect(screen.queryByRole("radio", { name: /Delete the results/ })).toBeNull();
  api.fetchRecordingTest.mockResolvedValue({ ...running, live: { elapsed_seconds: 4, heard: {} } });
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(screen.queryByText("Wayside Table couldn’t load this test run.")).toBeNull());
  expect(screen.queryByRole("radio", { name: /Delete the results/ })).toBeNull();
});
