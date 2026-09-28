/**
 * legacyDraftBody — the pre-lane-8 renderer `WikiDraftReview.jsx` still draws
 * a draft's before/after with (moved out of `WikiArticle.jsx`, lane 8 PR P3).
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { BodyWithLinks, buildWikiEntryLookup } from "./legacyDraftBody.jsx";

describe("BodyWithLinks", () => {
  const entries = [
    {
      id: "entry-1",
      entry_type: "npc",
      title: "Archivist Pell",
      aliases: [{ alias: "Pell" }],
    },
  ];

  it("renders wiki links as router links", () => {
    render(
      <MemoryRouter>
        <BodyWithLinks
          body="Ask [[Archivist Pell]] about the archive."
          entryByTitle={buildWikiEntryLookup(entries)}
          campaignId="campaign-1"
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole("link", { name: "Archivist Pell" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1",
    );
  });

  it("resolves wiki links by alias and keeps display text", () => {
    render(
      <MemoryRouter>
        <BodyWithLinks
          body="Ask [[pell|the archivist]] about the archive."
          entryByTitle={buildWikiEntryLookup(entries)}
          campaignId="campaign-1"
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole("link", { name: "the archivist" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1",
    );
  });
});

