import { plainClause, plainError } from "./plainError.js";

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
    expect(plainError(Object.assign(new Error(), { status: 422, message: [{ loc: ["body"] }] }), "It did not save.")).toBe(
      "It did not save.",
    );
    expect(plainError(err("Not authenticated", 401), "It did not save.")).toBe("It did not save.");
    expect(plainError(undefined, "It did not save.")).toBe("It did not save.");
  });

  it("drops the full stop for use inside a sentence", () => {
    expect(plainClause(err("That title is taken.", 409), "the server did not answer")).toBe("That title is taken");
    expect(plainClause(err("boom", 500), "the server did not answer")).toBe("the server did not answer");
  });
});
