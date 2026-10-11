import { npcPage } from "./npcPage.js";

const THISTLE = {
  name: "Thistle",
  pronouns: "they/them",
  occupation: "ferry hand",
  want: "a berth on a sea-going ship",
  secret: "sold the ferry's schedule to smugglers",
  voice_cue: "quick, drops the ends of words",
};

describe("npcPage", () => {
  it("puts each field where the page keeps it", () => {
    const page = npcPage(THISTLE);
    expect(page.pronouns).toBe("they/them");
    expect(page.sidebar_fields).toEqual([{ label: "Occupation", value: "ferry hand" }]);
    expect(page.body).toBe(
      [
        "## Personality\n\nVoice: quick, drops the ends of words",
        "## Wants\n\na berth on a sea-going ship",
        ":::gm\n## Secrets\n\nsold the ferry's schedule to smugglers\n\n:::",
      ].join("\n\n"),
    );
  });

  it("keeps the secret only inside the GM block", () => {
    const [outside] = npcPage(THISTLE).body.split(":::gm");
    expect(outside).not.toContain("smugglers");
    expect(npcPage(THISTLE).body.match(/^:::/gm)).toHaveLength(2);
  });

  it("leaves out what was not drawn, headings included", () => {
    const page = npcPage({ name: "Pell", want: "quiet" });
    expect(page).toEqual({ body: "## Wants\n\nquiet" });
    expect(npcPage({ name: "Nobody" })).toEqual({ body: "" });
    expect(npcPage({ name: "Fen", secret: "owes a debt" }).body).toBe(":::gm\n## Secrets\n\nowes a debt\n\n:::");
  });
});
