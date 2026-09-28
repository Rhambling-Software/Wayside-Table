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
  session_number: 14,
  title: "The Amberwake Council",
  when: "Mon 22 Sep, 8:00 PM Central",
  current_answer: null,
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
    emailApi.describeAnswer.mockRejectedValue(new Error("gone"));
    renderAt("/email/answer?t=bad");

    expect(await screen.findByText("This link has run out")).toBeInTheDocument();
    expect(screen.getByText("Answer in Quest Board instead.")).toBeInTheDocument();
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

  it("does not link anywhere the API gives no id for (departure: no session_id)", async () => {
    emailApi.describeAnswer.mockResolvedValue(lookup());
    renderAt("/email/answer?t=good&a=yes");

    await screen.findByRole("heading", { name: "Are you in for Session 14?" });
    expect(within(screen.getByRole("main")).queryByRole("link")).toBeNull();
  });
});
