import { request } from "../api/client.js";
import { plainClause, plainError, whyNot } from "./plainError.js";

const err = (message, status) => Object.assign(new Error(message), status === undefined ? {} : { status });

describe("plainError (CA-003, IS-370)", () => {
  it("shows the server's own sentence when the request was the problem", () => {
    expect(plainError(err("Type the campaign's name exactly to confirm deletion", 400), "No.")).toBe(
      "Type the campaign's name exactly to confirm deletion",
    );
    expect(plainError(err("Only the campaign's owner can do this", 403), "No.")).toBe(
      "Only the campaign's owner can do this",
    );
  });

  it("never shows a server failure, a dropped connection or a status line as it came", () => {
    expect(plainError(err("Internal server error", 500), "It did not save.")).toBe("It did not save.");
    expect(plainError(err("Failed to fetch"), "It did not save.")).toBe("It did not save.");
    expect(plainError(err("Request failed: 404", 404), "It did not save.")).toBe("It did not save.");
    expect(plainError(err("Not authenticated", 401), "It did not save.")).toBe("It did not save.");
    expect(plainError(undefined, "It did not save.")).toBe("It did not save.");
  });

  it("never shows a validation list, as the client really throws it", async () => {
    const detail = [{ type: "missing", loc: ["body", "name"], msg: "Field required" }];
    vi.stubGlobal("fetch", async () => ({ ok: false, status: 422, json: async () => ({ detail }) }));
    try {
      const thrown = await request("/api/x", { method: "POST" }).catch((e) => e);
      expect(plainError(thrown, "It did not save.")).toBe("It did not save.");
      expect(thrown.body.detail).toEqual(detail);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("blames the connection only when there was no answer (#1681)", () => {
    expect(whyNot(err("Failed to fetch"), "save")).toBe("Wayside Table didn’t answer, so it didn’t save.");
    expect(whyNot(err("Internal server error", 500), "save")).toBe("Wayside Table couldn’t save.");
    expect(whyNot(err("That name is taken", 409), "save")).toBe("That name is taken.");
  });

  it("drops the full stop for use inside a sentence", () => {
    expect(plainClause(err("That title is taken.", 409), "the server did not answer")).toBe("That title is taken");
    expect(plainClause(err("boom", 500), "the server did not answer")).toBe("the server did not answer");
  });
});
