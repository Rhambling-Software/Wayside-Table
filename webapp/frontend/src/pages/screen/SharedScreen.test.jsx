import { act, render, screen } from "@testing-library/react";
import SharedScreen, { ANSWER_WITHIN_MS, TOKEN_KEY, PAIRED_POLL_MS, UNPAIRED_POLL_MS } from "./SharedScreen.jsx";
import * as api from "../../api/screens.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/screens.js", () => ({ createScreen: vi.fn(), fetchScreenMe: vi.fn() }));

const MADE = { screen_id: "sc-1", token: "tok-1", code: "K7Q4MX", code_expires_at: "2026-12-22T21:10:00Z" };
const PAIRED = { paired: true, campaign_name: "Hollow & Ash", session_title: "Session 14", showing: null };
const UNPAIRED = { paired: false, code: "K7Q4MX", code_expires_at: "2026-12-22T21:10:00Z" };
const SHOWING = { id: "r-1", kind: "handout", title: "Surveyor’s Warrant", player_text: "Signed and sealed.", revealed_at: "x" };

const flush = () => act(async () => {});
const advance = (ms) => act(async () => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  localStorage.clear();
});
afterEach(() => vi.useRealTimers());

describe("the shared screen", () => {
  it("makes a screen, keeps its token and shows the code", async () => {
    api.createScreen.mockResolvedValue(MADE);
    render(<SharedScreen />);
    await flush();
    expect(localStorage.getItem(TOKEN_KEY)).toBe("tok-1");
    expect(screen.getByText("K7Q-4MX")).toBeInTheDocument();
    expect(screen.getByText("Type this on your device to show things here")).toBeInTheDocument();
    expect(screen.getByText("Table mode → Show on a screen")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Pairing code K 7 Q 4 M X/ })).toBeInTheDocument();
  });

  it("polls with its token every 5 seconds before it is paired, then every 3", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe.mockResolvedValueOnce(UNPAIRED).mockResolvedValue(PAIRED);
    render(<SharedScreen />);
    await flush();
    expect(api.fetchScreenMe).toHaveBeenCalledWith("tok-1", expect.any(AbortSignal));
    expect(api.createScreen).not.toHaveBeenCalled();
    await advance(UNPAIRED_POLL_MS);
    expect(api.fetchScreenMe).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Nothing shown yet.")).toBeInTheDocument();
    await advance(PAIRED_POLL_MS);
    expect(api.fetchScreenMe).toHaveBeenCalledTimes(3);
  });

  it("gives up on an answer that never comes, and asks again (#1733)", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe
      .mockImplementationOnce(
        (_token, signal) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(new Error("aborted")))),
      )
      .mockResolvedValue(PAIRED);
    render(<SharedScreen />);
    await advance(ANSWER_WITHIN_MS + UNPAIRED_POLL_MS);
    expect(api.fetchScreenMe).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Nothing shown yet.")).toBeInTheDocument();
  });

  it("starts again with a new screen on a 401", async () => {
    localStorage.setItem(TOKEN_KEY, "old");
    api.fetchScreenMe.mockRejectedValue(new ApiError("Unknown screen", 401));
    api.createScreen.mockResolvedValue(MADE);
    render(<SharedScreen />);
    await flush();
    expect(api.createScreen).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem(TOKEN_KEY)).toBe("tok-1");
    expect(screen.getByText("K7Q-4MX")).toBeInTheDocument();
  });

  it("shows the session small, then what was shown", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe.mockResolvedValue({ ...PAIRED, showing: SHOWING });
    render(<SharedScreen />);
    await flush();
    expect(screen.getByText("Hollow & Ash · Session 14")).toBeInTheDocument();
    expect(screen.getByText("Handout")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Surveyor’s Warrant" })).toBeInTheDocument();
    expect(screen.getByText("Signed and sealed.")).toBeInTheDocument();
  });

  it("keeps the last thing and says so after 30 seconds without an answer", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe.mockResolvedValueOnce({ ...PAIRED, showing: SHOWING });
    api.fetchScreenMe.mockRejectedValue(new Error("network"));
    render(<SharedScreen />);
    await flush();
    await advance(PAIRED_POLL_MS * 5);
    expect(screen.queryByText(/Lost contact/)).not.toBeInTheDocument();
    await advance(PAIRED_POLL_MS * 7);
    expect(screen.getByRole("status")).toHaveTextContent("Lost contact with Wayside Table. Still showing the last thing.");
    expect(screen.getByRole("heading", { name: "Surveyor’s Warrant" })).toBeInTheDocument();
  });
});

describe("a handout too long for the screen", () => {
  it("is made smaller until it fits, since nothing can be scrolled", async () => {
    // jsdom has no layout: the content is "taller" than the screen until the
    // fit is small enough.
    const tall = vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function () {
      const fit = Number(this.style?.getPropertyValue("--fit") || 1);
      return fit > 0.6 ? 2000 : 500;
    });
    const room = vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(1000);
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe.mockResolvedValue({ ...PAIRED, showing: { ...SHOWING, player_text: "A long letter. ".repeat(40) } });
    const { container } = render(<SharedScreen />);
    await flush();
    const fit = Number(container.querySelector(".ss__inner").style.getPropertyValue("--fit"));
    expect(fit).toBeLessThanOrEqual(0.6);
    expect(fit).toBeGreaterThan(0.35);
    tall.mockRestore();
    room.mockRestore();
  });
});

describe("turns and lines on the screen (#1553, #1555)", () => {
  const TURNS = { round: 3, current: "Ossian Vale", next: ["Wren Halloway", "Bastian Crowe"] };
  const LINES = { lines: ["Harm to children"], veils: ["Torture", "Romance between characters"] };
  const show = async (me) => {
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe.mockResolvedValue({ ...PAIRED, ...me });
    const view = render(<SharedScreen />);
    await flush();
    return view;
  };

  it("shows the turns face when nothing is shown", async () => {
    const { container } = await show({ turns: TURNS });
    expect(screen.getByText("Round 3")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ossian Vale’s turn" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Then" }).textContent).toBe("Wren HallowayBastian Crowe");
    expect(container.querySelector(".ss__strip")).toBeNull();
    expect(screen.queryByText("Nothing shown yet.")).not.toBeInTheDocument();
  });

  it("puts a one-line strip under a reveal, and keeps the reveal", async () => {
    const { container } = await show({ turns: TURNS, showing: SHOWING });
    expect(screen.getByRole("heading", { name: "Surveyor’s Warrant" })).toBeInTheDocument();
    expect(container.querySelector(".ss__strip")).toHaveTextContent("Round 3 · Ossian Vale’s turn · Next: Wren Halloway");
  });

  it("a fight with nobody else in it has no 'then' list", async () => {
    await show({ turns: { round: 1, current: "Odile Marsh", next: [] } });
    expect(screen.queryByRole("list", { name: "Then" })).not.toBeInTheDocument();
  });

  it("lines and veils take the whole screen, over a reveal and turns", async () => {
    const { container } = await show({ lines: LINES, turns: TURNS, showing: SHOWING });
    expect(screen.getByRole("heading", { name: "This table’s lines and veils" })).toBeInTheDocument();
    expect(screen.getByText("Lines")).toBeInTheDocument();
    expect(screen.getByText("Veils")).toBeInTheDocument();
    expect(screen.getByText("Harm to children")).toBeInTheDocument();
    expect(screen.getByText("Romance between characters")).toBeInTheDocument();
    expect(screen.queryByText("Surveyor’s Warrant")).not.toBeInTheDocument();
    expect(container.querySelector(".ss__strip")).toBeNull();
    expect(screen.queryByText(/Ossian Vale/)).not.toBeInTheDocument();
  });

  it("a break takes the place of everything that was up (#1555)", async () => {
    const { container } = await show({ paused: true, lines: LINES, turns: TURNS, showing: SHOWING });
    expect(screen.getByRole("heading", { name: "Paused for a break" })).toBeInTheDocument();
    expect(screen.getByText("The GM starts the game again when everyone is back.")).toBeInTheDocument();
    expect(screen.queryByText("Surveyor’s Warrant")).not.toBeInTheDocument();
    expect(screen.queryByText("Harm to children")).not.toBeInTheDocument();
    expect(container.querySelector(".ss__strip")).toBeNull();
  });

  it("says None under an empty column", async () => {
    await show({ lines: { lines: [], veils: ["Torture"] } });
    expect(screen.getByText("None.")).toBeInTheDocument();
  });

  it("keeps room for the lost-contact bar under the strip", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-1");
    api.fetchScreenMe.mockResolvedValueOnce({ ...PAIRED, turns: TURNS, showing: SHOWING });
    api.fetchScreenMe.mockRejectedValue(new Error("network"));
    const { container } = render(<SharedScreen />);
    await flush();
    await advance(PAIRED_POLL_MS * 12);
    expect(screen.getByRole("status")).toHaveTextContent("Lost contact");
    expect(container.querySelector(".ss__strip")).not.toBeNull();
    expect(container.querySelector(".ss__inner--strip.ss__inner--lost")).not.toBeNull();
  });
});
