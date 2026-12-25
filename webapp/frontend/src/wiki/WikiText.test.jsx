import { useRef } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { OnThisPage } from "../ui/OnThisPage/index.jsx";
import { WikiText } from "./WikiText.jsx";

const resolveLink = (title) =>
  title === "Salt Road" ? { kind: "page", href: "/wiki/salt-road" } : { kind: "wanted", title };

function Where() {
  const { pathname, hash } = useLocation();
  return <p data-testid="where">{pathname + hash}</p>;
}

function Page({ text }) {
  const body = useRef(null);
  return (
    <>
      <OnThisPage of={body} />
      <main ref={body}>
        <WikiText text={text} resolveLink={resolveLink} idPrefix="a1-" />
      </main>
    </>
  );
}

describe("WikiText headings (#1721)", () => {
  it("reads a heading's links and emphasis as it does a paragraph's", () => {
    render(<WikiText text="## The [[Salt Road]] at *dusk*" resolveLink={resolveLink} idPrefix="a1-" />);
    const heading = screen.getByRole("heading", { name: "The Salt Road at dusk" });
    expect(within(heading).getByRole("link", { name: "Salt Road" })).toHaveAttribute("href", "/wiki/salt-road");
    expect(heading).toHaveAttribute("id", "a1-the-salt-road-at-dusk");
  });

  it("lists it beside the page by its words alone, and finds it by them", () => {
    render(<Page text={"# Lead\n\n# To [[Old Mill|the mill]][^1]\n\n[^1]: By the river."} />);
    // Neither the "new" of a page not written yet nor the footnote's number.
    const entry = screen.getByRole("link", { name: "To the mill" });
    expect(entry).toHaveAttribute("href", "#a1-to-the-mill");
  });
});

describe("WikiText links (#1725)", () => {
  it("opens a page inside the app, at the section the link names", async () => {
    render(
      <MemoryRouter initialEntries={["/here"]}>
        <WikiText text="See [[Salt Road#The Long Night]]." resolveLink={resolveLink} />
        <Where />
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: /Salt Road/ });
    expect(link).toHaveAttribute("href", "/wiki/salt-road#the-long-night");
    await userEvent.click(link);
    expect(screen.getByTestId("where")).toHaveTextContent("/wiki/salt-road#the-long-night");
  });
});
