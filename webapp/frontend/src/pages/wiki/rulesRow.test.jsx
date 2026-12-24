import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { EntryOpen, kindWord, PackLicences, plainSummary } from "./rulesBrowse.jsx";

// From the #1242 render check: cantrips read "Spell 7", and a row's summary
// showed its markdown.
describe("a rules row's words", () => {
  it("calls a PF2e cantrip a cantrip, at the rank it heightens to", () => {
    expect(kindWord({ kind: "spell", level: 7, traits: ["bard", "cantrip", "composition"] })).toBe("Cantrip 7");
    expect(kindWord({ kind: "spell", level: 3, traits: ["fire"] })).toBe("Spell 3");
    expect(kindWord({ kind: "creature", level: 2 })).toBe("Creature 2");
    expect(kindWord({ kind: "skill_action" })).toBe("Skill action");
  });

  it("draws a summary as plain words", () => {
    expect(plainSummary("**Area** 1 cubic foot")).toBe("Area 1 cubic foot");
    expect(plainSummary("## Activate\n\n---\n\n*Trigger* an ally moves")).toBe("Activate Trigger an ally moves");
    expect(plainSummary("See [Slowed](rule:slowed) and `DC 20`.")).toBe("See Slowed and DC 20.");
    expect(plainSummary("Deals 2d6 * 2 damage")).toBe("Deals 2d6 * 2 damage");
  });
});

// The credit a licence asks for has to be where the text is read (#1741).
describe("the licence a rule is used under", () => {
  const opened = (licence) =>
    render(
      <MemoryRouter>
        <EntryOpen
          hit={{ id: "r1", name: "Kelp" }}
          entry={{ load: async () => ({ id: "r1", name: "Kelp", kind: "creature", body_md: "It drifts.", licence }) }}
        />
      </MemoryRouter>,
    );

  it("names it under the record, with the credit it carries", async () => {
    opened({ id: "ogl-1.0a", name: "OGL 1.0a", notice: "Tome of Tides © 2020 Example Press." });
    await userEvent.click(await screen.findByText("Used under the OGL 1.0a"));
    expect(screen.getByText("Tome of Tides © 2020 Example Press.")).toBeVisible();
  });

  it("is one line when there is no credit to show, and nothing without a licence", async () => {
    const { unmount } = opened({ id: "cc-by-4.0", name: "CC BY 4.0", notice: null });
    expect(await screen.findByText("Used under the CC BY 4.0.")).toBeInTheDocument();
    unmount();
    opened(null);
    await screen.findByText("It drifts.");
    expect(screen.queryByText(/Used under/)).toBeNull();
  });

  it("lists a pack's own licence, then each its records carry", () => {
    render(
      <MemoryRouter>
        <PackLicences
          packs={[
            {
              id: "p1",
              name: "Open5e",
              licence: {},
              record_licences: [
                { id: "a", name: "OGL 1.0a", notice: "Tome of Tides." },
                { id: "b", name: "CC BY 4.0", notice: null },
              ],
            },
            { id: "p2", name: "Core", licence: { name: "ORC", notice: "ORC Notice." }, record_licences: [] },
            { id: "p3", name: "House rules", licence: {} },
          ]}
        />
      </MemoryRouter>,
    );
    const lines = [...document.querySelectorAll(".rules__licence p")].map((p) => p.textContent);
    expect(lines).toEqual([
      "Open5e · used under the OGL 1.0a: “Tome of Tides.”",
      "Open5e · used under the CC BY 4.0.",
      "Core · used under the ORC: “ORC Notice.”",
      "House rules.",
      "Licenses & notices",
    ]);
  });
});
