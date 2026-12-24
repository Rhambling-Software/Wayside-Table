/** What a deleted page leaves in its place: the banner with the way back. */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { DeletedBanner } from "./ArticleMore.jsx";

const banner = (
  <MemoryRouter>
    <input aria-label="Elsewhere" />
    <DeletedBanner campaignId="c1" entry={{ id: "e1", title: "The old mill" }} onUndo={() => {}} />
  </MemoryRouter>
);
const frames = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(ok))));

it("puts the keyboard on Undo, since the menu that was open has gone (#1723)", async () => {
  render(banner);
  await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus());
});

it("leaves someone who is already somewhere else where they are", async () => {
  render(banner);
  screen.getByRole("textbox", { name: "Elsewhere" }).focus();
  await frames();
  expect(screen.getByRole("textbox", { name: "Elsewhere" })).toHaveFocus();
});
