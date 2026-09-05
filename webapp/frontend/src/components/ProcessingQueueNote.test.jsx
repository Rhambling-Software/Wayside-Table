import { render, screen } from "@testing-library/react";
import ProcessingQueueNote, { describeWait } from "./ProcessingQueueNote.jsx";

describe("ProcessingQueueNote", () => {
  it("renders nothing when nothing is queued", () => {
    // The overwhelmingly common case: a session processes with a free slot and
    // the page must look exactly as it did before #356.
    const { container } = render(<ProcessingQueueNote wait={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("names how many sessions are ahead and roughly how long", () => {
    render(
      <ProcessingQueueNote
        wait={{ kind: "asr", position: 4, estimated_seconds: 1200, since: "2026-09-04T20:00:00Z" }}
      />
    );
    const note = screen.getByTestId("processing-queue-note");
    expect(note).toHaveTextContent("Queued behind 3 other sessions for transcription");
    expect(note).toHaveTextContent("about 20 minutes");
    // The whole point is stopping a GM from hitting Retry on a healthy queue.
    expect(note).toHaveTextContent("no need to retry");
  });

  it("says it is waiting, not queued, when it is first in line", () => {
    render(<ProcessingQueueNote wait={{ kind: "llm", position: 1, estimated_seconds: 90 }} />);
    const note = screen.getByTestId("processing-queue-note");
    expect(note).toHaveTextContent("Waiting for a free slot for the AI");
    expect(note).not.toHaveTextContent("Queued behind");
  });

  it("does not claim 'about 0 minutes' for a sub-minute estimate", () => {
    expect(describeWait({ kind: "asr", position: 1, estimated_seconds: 20 })).toContain(
      "about a minute"
    );
    // No estimate at all is left unqualified rather than rendered as zero.
    expect(describeWait({ kind: "asr", position: 1, estimated_seconds: 0 })).not.toContain(
      "about"
    );
  });

  it("singularises one session ahead", () => {
    expect(describeWait({ kind: "asr", position: 2, estimated_seconds: 600 })).toContain(
      "Queued behind 1 other session for"
    );
  });
});
