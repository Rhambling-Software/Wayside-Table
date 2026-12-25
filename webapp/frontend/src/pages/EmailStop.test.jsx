/**
 * `/email/stop?t=` (D154). Signed out, so no `useAuth` mock is needed — the
 * page never asks who is signed in — and every call goes through
 * `api/email.js` rather than the shared session.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import EmailStop from "./EmailStop.jsx";
import * as emailApi from "../api/email.js";

vi.mock("../api/email.js", () => ({
  describeStop: vi.fn(),
  stopEmail: vi.fn(),
  undoStopEmail: vi.fn(),
}));

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

function renderAt(url) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <EmailStop />
    </MemoryRouter>,
  );
}

const refused = (message, status) => Object.assign(new Error(message), { status });

beforeEach(() => {
  meta.fetchMeta.mockResolvedValue({ version: "4.5.0" });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("EmailStop", () => {
  it("says what a bad or expired token means, and nothing more", async () => {
    emailApi.describeStop.mockRejectedValue(refused("gone", 404));
    renderAt("/email/stop?t=bad");

    expect(await screen.findByText("This link has run out")).toBeInTheDocument();
    expect(
      screen.getByText("Change what you get in Wayside Table → Notifications."),
    ).toBeInTheDocument();
    expect(emailApi.stopEmail).not.toHaveBeenCalled();
  });

  // #1680: every failure used to read as a link that had run out.
  it.each([
    ["the server failed", refused("Internal Server Error", 500)],
    ["there were too many tries", refused("Too many requests", 429)],
    ["nothing answered", new TypeError("Failed to fetch")],
  ])("says it couldn’t look the link up when %s, and tries again", async (_, err) => {
    emailApi.describeStop.mockRejectedValueOnce(err);
    emailApi.describeStop.mockResolvedValue({ what: "session recap emails" });
    const user = userEvent.setup();
    renderAt("/email/stop?t=good");

    expect(await screen.findByText("Wayside Table couldn’t look up this link")).toBeInTheDocument();
    expect(screen.queryByText("This link has run out")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Stop these emails" })).toBeInTheDocument();
  });

  it("names only the kind the token carries, and stops it on a click", async () => {
    emailApi.describeStop.mockResolvedValue({ what: "session times, votes, reminders and changes" });
    emailApi.stopEmail.mockResolvedValue({ what: "session times, votes, reminders and changes" });
    const user = userEvent.setup();
    renderAt("/email/stop?t=good");

    await screen.findByText(/Stop emails about session times/);
    // Never anybody's address, and never any other kind (D154).
    expect(screen.queryByText(/@/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "Stop these emails" }));
    expect(emailApi.stopEmail).toHaveBeenCalledWith("good");
    expect(await screen.findByText("Stopped")).toBeInTheDocument();
    // The pressed button is gone, so the one on the answer has the focus (#1686).
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus());
  });

  it("puts it back on Undo", async () => {
    emailApi.describeStop.mockResolvedValue({ what: "session recap emails" });
    emailApi.stopEmail.mockResolvedValue({ what: "session recap emails" });
    emailApi.undoStopEmail.mockResolvedValue({ what: "session recap emails" });
    const user = userEvent.setup();
    renderAt("/email/stop?t=good");

    await user.click(await screen.findByRole("button", { name: "Stop these emails" }));
    await user.click(await screen.findByRole("button", { name: "Undo" }));

    expect(emailApi.undoStopEmail).toHaveBeenCalledWith("good");
    expect(await screen.findByText("Back on")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Stop them" })).toHaveFocus());
  });

  it("never acts from the GET alone", async () => {
    emailApi.describeStop.mockResolvedValue({ what: "session times, votes, reminders and changes" });
    renderAt("/email/stop?t=good");

    await waitFor(() => expect(emailApi.describeStop).toHaveBeenCalled());
    expect(emailApi.stopEmail).not.toHaveBeenCalled();
  });
});
