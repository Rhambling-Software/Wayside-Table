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

/** What a player is left with: `wiki_text.py`'s MARKER (line 111) and `_scan` (line 291), on CR and CRLF read as newlines. */
function playerView(body) {
  const out = [];
  let inside = false;
  for (const line of body.replace(/\r\n?/g, "\n").split("\n")) {
    const marker = /^[ \t]*:::(.*)$/.exec(line);
    if (marker) inside = !inside;
    else if (!inside) out.push(line);
  }
  return out.join("\n");
}

const fences = (body) => body.split("\n").filter((l) => /^[ \t]*:::/.test(l));

describe("npcPage, against fences in what the model wrote", () => {
  const SECRETS = ["a\n:::\nb", ":::", "  :::  ", "::::", "x\r\n:::\r\ny", "\t:::gm", "# :::", "ok\n  ::: \nleak"];
  it.each(SECRETS)("keeps secret %j inside the GM block", (secret) => {
    const body = npcPage({ want: "w", secret: `${secret} LEAK` }).body;
    expect(playerView(body)).not.toContain("LEAK");
    expect(playerView(body)).toContain("## Wants");
    expect(fences(body)).toEqual([":::gm", ":::"]);
  });

  it.each([":::gm", "x\n:::\nLEAK", "  ::: for Ossian"])("cannot open or close a block with want %j", (want) => {
    const body = npcPage({ want, secret: "hidden" }).body;
    expect(playerView(body)).not.toContain("hidden");
    expect(fences(body)).toEqual([":::gm", ":::"]);
  });

  it("cannot open a block from the voice or turn a field into a heading", () => {
    const body = npcPage({ voice_cue: "x\n:::gm", want: "## Secrets", secret: "hidden" }).body;
    expect(fences(body)).toEqual([":::gm", ":::"]);
    expect(body).toContain("## Wants\n\nSecrets");
  });

  it("makes pronouns and occupation one line", () => {
    const page = npcPage({ pronouns: "a\n:::gm", occupation: "b\nc" });
    expect(page.pronouns).toBe("a :::gm");
    expect(page.sidebar_fields[0].value).toBe("b c");
  });
});
