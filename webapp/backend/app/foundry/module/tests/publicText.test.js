import { test } from "node:test";
import assert from "node:assert/strict";
import { publicHtml } from "../scripts/publicText.js";
import { htmlToText } from "../scripts/handouts.js";
import { plainText } from "../scripts/play.js";

const read = (html) => htmlToText(html).replace(/\s+/g, " ");

test("text with nothing private is unchanged", () => {
  const html = '<h1>The Mill</h1><p class="lead" data-visibility="all">It is <em>quiet</em>.<br>2 < 3</p>';
  assert.equal(publicHtml(html), html);
  assert.equal(publicHtml(undefined), "");
  assert.equal(publicHtml(""), "");
});

test("a secret block is dropped with everything in it, a revealed one is kept", () => {
  assert.equal(read('<p>Open.</p><section class="secret" id="s1"><p>The <b>cellar</b> key.</p></section><p>After.</p>'), "Open. After.");
  assert.equal(read('<section class="secret revealed"><p>Known.</p></section>'), "Known.");
  assert.equal(read("<SECTION CLASS='box Secret'>x</SECTION>y"), "y");
  assert.equal(read("<section class=secret>x</section>y"), "y");
  assert.equal(read('<section class="secretive">x</section>y'), "xy");
});

test("a block inside a secret one does not end it", () => {
  assert.equal(read('a<section class="secret"><section>b</section>c<section class="revealed secret">d</section>e</section>f'), "af");
  assert.equal(read('a<div class="secret"><p>b<p>c<br><img src="x">d</div>e'), "ae");
});

test("an element marked for the GM or an owner is dropped", () => {
  assert.equal(plainText('Reflex save <span data-visibility="gm">DC 24</span> basic'), "Reflex save basic");
  assert.equal(plainText("one<span data-visibility='owner'>two</span>three"), "one three");
  assert.equal(plainText("<span data-visibility=gm>x</span>y"), "y");
  assert.equal(plainText('<img data-visibility="gm" src="x">y'), "y");
});

test("a > inside a quoted attribute does not end the tag", () => {
  assert.equal(plainText('<span title="a > b" data-visibility="gm">x</span>y'), "y");
  assert.equal(plainText('<span data-visibility="gm">x<i title="</span>">z</i></span>y'), "y");
});

test("a private element that is never closed, or closed by the wrong tag, takes the rest", () => {
  assert.equal(read('a<section class="secret">b<p>c'), "a");
  assert.equal(read('<div>a<section class="secret">b</div>c'), "a");
  assert.equal(read('a<section class="secret"'), "a");
});

test("a comment is dropped, whatever is in it", () => {
  assert.equal(read("a<!-- <p>note > x</p> -->b"), "ab");
  assert.equal(read("a<!-- open"), "a");
});
