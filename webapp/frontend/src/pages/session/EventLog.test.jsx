/**
 * Everything that happened (#568, #730), on its own: the fold's count, the
 * filters, "… and N more", the GM's struck row. The page-level tests read it
 * in place (`ReadView.test.jsx`).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import EventLog, { FIRST } from "./EventLog.jsx";
import * as sessionsApi from "../../api/sessions.js";
import { EVENTS, GM_EVENTS, playedSession } from "./testData.js";

vi.mock("../../api/sessions.js", () => ({ fetchSessionEventLog: vi.fn() }));

const open = async () => {
  const summary = await screen.findByText("Everything that happened");
  await userEvent.click(summary);
  return summary.closest("details");
};

beforeEach(() => {
  vi.clearAllMocks();
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: "r", created_at: null, events: EVENTS });
});

it("is folded, and says how many moments it holds", async () => {
  render(<EventLog session={playedSession()} />);
  const log = (await screen.findByText("Everything that happened")).closest("details");
  expect(log).not.toHaveAttribute("open");
  expect(log).toHaveTextContent("12 moments, in order, as the recording heard them");
});

it("shows the first ten and says how many more there are", async () => {
  render(<EventLog session={playedSession()} />);
  const log = await open();
  expect(within(log).getAllByRole("listitem")).toHaveLength(FIRST + 1);
  expect(within(log).getByText(/… and 2 more/)).toBeInTheDocument();
});

it("filters one kind at a time, and back to all", async () => {
  render(<EventLog session={playedSession()} />);
  const log = await open();
  const filters = within(log).getByRole("group", { name: "Show" });
  await userEvent.click(within(filters).getByRole("button", { name: "Decisions" }));
  expect(within(log).getAllByRole("listitem")).toHaveLength(2);
  await userEvent.click(within(filters).getByRole("button", { name: "All" }));
  expect(within(log).getAllByRole("listitem")).toHaveLength(FIRST + 1);
});

it("marks the GM's struck moment and does not count it", async () => {
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: "r", created_at: null, events: GM_EVENTS });
  render(<EventLog session={playedSession({ my_role: "gm" })} />);
  const log = await open();
  expect(log).toHaveTextContent("11 moments");
  await userEvent.click(within(log).getByRole("button", { name: "Show them" }));
  expect(within(log).getByText("struck by a GM · only GMs see it")).toBeInTheDocument();
});

it("says so when the list couldn’t load, and tries again (#1820)", async () => {
  sessionsApi.fetchSessionEventLog.mockRejectedValueOnce(new Error("down"));
  render(<EventLog session={playedSession()} />);
  expect(await screen.findByText(/couldn’t load the list of what happened/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Everything that happened")).toBeInTheDocument();
});

it("draws nothing for a session with no events", async () => {
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: null, created_at: null, events: [] });
  const { container } = render(<EventLog session={playedSession()} />);
  await waitFor(() => expect(sessionsApi.fetchSessionEventLog).toHaveBeenCalled());
  await waitFor(() => expect(container).toBeEmptyDOMElement());
});
