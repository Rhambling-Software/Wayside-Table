import { test } from "node:test";
import assert from "node:assert/strict";
import { keybindingSpec, buttonPlan, syncButton, BUTTON_ID } from "../scripts/bookmark.js";

const t = (key) => key;

test("the keybinding has no default key, needs no permission and presses once", () => {
  let pressed = 0;
  const spec = keybindingSpec({ t, press: () => { pressed += 1; } });
  assert.deepEqual(spec.editable, []);
  assert.equal(spec.restricted, false);
  assert.equal(spec.name, "QUESTBOARD.Bookmark.KeyName");
  assert.equal(spec.hint, "QUESTBOARD.Bookmark.KeyHint");
  assert.equal(spec.onDown(), true);
  assert.equal(pressed, 1);
});

test("the button follows capture", () => {
  assert.equal(buttonPlan({ capturing: true, present: false }), "add");
  assert.equal(buttonPlan({ capturing: true, present: true }), "keep");
  assert.equal(buttonPlan({ capturing: false, present: true }), "remove");
  assert.equal(buttonPlan({ capturing: false, present: false }), "keep");
});

function fakeRoot() {
  const children = [];
  const root = {
    children,
    querySelector: (sel) => children.find((c) => `#${c.id}` === sel) ?? null,
    appendChild: (c) => { c.remove = () => children.splice(children.indexOf(c), 1); children.push(c); },
  };
  const doc = {
    createElement: () => {
      const attrs = {};
      return {
        attrs, listeners: {},
        setAttribute: (k, v) => { attrs[k] = v; },
        addEventListener(type, fn) { this.listeners[type] = fn; },
      };
    },
  };
  return { root, doc };
}

test("the button is added once, labelled, and presses the bookmark", () => {
  const { root, doc } = fakeRoot();
  let pressed = 0;
  const args = { root, doc, capturing: true, label: "Mark this moment", press: () => { pressed += 1; } };
  assert.equal(syncButton(args), "add");
  assert.equal(syncButton(args), "keep");
  assert.equal(root.children.length, 1);
  const [button] = root.children;
  assert.equal(button.id, BUTTON_ID);
  assert.equal(button.type, "button");
  assert.equal(button.attrs["aria-label"], "Mark this moment");
  assert.equal(button.title, "Mark this moment");
  let prevented = false;
  button.listeners.click({ preventDefault: () => { prevented = true; } });
  assert.equal(pressed, 1);
  assert.ok(prevented);
});

test("the button goes when capture stops, and no root is not an error", () => {
  const { root, doc } = fakeRoot();
  const args = { root, doc, capturing: true, label: "x", press() {} };
  syncButton(args);
  assert.equal(syncButton({ ...args, capturing: false }), "remove");
  assert.equal(root.children.length, 0);
  assert.equal(syncButton({ ...args, root: null }), "keep");
});
