/**
 * Tests for the attendance auto-fill proposals API client (#114).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method/body. Other `sessions.js`
 * exports predate this file and aren't retroactively covered here.
 */

import { request, requestList } from "./client.js";
import {
  applyAttendanceProposals,
  dismissAttendanceProposals,
  fetchAttendanceProposals,
  fetchAuditLog,
  fetchRetentionPolicy,
  updateRetentionPolicy,
} from "./sessions.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
  requestList: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("sessions API client — attendance auto-fill proposals (#114)", () => {
  it("fetches attendance proposals for a session", () => {
    fetchAttendanceProposals("session-1");
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals",
      {}
    );
  });

  it("passes an abort signal through to fetchAttendanceProposals", () => {
    const signal = new AbortController().signal;
    fetchAttendanceProposals("session-1", { signal });
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals",
      { signal }
    );
  });

  it("applies attendance proposals with a POST", () => {
    applyAttendanceProposals("session-1");
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals/apply",
      { method: "POST" }
    );
  });

  it("dismisses attendance proposals with a DELETE", () => {
    dismissAttendanceProposals("session-1");
    expect(request).toHaveBeenCalledWith(
      "/api/sessions/session-1/attendance-proposals",
      { method: "DELETE" }
    );
  });
});

describe("sessions API client — audit log (#120)", () => {
  it("builds a querystring with only the provided params", async () => {
    requestList.mockResolvedValue({ items: [], total: 0 });

    await fetchAuditLog({ limit: 50, offset: 0, event: "campaign." });

    expect(requestList).toHaveBeenCalledWith(
      "/api/admin/audit-log?limit=50&offset=0&event=campaign.",
      {},
    );
  });

  it("omits params that are empty or unset", async () => {
    requestList.mockResolvedValue({ items: [], total: 0 });

    await fetchAuditLog({ limit: 50, offset: 0, event: "", actorId: "", campaignId: undefined });

    expect(requestList).toHaveBeenCalledWith(
      "/api/admin/audit-log?limit=50&offset=0",
      {},
    );
  });

  it("includes offset 0 (falsy but meaningful)", async () => {
    requestList.mockResolvedValue({ items: [], total: 0 });

    await fetchAuditLog({ offset: 0 });

    expect(requestList).toHaveBeenCalledWith("/api/admin/audit-log?offset=0", {});
  });

  it("includes actorId, campaignId, since, and until when provided", async () => {
    requestList.mockResolvedValue({ items: [], total: 0 });

    await fetchAuditLog({
      actorId: "11111111-1111-1111-1111-111111111111",
      campaignId: "22222222-2222-2222-2222-222222222222",
      since: "2026-01-01T00:00",
      until: "2026-01-02T00:00",
    });

    expect(requestList).toHaveBeenCalledWith(
      "/api/admin/audit-log?actor_id=11111111-1111-1111-1111-111111111111"
        + "&campaign_id=22222222-2222-2222-2222-222222222222"
        + "&since=2026-01-01T00%3A00&until=2026-01-02T00%3A00",
      {},
    );
  });

  it("sends no query string at all when no params are given", async () => {
    requestList.mockResolvedValue({ items: [], total: 0 });

    await fetchAuditLog();

    expect(requestList).toHaveBeenCalledWith("/api/admin/audit-log", {});
  });

  it("passes an abort signal through", async () => {
    requestList.mockResolvedValue({ items: [], total: 0 });
    const signal = new AbortController().signal;

    await fetchAuditLog({ limit: 50 }, { signal });

    expect(requestList).toHaveBeenCalledWith("/api/admin/audit-log?limit=50", { signal });
  });

  it("maps requestList's { items, total } to { entries, total } (X-Total-Count)", async () => {
    requestList.mockResolvedValue({ items: [{ id: "audit-1" }], total: 42 });

    await expect(fetchAuditLog({ limit: 50 })).resolves.toEqual({
      entries: [{ id: "audit-1" }],
      total: 42,
    });
  });
});

describe("sessions API client — retention policy (#119)", () => {
  it("fetches the instance retention policy with a GET", () => {
    fetchRetentionPolicy();
    expect(request).toHaveBeenCalledWith("/api/admin/settings/retention");
  });

  it("saves the instance retention policy with a PUT", () => {
    updateRetentionPolicy({
      audio_mode: "retain_days",
      audio_days: 14,
      transcript_mode: "retain_months",
      transcript_months: 6,
    });

    expect(request).toHaveBeenCalledWith("/api/admin/settings/retention", {
      method: "PUT",
      body: JSON.stringify({
        audio_mode: "retain_days",
        audio_days: 14,
        transcript_mode: "retain_months",
        transcript_months: 6,
      }),
    });
  });
});
