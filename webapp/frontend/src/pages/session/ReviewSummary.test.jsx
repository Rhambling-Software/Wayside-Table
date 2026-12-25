/** Saving the summary while the page goes on reading the session (#1732). */

import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import ReviewSummary from "./ReviewSummary.jsx";
import * as api from "../../api/sessions.js";

vi.mock("../../api/sessions.js", () => ({
  updateSession: vi.fn(),
  putBackSummaryVersion: vi.fn(),
  fetchSummaryVersions: vi.fn(),
}));

const SESSION = {
  id: "s-13",
  summary: "Old text.",
  updated_at: "v1",
  summary_links: [],
  content_approved_at: null,
};

function Harness({ session }) {
  const [draft, setDraft] = useState(null);
  return (
    <MemoryRouter>
      <ReviewSummary
        session={session}
        me="u-dana"
        draft={draft}
        setDraft={setDraft}
        approve={{ place: "recording" }}
        rewrite={{ state: null }}
        versions={{ value: [], load: () => {} }}
        onChanged={() => {}}
        onPutBack={() => {}}
        onWithdraw={() => {}}
      />
    </MemoryRouter>
  );
}

it.each([
  ["the version the edit began on, when another GM has rewritten the summary", "Theirs.", "v1"],
  ["the newest version, when only something else changed", "Old text.", "v2"],
])("saves with %s", async (_what, summary, token) => {
  api.updateSession.mockReset().mockResolvedValue({});
  const { rerender } = render(<Harness session={SESSION} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit it yourself" }));
  await userEvent.type(screen.getByLabelText("The summary"), " Mine.");
  rerender(<Harness session={{ ...SESSION, summary, updated_at: "v2" }} />);
  await userEvent.click(screen.getByRole("button", { name: "Save the summary" }));
  await waitFor(() => expect(api.updateSession).toHaveBeenCalled());
  expect(api.updateSession.mock.calls[0][1]).toEqual({
    summary: "Old text. Mine.",
    expected_updated_at: token,
  });
});

it("takes the keyboard into the editor and back out of it (#1735)", async () => {
  render(<Harness session={SESSION} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit it yourself" }));
  await waitFor(() => expect(screen.getByLabelText("The summary")).toHaveFocus());
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Edit it yourself" })).toHaveFocus());
});
