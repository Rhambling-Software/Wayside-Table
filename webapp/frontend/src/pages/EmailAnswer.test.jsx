/**
 * `/email/answer?t=&a=` (D155). Signed out, token-driven, the same as
 * EmailStop's test.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import EmailAnswer from "./EmailAnswer.jsx";
import * as emailApi from "../api/email.js";

vi.mock("../api/email.js", () => ({
  describeAnswer: vi.fn(),
  answerEmail: vi.fn(),
}));

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

function renderAt(url) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <EmailAnswer />
    </MemoryRouter>,
  );
}

const lookup = (overrides = {}) => ({
  session_id: "abc-123",
  session_number: 14,
  title: "The Amberwake Council",
  campaign_name: "The Amberwake Accord",
  when: "Mon 22 Sep, 8:00 PM Central",
  current_answer: null,
  state: "open",
  cancelled_by: null,
  cancel_reason: null,
  ...overrides,
});

beforeEach(() => {
  meta.fetchMeta.mockResolvedValue({ version: "4.5.0" });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("EmailAnswer", () => {
  it("says a bad or expired link has run out", async () => {
    emailApi.describeAnswer.mockRejectedValue(Object.assign(new Error("gone"), { status: 404 }));
    renderAt("/email/answer?t=bad");

    expect(await screen.findByText("This link has run out")).toBeInTheDocument();
    expect(screen.getByText("Answer in Quest Board instead.")).toBeInTheDocument();
  });

  it("never calls a good link run out because the server did not answer (#1733)", async () => {
    emailApi.describeAnswer.mockRejectedValueOnce(new Error("network down")).mockResolvedValue(lookup());
    renderAt("/email/answer?t=good");
    expect(await screen.findByText("Quest Board couldn’t load this page.")).toBeInTheDocument();
    expect(screen.queryByText("This link has run out")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Are you in for Session 14?" })).toBeInTheDocument();
  });

  it("opens with the email's own answer chosen, and records it on Confirm", async () => {
    emailApi.describeAnswer.mockResolvedValue(lookup());
    emailApi.answerEmail.mockResolvedValue({ session_number: 14, rsvp: "yes" });
    const user = userEvent.setup();
    renderAt("/email/answer?t=good&a=yes");

    await screen.findByRole("heading", { name: "Are you in for Session 14?" });
    expect(screen.getByRole("radio", { name: "I’m in" })).toHaveAttribute("aria-checked", "true");

    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(emailApi.answerEmail).toHaveBeenCalledWith("good", "yes");
    expect(await screen.findByText("You're in for Session 14")).toBeInTheDocument();
  });

  it("shows a prior answer, and lets it be changed", async () => {
    emailApi.describeAnswer.mockResolvedValue(lookup({ current_answer: "maybe" }));
    renderAt("/email/answer?t=good");

    const said = await screen.findByText(/You said/);
    expect(said).toHaveTextContent("You said Maybe before.");
    // Confirm is disabled until the pick actually changes from the current answer.
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
  });

  it("labels the page with the session and its campaign, and links nowhere until answered", async () => {
    emailApi.describeAnswer.mockResolvedValue(lookup());
    renderAt("/email/answer?t=good&a=yes");

    await screen.findByRole("heading", { name: "Are you in for Session 14?" });
    expect(screen.getByText("Session 14 · The Amberwake Accord")).toBeInTheDocument();
    expect(within(screen.getByRole("main")).queryByRole("link")).toBeNull();
  });

  it("links to the session beside the disabled Confirm once answered", async () => {
    emailApi.describeAnswer.mockResolvedValue(lookup());
    emailApi.answerEmail.mockResolvedValue({ session_number: 14, rsvp: "yes" });
    const user = userEvent.setup();
    renderAt("/email/answer?t=good&a=yes");

    await user.click(await screen.findByRole("button", { name: "Confirm" }));
    const link = await screen.findByRole("link", { name: "Open Session 14 in Quest Board" });
    expect(link).toHaveAttribute("href", "/sessions/abc-123");
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
  });

  it("says a started session has started, and opens it", async () => {
    emailApi.describeAnswer.mockResolvedValue(lookup({ state: "started" }));
    renderAt("/email/answer?t=good&a=yes");

    expect(await screen.findByRole("heading", { name: "Session 14 has started" })).toBeInTheDocument();
    expect(screen.getByText("Session 14 · The Amberwake Accord")).toBeInTheDocument();
    expect(
      screen.getByText("The session has begun, and this link has expired."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Session 14" })).toHaveAttribute(
      "href",
      "/sessions/abc-123",
    );
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
  });

  it("says who cancelled a session, and why", async () => {
    emailApi.describeAnswer.mockResolvedValue(
      lookup({
        state: "cancelled",
        cancelled_by: "Dana",
        cancel_reason: "Half of us are ill. Next week instead.",
      }),
    );
    renderAt("/email/answer?t=good");

    expect(await screen.findByRole("heading", { name: "Session 14 was cancelled" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Dana cancelled it: “Half of us are ill. Next week instead.” There’s nothing to answer.",
      ),
    ).toBeInTheDocument();
    expect(within(screen.getByRole("main")).queryByRole("link")).toBeNull();
  });

  it("closes a reason given without a full stop, so the next sentence doesn't run on", async () => {
    emailApi.describeAnswer.mockResolvedValue(
      lookup({ state: "cancelled", cancelled_by: "Dana", cancel_reason: "The GM has the flu " }),
    );
    renderAt("/email/answer?t=good");

    expect(
      await screen.findByText("Dana cancelled it: “The GM has the flu.” There’s nothing to answer."),
    ).toBeInTheDocument();
  });

  it("copes with a cancellation that gave no reason, or no name", async () => {
    emailApi.describeAnswer.mockResolvedValue(
      lookup({ state: "cancelled", cancelled_by: "Dana" }),
    );
    const first = renderAt("/email/answer?t=good");
    expect(
      await screen.findByText("Dana cancelled it. There’s nothing to answer."),
    ).toBeInTheDocument();
    first.unmount();

    emailApi.describeAnswer.mockResolvedValue(lookup({ state: "cancelled" }));
    renderAt("/email/answer?t=good");
    expect(await screen.findByText("It was cancelled. There’s nothing to answer.")).toBeInTheDocument();
  });

  it("reloads into the started state when Confirm meets a 409", async () => {
    emailApi.describeAnswer
      .mockResolvedValueOnce(lookup())
      .mockResolvedValueOnce(lookup({ state: "started" }));
    emailApi.answerEmail.mockRejectedValue(
      Object.assign(new Error("Session 14 has started"), { status: 409 }),
    );
    const user = userEvent.setup();
    renderAt("/email/answer?t=good&a=yes");

    await user.click(await screen.findByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("heading", { name: "Session 14 has started" })).toBeInTheDocument();
    expect(emailApi.describeAnswer).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/didn.t go through/)).toBeNull();
  });
});
