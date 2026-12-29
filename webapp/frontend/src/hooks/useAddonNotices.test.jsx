/** What an add-on says on the app's pages (#1145). */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { clearApiCache } from "../api/client.js";
import AddonNotices from "../components/AddonNotices.jsx";
import { AddonNoticesContext, useAddonNotices } from "./useAddonNotices.js";

const LAST_WEEK = {
  kind: "warn",
  title: "Something ends soon",
  text: "On Thursday.",
  action: { label: "See options", href: "/addon/plan" },
  blocks: false,
};
const answers = {};
const asked = [];
beforeEach(() => {
  asked.length = 0;
  clearApiCache();
  vi.stubGlobal("fetch", async (url) => {
    asked.push(url);
    const said = answers[url];
    return new Response(JSON.stringify(said ?? { detail: "no" }), { status: said ? 200 : 503 });
  });
});
afterEach(() => vi.unstubAllGlobals());

function Page({ place }) {
  return <AddonNotices notices={useAddonNotices(place)} />;
}
const page = (place, speaks = true) => (
  <MemoryRouter>
    <AddonNoticesContext value={speaks}>
      <Page place={place} />
    </AddonNoticesContext>
  </MemoryRouter>
);

it("shows them, with a link to where something can be done", async () => {
  answers["/api/addon/notices/home"] = [LAST_WEEK, { kind: "hint", title: "A quiet line." }];
  render(page("home"));
  expect(await screen.findByText("Something ends soon")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "See options" })).toHaveAttribute("href", "/addon/plan");
  expect(screen.getByText("A quiet line.")).toHaveClass("form__hint");
});

it("never links off this server", async () => {
  answers["/api/addon/notices/home"] = [
    { ...LAST_WEEK, action: { label: "Go", href: "//evil.example" } },
  ];
  render(page("home"));
  await screen.findByText("Something ends soon");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("asks nothing on a server without an add-on, or before there is a place", () => {
  render(page("home", false));
  render(page(null));
  expect(asked).toEqual([]);
});

it("drops one campaign's as soon as another is open, and shows none when it can't ask", async () => {
  answers["/api/addon/notices/campaign/1"] = [LAST_WEEK];
  const { rerender, container } = render(page("campaign/1"));
  await screen.findByText("Something ends soon");
  rerender(page("campaign/2"));
  expect(container).toBeEmptyDOMElement();
  await waitFor(() => expect(asked).toHaveLength(2));
  expect(container).toBeEmptyDOMElement();
});
