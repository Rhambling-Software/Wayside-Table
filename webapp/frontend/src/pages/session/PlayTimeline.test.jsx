/**
 * From Foundry (#1382): hidden with nothing to show, the times, the GM chip,
 * a bookmark, typed chat, the jump, "Show all", and the plurals.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PlayTimeline, { FIRST, clockAt, lineText } from "./PlayTimeline.jsx";
import * as sessionsApi from "../../api/sessions.js";

vi.mock("../../api/sessions.js", () => ({ fetchSessionPlay: vi.fn() }));

const ev = (id, over = {}) => ({
  id,
  kind: "roll",
  at: "2026-11-01T20:00:00Z",
  offset_s: 10,
  actor_name: "Mira",
  user_name: "Sam",
  summary: `Event ${id}`,
  data: {},
  audience: "public",
  ...over,
});

beforeEach(() => vi.clearAllMocks());

it("is nothing when there are no events", async () => {
  sessionsApi.fetchSessionPlay.mockResolvedValue([]);
  const { container } = render(<PlayTimeline sessionId="s1" />);
  await waitFor(() => expect(sessionsApi.fetchSessionPlay).toHaveBeenCalledWith("s1"));
  expect(container).toBeEmptyDOMElement();
});

it("is nothing when the read fails", async () => {
  sessionsApi.fetchSessionPlay.mockRejectedValue(new Error("no"));
  const { container } = render(<PlayTimeline sessionId="s1" />);
  await waitFor(() => expect(sessionsApi.fetchSessionPlay).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

it("formats times as h:mm:ss or m:ss, and none when null", async () => {
  expect(clockAt(3836)).toBe("1:03:56");
  expect(clockAt(59)).toBe("0:59");
  expect(clockAt(603.9)).toBe("10:03");
  expect(clockAt(null)).toBeNull();
  sessionsApi.fetchSessionPlay.mockResolvedValue([
    ev("a", { offset_s: 3836 }),
    ev("b", { offset_s: 75 }),
    ev("c", { offset_s: null }),
  ]);
  render(<PlayTimeline sessionId="s1" onJump={() => {}} />);
  expect(await screen.findByRole("button", { name: "At 1:03:56 in the transcript" })).toHaveTextContent("1:03:56");
  expect(screen.getByRole("button", { name: "At 1:15 in the transcript" })).toBeInTheDocument();
  expect(screen.getAllByRole("button")).toHaveLength(2);
});

it("puts the GMs only chip on GM lines only", async () => {
  sessionsApi.fetchSessionPlay.mockResolvedValue([ev("a"), ev("b", { audience: "gm", summary: "Whisper" })]);
  render(<PlayTimeline sessionId="s1" />);
  await screen.findByText("Whisper");
  expect(screen.getAllByText("GMs only")).toHaveLength(1);
});

it("marks a bookmark, with its label", async () => {
  sessionsApi.fetchSessionPlay.mockResolvedValue([
    ev("a", { kind: "bookmark", summary: "", data: { label: "The door opens" } }),
    ev("b", { kind: "bookmark", summary: "", data: {} }),
  ]);
  render(<PlayTimeline sessionId="s1" />);
  const row = (await screen.findByText("The door opens")).closest("li");
  expect(row).toHaveClass("play__row--bookmark");
  expect(row).toHaveTextContent("Bookmark");
  expect(screen.getAllByText("Bookmark", { selector: ".play__what" }).length).toBeGreaterThan(0);
});

it("shows chat as actor: text when it has no summary", async () => {
  const chat = ev("a", { kind: "chat", summary: "", data: { text: "Behind you!" } });
  expect(lineText(chat)).toBe("Mira: Behind you!");
  expect(lineText({ ...chat, actor_name: null })).toBe("Sam: Behind you!");
  sessionsApi.fetchSessionPlay.mockResolvedValue([chat]);
  render(<PlayTimeline sessionId="s1" />);
  expect(await screen.findByText(/Mira: Behind you!/)).toBeInTheDocument();
});

it("quietens turns", async () => {
  sessionsApi.fetchSessionPlay.mockResolvedValue([ev("a", { kind: "turn", summary: "Mira's turn" })]);
  render(<PlayTimeline sessionId="s1" />);
  expect((await screen.findByText("Mira's turn")).closest("li")).toHaveClass("play__row--quiet");
});

it("asks the transcript for that second, in its own form", async () => {
  const onJump = vi.fn();
  sessionsApi.fetchSessionPlay.mockResolvedValue([ev("a", { offset_s: 3836 })]);
  render(<PlayTimeline sessionId="s1" onJump={onJump} />);
  await userEvent.click(await screen.findByRole("button", { name: /1:03:56/ }));
  expect(onJump).toHaveBeenCalledWith("1:03:56");
});

it("has plain times when the page has no transcript to open", async () => {
  sessionsApi.fetchSessionPlay.mockResolvedValue([ev("a", { offset_s: 75 })]);
  render(<PlayTimeline sessionId="s1" />);
  expect(await screen.findByText("1:15")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

it("collapses past the first twenty, and shows all", async () => {
  const many = Array.from({ length: FIRST + 5 }, (_, i) => ev(`e${i}`));
  sessionsApi.fetchSessionPlay.mockResolvedValue(many);
  render(<PlayTimeline sessionId="s1" />);
  await screen.findByText("Event e0");
  expect(screen.getAllByRole("listitem")).toHaveLength(FIRST);
  await userEvent.click(screen.getByRole("button", { name: "Show all 25" }));
  expect(screen.getAllByRole("listitem")).toHaveLength(FIRST + 5);
  expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
});

it("has no Show all at twenty, and names one event in the singular", async () => {
  sessionsApi.fetchSessionPlay.mockResolvedValue(Array.from({ length: FIRST }, (_, i) => ev(`e${i}`)));
  const { unmount } = render(<PlayTimeline sessionId="s1" />);
  await screen.findByText("Event e0");
  expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  expect(screen.getByRole("list", { name: "20 events from Foundry" })).toBeInTheDocument();
  unmount();
  sessionsApi.fetchSessionPlay.mockResolvedValue([ev("only")]);
  render(<PlayTimeline sessionId="s1" />);
  expect(await screen.findByRole("list", { name: "1 event from Foundry" })).toBeInTheDocument();
});
