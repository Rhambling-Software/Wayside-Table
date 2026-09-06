import { render, screen, within } from "@testing-library/react";
import PostSessionChecklist, { checklistRows } from "./PostSessionChecklist.jsx";

function buildSession(overrides = {}) {
  return {
    id: "session-1",
    audio_processing_status: null,
    audio_processing_error: null,
    lore_generation_status: null,
    lore_generation_error: null,
    post_session_tasks: null,
    ...overrides,
  };
}

/** The pill for a named row, so assertions don't depend on document order. */
function pillFor(name) {
  const row = screen.getByText(name).closest("li");
  return within(row).getAllByText(/./).map((el) => el.textContent);
}

describe("PostSessionChecklist", () => {
  it("renders nothing when no task has ever been recorded", () => {
    const { container } = render(<PostSessionChecklist session={buildSession()} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("lists all six tasks once anything has been recorded", () => {
    render(
      <PostSessionChecklist
        session={buildSession({ audio_processing_status: "ready" })}
      />,
    );

    expect(screen.getByRole("heading", { name: "Post-session processing" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(6);
    for (const name of [
      "Transcript & summary",
      "Suggested wiki updates",
      "Campaign storyline",
      "Journal entry",
      "Next-session titles",
      "Recap email",
    ]) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
  });

  it("tells a failure apart from a task that has not run", () => {
    render(
      <PostSessionChecklist
        session={buildSession({
          post_session_tasks: {
            campaign_storyline: { status: "failed", error: "RuntimeError: boom", at: "2026-09-01T00:00:00Z" },
          },
        })}
        isGm
      />,
    );

    expect(pillFor("Campaign storyline")).toContain("Failed");
    // Everything else was never recorded, and must not read as broken.
    expect(pillFor("Journal entry")).toContain("No record");
    expect(pillFor("Recap email")).toContain("No record");
  });

  it("tells a deliberate skip apart from a failure", () => {
    render(
      <PostSessionChecklist
        session={buildSession({
          post_session_tasks: {
            journal_entry: {
              status: "skipped",
              error: "Journal entries are turned off for this campaign.",
              at: "2026-09-01T00:00:00Z",
            },
          },
        })}
        isGm
      />,
    );

    expect(pillFor("Journal entry")).toContain("Skipped");
    expect(
      screen.getByText("Journal entries are turned off for this campaign."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Failed")).not.toBeInTheDocument();
  });

  it.each([
    ["queued", "Queued"],
    ["running", "Running…"],
    ["failed", "Failed"],
    ["succeeded", "Sent"],
  ])("says the recap email is %s", (status, label) => {
    render(
      <PostSessionChecklist
        session={buildSession({
          post_session_tasks: { recap_email: { status, error: null, at: "2026-09-01T00:00:00Z" } },
        })}
      />,
    );

    expect(pillFor("Recap email")).toContain(label);
  });

  it("carries the two self-reporting statuses through from their own columns", () => {
    render(
      <PostSessionChecklist
        session={buildSession({
          audio_processing_status: "failed",
          audio_processing_error: "Whisper timed out",
          lore_generation_status: "matching",
        })}
        isGm
      />,
    );

    expect(pillFor("Transcript & summary")).toContain("Failed");
    expect(screen.getByText("Whisper timed out")).toBeInTheDocument();
    expect(pillFor("Suggested wiki updates")).toContain("Running…");
  });

  it("keeps failure reasons away from players", () => {
    render(
      <PostSessionChecklist
        session={buildSession({
          post_session_tasks: {
            recap_email: { status: "failed", error: "SMTPAuthenticationError: 535", at: "2026-09-01T00:00:00Z" },
          },
        })}
        isGm={false}
      />,
    );

    // The state is everyone's business; the mail server's complaint is not.
    expect(pillFor("Recap email")).toContain("Failed");
    expect(screen.queryByText("SMTPAuthenticationError: 535")).not.toBeInTheDocument();
  });

  it("treats an unrecognised status as no record rather than rendering it raw", () => {
    const rows = checklistRows(
      buildSession({
        post_session_tasks: { journal_entry: { status: "confused", error: null, at: null } },
      }),
    );

    expect(rows.find((r) => r.key === "journal_entry").state).toBe("none");
  });
});
