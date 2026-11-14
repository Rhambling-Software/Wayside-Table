/**
 * SendToFoundry (#9, D343 to D345): when it is drawn at all, each state it
 * moves through, the polling and where it stops, Send again with `force`, and
 * the warning and the conjured-NPC line.
 */

import { act, fireEvent, render, screen } from "@testing-library/react";
import SendToFoundry, { JOURNAL_DONE, POLL_FOR_MS, POLL_MS, SAYS } from "./SendToFoundry.jsx";

const api = vi.hoisted(() => ({ fetchFoundry: vi.fn(), fetchPushStatus: vi.fn(), pushToFoundry: vi.fn() }));
vi.mock("../api/foundry.js", () => api);

const CAMPAIGN = "c1";
const SOURCE = { campaignId: CAMPAIGN, sourceType: "lore_entry", sourceId: "e1", name: "Aldous Pellow" };
const PAIRED = { world: { world_title: "W", system_id: "pf2e" }, world_system_mismatch: null, can_send: true, can_send_journal: true };

const command = (over = {}) => ({
  id: "k1",
  kind: "create_actor",
  label: "Aldous Pellow",
  status: "queued",
  created_at: "2026-11-09T10:00:00Z",
  error: null,
  ...over,
});
const standing = (over = {}) => ({ linked: false, last_pushed_at: null, command: null, ...over });

function setup(props = {}) {
  const view = render(<SendToFoundry {...SOURCE} {...props} />);
  return view;
}
/** userEvent waits on real timers, which a fake clock never fires; a click is enough here. */
const click = (el) =>
  act(async () => {
    fireEvent.click(el);
  });
const settle = () => act(async () => {});
const tick = (ms) => act(async () => vi.advanceTimersByTimeAsync(ms));
const sendButton = (name = "Send to Foundry: Aldous Pellow") => screen.getByRole("button", { name });

beforeEach(() => {
  vi.useFakeTimers();
  api.fetchFoundry.mockResolvedValue(PAIRED);
  api.fetchPushStatus.mockResolvedValue(standing());
  api.pushToFoundry.mockResolvedValue({ command: command(), delivery: "now" });
});
afterEach(() => {
  vi.clearAllMocks();
  vi.useRealTimers();
});

describe("SendToFoundry · when it is drawn", () => {
  it("is drawn for a paired world with no mismatch, with its sub-line", async () => {
    setup();
    await settle();
    expect(sendButton()).toHaveTextContent(SAYS.button);
    expect(screen.getByText("To Foundry’s actors")).toBeInTheDocument();
  });

  it.each([
    ["no world is paired", { world: null, world_system_mismatch: null, can_send: false }],
    ["the world runs another system", { ...PAIRED, world_system_mismatch: { campaign: "pf2e", world: "dnd5e" }, can_send: false }],
    ["the game system has no Foundry adapter", { ...PAIRED, can_send: false }],
  ])("is absent, not greyed, when %s", async (_why, status) => {
    api.fetchFoundry.mockResolvedValue(status);
    const { container } = setup();
    await settle();
    expect(container).toBeEmptyDOMElement();
    expect(api.fetchPushStatus).not.toHaveBeenCalled();
  });

  it("is drawn for a journal when a world is paired, whatever its system (#13)", async () => {
    api.fetchFoundry.mockResolvedValue({
      ...PAIRED,
      world_system_mismatch: { campaign: "pf2e", world: "dnd5e" },
      can_send: false,
      can_send_journal: true,
    });
    setup({ journal: true });
    await settle();
    expect(screen.getByText(SAYS.subJournal)).toBeInTheDocument();
  });

  it("is absent for a journal when no world is paired", async () => {
    api.fetchFoundry.mockResolvedValue({ world: null, world_system_mismatch: null, can_send: false, can_send_journal: false });
    const { container } = setup({ journal: true });
    await settle();
    expect(container).toBeEmptyDOMElement();
  });

  it("is absent when the status cannot be read (a player has none)", async () => {
    api.fetchFoundry.mockRejectedValue(Object.assign(new Error("Forbidden"), { status: 403 }));
    const { container } = setup();
    await settle();
    expect(container).toBeEmptyDOMElement();
  });

  it("asks nothing itself when its caller has asked once and passes the answer", async () => {
    setup({ ready: true });
    await settle();
    expect(api.fetchFoundry).not.toHaveBeenCalled();
    expect(sendButton()).toBeInTheDocument();
  });

  it("is absent while the caller's answer is not in, and when it is no", async () => {
    const { container, rerender } = setup({ ready: null });
    await settle();
    expect(container).toBeEmptyDOMElement();
    rerender(<SendToFoundry {...SOURCE} ready={false} />);
    await settle();
    expect(container).toBeEmptyDOMElement();
  });
});

describe("SendToFoundry · sending", () => {
  it("sends the source, shows Sending…, polls every 2 s, and ends at In Foundry", async () => {
    setup({ sourceType: "generation_result", sourceId: "run-1", sourceIndex: 2 });
    await settle();
    await click(sendButton());
    expect(api.pushToFoundry).toHaveBeenCalledWith(CAMPAIGN, {
      source_type: "generation_result",
      source_id: "run-1",
      source_index: 2,
    });
    expect(screen.getByRole("button", { name: "Sending…" })).toHaveAttribute("aria-busy", "true");

    api.fetchPushStatus.mockClear();
    api.fetchPushStatus.mockResolvedValue(standing({ command: command({ status: "sent" }) }));
    await tick(POLL_MS);
    expect(api.fetchPushStatus).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Sending…" })).toBeInTheDocument();

    api.fetchPushStatus.mockResolvedValue(standing({ linked: true, command: command({ status: "done" }) }));
    await tick(POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent("In Foundry");
    expect(screen.queryByRole("button", { name: "Sending…" })).not.toBeInTheDocument();
  });

  it("stops polling once it is done", async () => {
    setup();
    await settle();
    await click(sendButton());
    api.fetchPushStatus.mockClear();
    api.fetchPushStatus.mockResolvedValue(standing({ linked: true, command: command({ status: "done" }) }));
    await tick(POLL_MS);
    expect(api.fetchPushStatus).toHaveBeenCalledTimes(1);
    await tick(POLL_FOR_MS);
    expect(api.fetchPushStatus).toHaveBeenCalledTimes(1);
  });

  it("a journal reads Added to Foundry as a journal, and its update Updated in Foundry", async () => {
    setup();
    await settle();
    await click(sendButton());
    api.fetchPushStatus.mockResolvedValue(
      standing({ linked: true, command: command({ kind: "create_journal", status: "done" }) }),
    );
    await tick(POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent(JOURNAL_DONE);
    expect(JOURNAL_DONE).toBe("Added to Foundry as a journal");
  });

  it("a journal's update reads Updated in Foundry", async () => {
    api.fetchPushStatus.mockResolvedValue(
      standing({ linked: true, command: command({ kind: "update_journal", status: "done" }) }),
    );
    setup();
    await settle();
    expect(screen.getByRole("status")).toHaveTextContent("Updated in Foundry");
  });

  it("an update reads Updated in Foundry, and the button then reads Send again", async () => {
    setup();
    await settle();
    await click(sendButton());
    api.fetchPushStatus.mockResolvedValue(
      standing({ linked: true, command: command({ kind: "update_actor", status: "done" }) }),
    );
    await tick(POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent("Updated in Foundry");
    expect(screen.getByRole("button", { name: "Send again: Aldous Pellow" })).toHaveTextContent(
      "Send again",
    );
  });

  it("goes to waiting when it is still queued after 30 s, and then stops asking", async () => {
    setup();
    await settle();
    await click(sendButton());
    api.fetchPushStatus.mockClear();
    api.fetchPushStatus.mockResolvedValue(standing({ command: command({ status: "queued" }) }));
    await tick(POLL_FOR_MS);
    expect(api.fetchPushStatus).toHaveBeenCalledTimes(POLL_FOR_MS / POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent(SAYS.waiting);
    await tick(POLL_FOR_MS);
    expect(api.fetchPushStatus).toHaveBeenCalledTimes(POLL_FOR_MS / POLL_MS);
  });

  it("goes straight to waiting, without polling, when no GM has the world open", async () => {
    api.pushToFoundry.mockResolvedValue({ command: command(), delivery: "waiting" });
    setup();
    await settle();
    await click(sendButton());
    api.fetchPushStatus.mockClear();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Waiting for Foundry. It goes when a GM opens the world.",
    );
    await tick(POLL_FOR_MS);
    expect(api.fetchPushStatus).not.toHaveBeenCalled();
  });

  it("stops polling when it is left", async () => {
    const { unmount } = setup();
    await settle();
    await click(sendButton());
    unmount();
    api.fetchPushStatus.mockClear();
    await tick(POLL_FOR_MS);
    expect(api.fetchPushStatus).not.toHaveBeenCalled();
  });
});

describe("SendToFoundry · failing", () => {
  it("shows the error Foundry gave, and Try again sends again", async () => {
    setup();
    await settle();
    await click(sendButton());
    api.fetchPushStatus.mockResolvedValue(standing({ command: command({ status: "failed", error: "No such folder." }) }));
    await tick(POLL_MS);
    expect(screen.getByRole("alert")).toHaveTextContent("Foundry couldn’t add it: No such folder.");

    api.pushToFoundry.mockClear();
    await click(screen.getByRole("button", { name: "Try again: Aldous Pellow" }));
    expect(api.pushToFoundry).toHaveBeenCalledTimes(1);
    expect(api.pushToFoundry.mock.calls[0][1]).not.toHaveProperty("force");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the API's detail when the send itself is refused", async () => {
    api.pushToFoundry.mockRejectedValue(
      Object.assign(new Error("Foundry can’t take this as an actor."), { status: 422 }),
    );
    setup();
    await settle();
    await click(sendButton());
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Foundry couldn’t add it: Foundry can’t take this as an actor.",
    );
  });

  it("shows a failure that was there on arrival", async () => {
    api.fetchPushStatus.mockResolvedValue(standing({ command: command({ status: "failed", error: "Boom." }) }));
    setup();
    await settle();
    expect(screen.getByRole("alert")).toHaveTextContent("Foundry couldn’t add it: Boom.");
  });
});

describe("SendToFoundry · already sent", () => {
  it("reads Send again, with no sub-line, for a source that is linked", async () => {
    api.fetchPushStatus.mockResolvedValue(standing({ linked: true }));
    setup();
    await settle();
    expect(sendButton("Send again: Aldous Pellow")).toHaveTextContent("Send again");
    expect(screen.queryByText("To Foundry’s actors")).not.toBeInTheDocument();
  });

  it("picks up a send that is still going when it arrives", async () => {
    api.fetchPushStatus.mockResolvedValue(standing({ command: command({ status: "sent" }) }));
    setup();
    await settle();
    expect(screen.getByRole("button", { name: "Sending…" })).toBeInTheDocument();
    api.fetchPushStatus.mockResolvedValue(standing({ linked: true, command: command({ status: "done" }) }));
    await tick(POLL_MS);
    expect(screen.getByRole("status")).toHaveTextContent("In Foundry");
  });
});

describe("SendToFoundry · unchanged", () => {
  it("says so, offers Send again only, and Send again sends force", async () => {
    api.fetchPushStatus.mockResolvedValue(standing({ linked: true }));
    api.pushToFoundry.mockResolvedValueOnce({ command: null, delivery: "unchanged" });
    setup();
    await settle();
    await click(sendButton("Send again: Aldous Pellow"));
    expect(api.pushToFoundry.mock.calls[0][1]).not.toHaveProperty("force");
    expect(screen.getByRole("status")).toHaveTextContent("Already in Foundry, unchanged.");
    expect(screen.getAllByRole("button")).toHaveLength(1);

    api.pushToFoundry.mockResolvedValueOnce({ command: command(), delivery: "now" });
    await click(sendButton("Send again: Aldous Pellow"));
    expect(api.pushToFoundry.mock.calls[1][1]).toMatchObject({ source_id: "e1", force: true });
    expect(screen.getByRole("button", { name: "Sending…" })).toBeInTheDocument();
  });
});

describe("SendToFoundry · its lines", () => {
  it("shows a warning the API sent, and the rules-library one when it sent no text", async () => {
    api.pushToFoundry.mockResolvedValue({
      command: command(),
      delivery: "now",
      warning: "No attacks went with it.",
    });
    const { unmount } = setup();
    await settle();
    await click(sendButton());
    expect(screen.getByText("No attacks went with it.")).toBeInTheDocument();
    unmount();

    api.pushToFoundry.mockResolvedValue({ command: command(), delivery: "now", warning: true });
    setup();
    await settle();
    await click(sendButton());
    expect(screen.getByText(SAYS.noAttacks)).toBeInTheDocument();
  });

  it("shows no warning when there is none", async () => {
    setup();
    await settle();
    await click(sendButton());
    expect(screen.queryByText(/Sent without/)).not.toBeInTheDocument();
  });

  it("a conjured NPC carries the name-and-notes line once, under the button", async () => {
    setup({ conjured: true });
    await settle();
    expect(screen.getAllByText(SAYS.conjured)).toHaveLength(1);
    await click(sendButton());
    expect(screen.getAllByText(SAYS.conjured)).toHaveLength(1);
  });

  it("another thing is a fresh button, not the last one's state", async () => {
    const { rerender } = setup();
    await settle();
    await click(sendButton());
    expect(screen.getByRole("button", { name: "Sending…" })).toBeInTheDocument();
    rerender(<SendToFoundry {...SOURCE} sourceId="e2" name="Wenna Stroud" />);
    await settle();
    expect(screen.getByRole("button", { name: "Send to Foundry: Wenna Stroud" })).toBeInTheDocument();
  });
});
