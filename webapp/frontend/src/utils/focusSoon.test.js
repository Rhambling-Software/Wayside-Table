import { afterEach, describe, expect, it } from "vitest";
import { focusIfLost, rowPlace } from "./focusSoon.js";

const draw = (names) => {
  document.body.innerHTML = `
    <ul id="outer">${names.map((n) => `<li id="row-${n}"><ul><li><button data-rowact="inner">x</button></li></ul><button data-rowact="remove" id="${n}">Remove</button></li>`).join("")}</ul>
    <button id="add">Add</button>`;
};
const el = (id) => document.getElementById(id);
const frames = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(done))));
const take = async (name, before = () => {}) => {
  el(name).focus();
  const moveOn = rowPlace(el(name), "add");
  el(`row-${name}`).remove();
  before();
  moveOn();
  await frames();
  return document.activeElement.id;
};

afterEach(() => {
  document.body.innerHTML = "";
});

describe("rowPlace (#1723)", () => {
  it("goes to the row that took its place", async () => {
    draw(["a", "b", "c"]);
    expect(await take("b")).toBe("c");
  });

  it("goes to the last row when the last one went", async () => {
    draw(["a", "b", "c"]);
    expect(await take("c")).toBe("b");
  });

  it("goes to the fallback when no row is left, or the list went with it", async () => {
    draw(["a"]);
    expect(await take("a")).toBe("add");
    draw(["a", "b"]);
    expect(await take("a", () => el("outer").remove())).toBe("add");
  });

  it("goes to the fallback when the button left cannot be used", async () => {
    draw(["a", "b"]);
    expect(await take("a", () => (el("b").disabled = true))).toBe("add");
  });

  it("leaves someone who has moved on where they are", async () => {
    draw(["a", "b", "c"]);
    expect(await take("a", () => el("c").focus())).toBe("c");
  });
});

describe("focusIfLost (#1723)", () => {
  it("moves the keyboard only when it was left on nothing", async () => {
    draw(["a", "b"]);
    focusIfLost("add");
    await frames();
    expect(document.activeElement.id).toBe("add");
    el("a").focus();
    focusIfLost(() => el("b"));
    await frames();
    expect(document.activeElement.id).toBe("a");
  });
});
