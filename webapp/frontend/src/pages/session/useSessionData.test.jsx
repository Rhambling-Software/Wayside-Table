/**
 * The session page's data: only the newest read may draw it. A poll that
 * left before a GM's action and lands after it once put the old session back
 * (Withdraw, then "Approved" again until the next poll; J5 in CI).
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { useSessionData } from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";

vi.mock("../../api/sessions.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchSession: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchMembers: vi.fn(async () => []),
}));

function deferred() {
  let resolve;
  const promise = new Promise((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

const session = (approved) => ({ id: "s1", campaign_id: "c1", content_approved: approved });

describe("useSessionData", () => {
  it("keeps the newer answer when an older read lands after it", async () => {
    sessionsApi.fetchSession.mockResolvedValueOnce(session(true));
    const { result } = renderHook(() => useSessionData("s1"));
    await waitFor(() => expect(result.current.session?.content_approved).toBe(true));

    // A poll leaves, then the GM withdraws and the page reads again.
    const poll = deferred();
    sessionsApi.fetchSession.mockReturnValueOnce(poll.promise);
    sessionsApi.fetchSession.mockResolvedValueOnce(session(false));
    let polled;
    await act(async () => {
      polled = result.current.load();
      await result.current.load();
    });
    expect(result.current.session.content_approved).toBe(false);

    // The poll's answer, from before the withdrawal, arrives last.
    await act(async () => {
      poll.resolve(session(true));
      await polled;
    });
    expect(result.current.session.content_approved).toBe(false);
  });
});
