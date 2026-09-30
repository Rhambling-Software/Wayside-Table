/**
 * Sheet definitions in content packs (IS-430, IS-431; lane 11 PR 14): the
 * states of the upload report and a pack's own line that the Admin page's
 * tests don't reach.
 */

import { render, screen } from "@testing-library/react";
import { PackDefinitions, SheetReport, warningsBesideReport } from "./packSheets.jsx";

const inScope = (ui) => render(<div className="qb-set">{ui}</div>);

it("says a campaign pack's definitions are not used, with the server's note (Q9)", () => {
  const note = "A campaign's pack can't bring sheet definitions: an administrator's can.";
  inScope(
    <SheetReport
      entries={[
        {
          file: "sheets/character.json",
          entity_kind: "character",
          version: 2,
          status: "ignored",
          note,
          errors: [],
          warnings: [],
          fixtures: { passed: 0, failed: 0, failures: [] },
        },
      ]}
    />,
  );
  expect(screen.getByTestId("sheet-report-entry")).toHaveTextContent(`sheets/character.json: character v2, not used. ${note}`);
  expect(screen.queryByText(/fixtures/)).toBeNull();
  expect(screen.queryByText(/content went in/)).toBeNull();
  expect(warningsBesideReport([note, "Other."], [{ file: "sheets/character.json", note }])).toEqual(["Other."]);
});

it("says every fixture passed, and draws nothing for a pack with no definitions", () => {
  const { container } = inScope(<SheetReport entries={[]} />);
  expect(container.querySelector(".psr")).toBeNull();
  inScope(
    <SheetReport
      entries={[
        {
          file: "sheets/character.json",
          entity_kind: "character",
          version: 1,
          status: "activated",
          field_count: 1,
          errors: [],
          warnings: [],
          fixtures: { passed: 3, failed: 0, failures: [] },
        },
      ]}
    />,
  );
  expect(screen.getByText(/character v1; 1 field, activated/)).toBeInTheDocument();
  expect(screen.getByText(/all 3 evaluate to their expected values/)).toBeInTheDocument();
});

it("a pack's line: a block's count, a sample that fails, and nothing for none", () => {
  const { container } = inScope(<PackDefinitions definitions={[]} />);
  expect(container.querySelector(".pk__defs")).toBeNull();
  inScope(
    <PackDefinitions
      definitions={[
        {
          id: "k",
          entity_kind: "creature",
          version: 1,
          status: "active",
          sheets_count: 1,
          fixtures: { passed: 1, failed: 1, failures: [] },
        },
      ]}
    />,
  );
  expect(screen.getByTestId("pack-definitions")).toHaveTextContent("creature v1 (active, 1 block)");
  expect(screen.getByTestId("pack-definitions")).toHaveTextContent("1 of 2 samples evaluate to their expected values");
});
