/**
 * An import from its upload to its answer (#1054): the state both import
 * forms draw. Sending, waiting, being read, done, failed; asking only while
 * the tab is shown and the form is there; and finding an import again on the
 * way back to the page.
 */

import { act, renderHook } from "@testing-library/react";
import { onApiWrite } from "../api/client.js";
import {
  IMPORT_POLL_GIVE_UP,
  IMPORT_POLL_MAX_MS,
  IMPORT_POLL_MS,
  pollDelay,
  useCampaignImport,
} from "./useCampaignImport.js";

const api = vi.hoisted(() => ({
  importCampaign: vi.fn(),
  fetchImportJob: vi.fn(),
  fetchLatestImportJob: vi.fn(),
}));
vi.mock("../api/campaigns.js", () => ({
  importCampaign: api.importCampaign,
  fetchImportJob: api.fetchImportJob,
  fetchLatestImportJob: api.fetchLatestImportJob,
}));

const RESULT = { id: "c7", name: "The Amberwake Accord", unlinked_member_count: 4 };
const job = (status, more = {}) => ({
  id: "job-1",
  status,
  created_at: "2026-10-05T10:00:00Z",
  result: null,
  status_code: null,
  detail: null,
  ...more,
});
const file = new File(["zip"], "a.zip", { type: "application/zip" });

function setVisibility(state) {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
  document.dispatchEvent(new Event("visibilitychange"));
}

/** Let the promises that are already resolved run. */
const settle = () => act(async () => {});
const tick = (ms = IMPORT_POLL_MS) => act(async () => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  api.fetchLatestImportJob.mockResolvedValue(null);
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
  setVisibility("visible");
});

describe("useCampaignImport", () => {
  it("is idle until a file is sent, and busy while it is", async () => {
    let answer;
    api.importCampaign.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const { result } = renderHook(() => useCampaignImport());
    await settle();
    expect(result.current.phase).toBe("idle");
    expect(result.current.busy).toBe(false);

    act(() => void result.current.run(file));
    expect(result.current.phase).toBe("sending");
    expect(result.current.sending).toBe(true);
    expect(result.current.underWay).toBe(false);
    expect(api.importCampaign).toHaveBeenCalledWith(file);

    await act(async () => answer(job("waiting")));
    expect(result.current.phase).toBe("waiting");
    expect(result.current.sending).toBe(false);
    expect(result.current.underWay).toBe(true);
  });

  it("follows the job from waiting to being read to done", async () => {
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob
      .mockResolvedValueOnce(job("waiting"))
      .mockResolvedValueOnce(job("working"))
      .mockResolvedValueOnce(job("done", { result: RESULT }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    expect(result.current.phase).toBe("waiting");
    expect(api.fetchImportJob).not.toHaveBeenCalled();

    await tick();
    expect(api.fetchImportJob).toHaveBeenCalledWith("job-1");
    expect(result.current.phase).toBe("waiting");
    await tick();
    expect(result.current.phase).toBe("reading");
    expect(result.current.underWay).toBe(true);
    await tick();
    expect(result.current.phase).toBe("done");
    expect(result.current.imported).toEqual(RESULT);
    expect(result.current.busy).toBe(false);

    // Over: it is not asked after again.
    await tick(IMPORT_POLL_MS * 5);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(3);
  });

  it("tells the readers of the campaign list once the campaign exists", async () => {
    const heard = [];
    const stop = onApiWrite((write) => heard.push(write));
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob.mockResolvedValue(job("done", { result: RESULT }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    expect(heard).toEqual([]);
    await tick();
    expect(heard).toEqual([{ method: "POST", path: "/api/campaigns/import" }]);
    stop();
  });

  it("ends on the server's sentence and status when the file is refused", async () => {
    const detail = "data.json is not a Wayside Table export: it must hold one object.";
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob.mockResolvedValue(job("failed", { status_code: 422, detail }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    await tick();

    expect(result.current.phase).toBe("failed");
    expect(result.current.failed).toBe(true);
    expect(result.current.error.status).toBe(422);
    expect(result.current.error.body).toEqual({ detail });
    expect(result.current.error.fromJob).toBe(true);
    expect(result.current.imported).toBeNull();
  });

  it("hands on a refusal of the upload itself as it came", async () => {
    const refused = Object.assign(new Error("too big"), { status: 413, body: { detail: "too big" } });
    api.importCampaign.mockRejectedValue(refused);
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    expect(result.current.phase).toBe("failed");
    expect(result.current.error).toBe(refused);
    expect(api.fetchImportJob).not.toHaveBeenCalled();
  });

  it("can be the answer already, when the server had read it by then", async () => {
    api.importCampaign.mockResolvedValue(job("done", { result: RESULT }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    expect(result.current.imported).toEqual(RESULT);
    await tick(IMPORT_POLL_MS * 3);
    expect(api.fetchImportJob).not.toHaveBeenCalled();
  });

  it("keeps asking through a failed ask, and gives up on a job that is gone", async () => {
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob
      .mockRejectedValueOnce(new Error("offline"))
      .mockRejectedValueOnce(Object.assign(new Error("gone"), { status: 404 }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    await tick();
    expect(result.current.phase).toBe("waiting");
    await tick();
    expect(result.current.phase).toBe("failed");
    expect(result.current.error.fromJob).toBeUndefined();
  });

  it("does not ask while the tab is hidden, and asks at once when it is shown", async () => {
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob.mockResolvedValue(job("working"));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));

    act(() => setVisibility("hidden"));
    await tick(IMPORT_POLL_MS * 10);
    expect(api.fetchImportJob).not.toHaveBeenCalled();
    expect(result.current.phase).toBe("waiting");

    act(() => setVisibility("visible"));
    await tick(0);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(1);
    expect(result.current.phase).toBe("reading");
    await tick();
    expect(api.fetchImportJob).toHaveBeenCalledTimes(2);
  });

  it("stops asking when the form goes away", async () => {
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob.mockResolvedValue(job("working"));
    const { result, unmount } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    await tick();
    expect(api.fetchImportJob).toHaveBeenCalledTimes(1);
    unmount();
    await tick(IMPORT_POLL_MS * 10);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(1);
  });
});

describe("useCampaignImport — coming back to the page", () => {
  it("picks up an import still under way, and follows it", async () => {
    api.fetchLatestImportJob.mockResolvedValue(job("working"));
    api.fetchImportJob.mockResolvedValue(job("done", { result: RESULT }));
    const { result } = renderHook(() => useCampaignImport());
    await settle();
    expect(result.current.phase).toBe("reading");
    expect(result.current.found).toBe(true);
    expect(api.importCampaign).not.toHaveBeenCalled();
    await tick();
    expect(result.current.imported).toEqual(RESULT);
  });

  it("does not show a clone as an import under way", async () => {
    api.fetchLatestImportJob.mockResolvedValue(job("working", { kind: "clone" }));
    const { result } = renderHook(() => useCampaignImport());
    await settle();
    expect(result.current.phase).toBe("idle");
    expect(result.current.found).toBe(false);
    await tick();
    expect(api.fetchImportJob).not.toHaveBeenCalled();
  });

  it("shows an import that ended meanwhile once, and not the next time", async () => {
    api.fetchLatestImportJob.mockResolvedValue(job("done", { result: RESULT }));
    const first = renderHook(() => useCampaignImport());
    await settle();
    expect(first.result.current.imported).toEqual(RESULT);
    expect(first.result.current.found).toBe(true);
    first.unmount();

    const second = renderHook(() => useCampaignImport());
    await settle();
    expect(second.result.current.phase).toBe("idle");
    expect(second.result.current.found).toBe(false);
  });

  it("shows a refusal that arrived meanwhile once, too", async () => {
    api.fetchLatestImportJob.mockResolvedValue(
      job("failed", { status_code: 422, detail: "data.json is not valid JSON" }),
    );
    const first = renderHook(() => useCampaignImport());
    await settle();
    expect(first.result.current.failed).toBe(true);
    expect(first.result.current.error.body.detail).toBe("data.json is not valid JSON");
    first.unmount();
    const second = renderHook(() => useCampaignImport());
    await settle();
    expect(second.result.current.phase).toBe("idle");
  });

  it("does not show again an answer this form already showed", async () => {
    api.importCampaign.mockResolvedValue(job("done", { result: RESULT }));
    const first = renderHook(() => useCampaignImport());
    await act(async () => first.result.current.run(file));
    expect(first.result.current.imported).toEqual(RESULT);
    first.unmount();

    api.fetchLatestImportJob.mockResolvedValue(job("done", { result: RESULT }));
    const second = renderHook(() => useCampaignImport());
    await settle();
    expect(second.result.current.phase).toBe("idle");
  });

  it("starts clean when there is none, or the asking fails", async () => {
    api.fetchLatestImportJob.mockRejectedValue(new Error("offline"));
    const { result } = renderHook(() => useCampaignImport());
    await settle();
    expect(result.current.phase).toBe("idle");
    expect(result.current.found).toBe(false);
    expect(result.current.failed).toBe(false);
  });

  it("does not write an old import over one just started", async () => {
    let latest;
    api.fetchLatestImportJob.mockReturnValue(new Promise((resolve) => (latest = resolve)));
    api.importCampaign.mockResolvedValue(job("waiting", { id: "job-2" }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    await act(async () => latest(job("done", { result: RESULT })));
    expect(result.current.phase).toBe("waiting");
    expect(result.current.found).toBe(false);
    expect(result.current.imported).toBeNull();
  });
});

describe("useCampaignImport — when the server stops answering for the job", () => {
  it("waits 2, 4, 8, 16 seconds and then 30, never longer", () => {
    expect([1, 2, 3, 4, 5, 6, 20].map(pollDelay)).toEqual([
      2000, 4000, 8000, 16000, 30000, 30000, 30000,
    ]);
    expect(IMPORT_POLL_MAX_MS).toBe(30000);
  });

  it("asks more slowly each time it fails, and at the usual pace again once answered", async () => {
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob
      .mockRejectedValueOnce(Object.assign(new Error("bad gateway"), { status: 502 }))
      .mockRejectedValueOnce(Object.assign(new Error("bad gateway"), { status: 502 }))
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(job("working"));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));

    await tick(IMPORT_POLL_MS); // the first ask, which fails
    expect(api.fetchImportJob).toHaveBeenCalledTimes(1);
    await tick(1999);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(1);
    await tick(1); // 2 s after the first failure
    expect(api.fetchImportJob).toHaveBeenCalledTimes(2);
    await tick(3999);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(2);
    await tick(1); // 4 s after the second
    expect(api.fetchImportJob).toHaveBeenCalledTimes(3);
    await tick(8000); // 8 s after the third: answered
    expect(api.fetchImportJob).toHaveBeenCalledTimes(4);
    expect(result.current.phase).toBe("reading");
    expect(result.current.lost).toBe(false);
    // Answered, so the count starts again: two seconds, not sixteen.
    await tick(IMPORT_POLL_MS);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(5);
  });

  it("stops asking after enough failures in a row, says so, and asks again when told to", async () => {
    api.importCampaign.mockResolvedValue(job("working"));
    api.fetchImportJob.mockRejectedValue(Object.assign(new Error("unavailable"), { status: 503 }));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));

    await tick(IMPORT_POLL_MS + 2000 + 4000 + 8000 + 16000 + 30000);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(IMPORT_POLL_GIVE_UP);
    expect(result.current.lost).toBe(true);
    // Still the import it was: not failed, and not asked after any more.
    expect(result.current.phase).toBe("reading");
    expect(result.current.failed).toBe(false);
    await tick(10 * 60 * 1000);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(IMPORT_POLL_GIVE_UP);
    // Nor when the tab comes back to the front.
    act(() => setVisibility("hidden"));
    act(() => setVisibility("visible"));
    await tick(5000);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(IMPORT_POLL_GIVE_UP);

    api.fetchImportJob.mockResolvedValue(job("done", { result: RESULT }));
    act(() => result.current.retry());
    expect(result.current.lost).toBe(false);
    await tick(0); // at once
    expect(api.fetchImportJob).toHaveBeenCalledTimes(IMPORT_POLL_GIVE_UP + 1);
    expect(result.current.imported).toEqual(RESULT);
  });

  it("starts counting afresh when asked again and the server is still down", async () => {
    api.importCampaign.mockResolvedValue(job("waiting"));
    api.fetchImportJob.mockRejectedValue(new Error("offline"));
    const { result } = renderHook(() => useCampaignImport());
    await act(async () => result.current.run(file));
    await tick(IMPORT_POLL_MS + 2000 + 4000 + 8000 + 16000 + 30000);
    expect(result.current.lost).toBe(true);

    act(() => result.current.retry());
    await tick(0);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(IMPORT_POLL_GIVE_UP + 1);
    expect(result.current.lost).toBe(false);
    await tick(2000 + 4000 + 8000 + 16000 + 30000);
    expect(api.fetchImportJob).toHaveBeenCalledTimes(2 * IMPORT_POLL_GIVE_UP);
    expect(result.current.lost).toBe(true);
  });
});
