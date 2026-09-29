import { changed, lineDiff, withContext } from "./lineDiff.js";

it("marks what was taken out and what was put in, in reading order", () => {
  const d = lineDiff("A river town.\n\nThe bridge is old.\nTolls at dawn.", "A river town.\n\nThe bridge is new.\nTolls at dawn.");
  expect(d).toEqual([
    { kind: "same", text: "A river town." },
    { kind: "same", text: "" },
    { kind: "del", text: "The bridge is old." },
    { kind: "add", text: "The bridge is new." },
    { kind: "same", text: "Tolls at dawn." },
  ]);
  expect(changed(d)).toBe(true);
});

it("says nothing changed for the same text", () => {
  expect(changed(lineDiff("One\nTwo", "One\nTwo"))).toBe(false);
});

it("handles a line added at the end and one removed at the start", () => {
  expect(lineDiff("Gone\nKept", "Kept\nNew")).toEqual([
    { kind: "del", text: "Gone" },
    { kind: "same", text: "Kept" },
    { kind: "add", text: "New" },
  ]);
});

it("folds long unchanged runs, keeping a line either side of a change", () => {
  const before = ["a", "b", "c", "d", "e", "f"].join("\n");
  const after = ["a", "b", "c", "D", "e", "f"].join("\n");
  expect(withContext(lineDiff(before, after), 1)).toEqual([
    { kind: "gap", count: 2 },
    { kind: "same", text: "c" },
    { kind: "del", text: "d" },
    { kind: "add", text: "D" },
    { kind: "same", text: "e" },
    { kind: "gap", count: 1 },
  ]);
});

it("gives up on a middle too large to diff in the tab", () => {
  const big = (n, tag) => Array.from({ length: n }, (_, i) => `${tag}${i}`).join("\n");
  expect(lineDiff(big(2500, "a"), big(2500, "b"))).toEqual({ tooBig: true });
});
