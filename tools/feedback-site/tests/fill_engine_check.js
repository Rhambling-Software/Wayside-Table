/* The "Fill it in" recipes and engine (#1328), checked by rolling.
   Run by tests/test_companies.py, which fails on any line in "failures".

     node tests/fill_engine_check.js [rolls-per-trade-and-size] [path to suggested_facts.json]

   Prints one JSON object: { rolls, failures: [...], summary: {...} }. */
"use strict";
const vm = require("vm");
const fs = require("fs");
const path = require("path");

const STATIC = path.join(__dirname, "..", "static");
const ROLLS = parseInt(process.argv[2] || "2000", 10);
const LIVE = Math.max(20, Math.round(ROLLS / 40)); // rolls per trade and size that draw names live

const sandbox = { Math, console };
sandbox.window = sandbox;
vm.createContext(sandbox);
for (const f of ["name-styles.js", "name-engine.js", "fill-data.js", "fill-engine.js"]) {
  vm.runInContext(fs.readFileSync(path.join(STATIC, f), "utf8"), sandbox, { filename: f });
}
const D = sandbox.QB_FILL;
const E = sandbox.QB_FILL_ENGINE;
const N = sandbox.QB_NAME_ENGINE;
const failures = [];
const stats = { inLaws: 0, familyNames: 0 };
const seen = new Set();
function fail(msg) { if (!seen.has(msg)) { seen.add(msg); failures.push(msg); } }

const jobById = new Map(D.JOBS.map((j) => [j.id, j]));
const tradeById = new Map(D.TRADES.map((t) => [t.id, t]));
const order = D.SIZES;
const idx = (s) => order.indexOf(s);

/* ── The data, before any rolling ── */
function checkData() {
  if (jobById.size !== D.JOBS.length) fail("two jobs share an id");
  if (tradeById.size !== D.TRADES.length) fail("two trades share an id");
  if (D.TRADES.length !== 23) fail("expected 23 trades, found " + D.TRADES.length);
  if (D.TRADES.filter((t) => t.magic).length !== 1) fail("exactly one trade should be flagged magic");
  for (const [name, list, min] of [["GENERAL_TRAITS", D.GENERAL_TRAITS, 40], ["SECRETS", D.SECRETS, 40], ["WANTS", D.WANTS, 40], ["FEARS", D.FEARS, 40], ["RUMOURS", D.RUMOURS, 40]]) {
    if (list.length < min) fail(name + " has " + list.length + ", needs " + min);
    const texts = list.map((x) => (typeof x === "string" ? x : x.text));
    if (new Set(texts).size !== texts.length) fail(name + " has a duplicate");
  }
  if (!D.RUMOURS.some((r) => r.about === "company") || !D.RUMOURS.some((r) => r.about === "person")) fail("rumours need both kinds");
  if (new Set(D.GENERAL_TRAITS).size !== D.GENERAL_TRAITS.length) fail("a general trait is repeated");

  for (const j of D.JOBS) {
    if (!j.trades.length) fail(j.id + " works in no trade");
    if (j.traits.length < 4) fail(j.id + " has fewer than four traits");
    if (new Set(j.traits).size !== j.traits.length) fail(j.id + " repeats a trait");
    if (idx(j.minSize) < 0) fail(j.id + " has a bad minSize");
    if (typeof j.relativeChance !== "number" || j.relativeChance < 0 || j.relativeChance > 1) fail(j.id + " has a bad relativeChance");
    for (const t of j.trades) if (!tradeById.has(t)) fail(j.id + " lists unknown trade " + t);
    if (new Set(j.trades).size !== j.trades.length) fail(j.id + " lists a trade twice");
    for (const t of Object.keys(j.titles || {})) if (j.trades.indexOf(t) === -1) fail(j.id + " has a title for " + t + ", which it does not work in");
  }

  const placeKeys = ["river", "coast", "hills", "water"];
  const fixedKeys = new Set(["given", "given's", "surname", "surname2", "place", "town", ...placeKeys]);
  for (const t of D.TRADES) {
    const where = "trade " + t.id;
    if (!D.NEEDS || t.needs.some((n) => !D.NEEDS[n])) fail(where + " needs a place that NEEDS does not describe");
    if (!t.sizes.length) fail(where + " has no sizes");
    for (const s of t.sizes) {
      const [lo, hi] = t.headcount[s] || [];
      if (!lo || hi < lo) { fail(where + " has no headcount for " + s); continue; }
      const runner = jobById.get(t.runBy[s]);
      if (!runner) { fail(where + " " + s + ": runBy " + t.runBy[s] + " is not a job"); continue; }
      const req = t.requires[s] || [];
      const jobs = [runner, ...req.map((id) => jobById.get(id))];
      if (jobs.some((j) => !j)) { fail(where + " " + s + ": a required job is not a job"); continue; }
      const eligible = E.eligibleJobs(t.id, s);
      for (const j of jobs) if (eligible.indexOf(j) === -1) fail(where + " " + s + ": " + j.id + " is not eligible (not listed for the trade, or too large)");
      const tally = {};
      for (const j of jobs) tally[j.id] = (tally[j.id] || 0) + 1;
      for (const id of Object.keys(tally)) if (tally[id] > (jobById.get(id).max || 1)) fail(where + " " + s + ": " + id + " is required more often than its max");
      if (jobs.length > lo) fail(where + " " + s + ": the runner and required jobs (" + jobs.length + ") exceed the lowest headcount " + lo);
      const places = eligible.reduce((n, j) => n + (j.max || 1), 0);
      if (places < hi) fail(where + " " + s + ": only " + places + " places for a headcount of " + hi);
      // Variety, not only capacity: enough different jobs that a large company is not a crowd of one.
      if (eligible.length < hi - 1) fail(where + " " + s + ": only " + eligible.length + " different jobs for a headcount of " + hi);
      if (!t.namePatterns.some((n) => !n.sizes || n.sizes.indexOf(s) !== -1)) fail(where + " " + s + " has no name pattern");
    }
    for (const s of Object.keys(t.headcount)) if (t.sizes.indexOf(s) === -1) fail(where + " has a headcount for " + s + ", which it does not come in");
    if (t.namePatterns.length < 4) fail(where + " has fewer than four name patterns");
    if (!t.namePatterns.some((n) => /\{(given|given's|surname)\}/.test(n.p))) fail(where + " has no pattern on the owner's name");
    if (t.does.length < 4) fail(where + " has fewer than four what-it-does lines");
    for (const n of t.namePatterns) if (/& (Sons|Daughters?)\b/.test(n.p)) fail(where + " has a gendered family name pattern: " + n.p + " (D346)");
    // Templates are compared on their own words: the slots ({beer}) are filled differently each roll.
    for (let a = 0; a < t.does.length; a++) for (let b = a + 1; b < t.does.length; b++) if (E.nearlySame(t.does[a].replace(/\{[^}]*\}/g, " "), t.does[b].replace(/\{[^}]*\}/g, " "))) fail(where + " has two what-it-does lines that say nearly the same: " + t.does[a] + " | " + t.does[b]);
    // Every {slot} a line or pattern uses has a word list or a fixed value.
    const slots = [...t.namePatterns.map((n) => n.p), ...t.does].join(" ").match(/\{[a-z0-9']+\}/g) || [];
    for (const raw of slots) {
      const k = raw.slice(1, -1), base = k.replace(/[0-9]+$/, "");
      if (!fixedKeys.has(k) && !t.slotWords[base]) fail(where + " uses {" + k + "} with no word list");
      if (placeKeys.indexOf(k) !== -1 && t.needs.indexOf(k) === -1) fail(where + " uses {" + k + "} but does not need it");
    }
    for (const k of Object.keys(t.slotWords)) if (t.slotWords[k].length < 4) fail(where + " slotWords." + k + " has fewer than four words");
    // Each place a trade can need has at least two lines that do not depend on it, so a roll never runs dry.
    const free = t.does.filter((l) => !/\{(river|coast|hills|water)\}/.test(l));
    if (free.length < 2) fail(where + " has fewer than two lines that need no place");
  }
}

/* ── The fact tables against suggested_facts.json ──
   Every fact the wiki suggests, for every system and page type, is a table here,
   a page link, or free text, and no table is for a fact nobody suggests. */
function checkFacts(file) {
  const sf = JSON.parse(fs.readFileSync(file, "utf8"));
  const FV = D.FACT_VALUES, NT = D.FACT_NOT_TABLES;
  const suggested = new Set();
  const pick = (spec, system) => spec[system] || spec.generic;
  for (const system of Object.keys(sf)) {
    if (D.SYSTEMS.indexOf(system) === -1) fail("suggested_facts.json has a system the tables do not know: " + system);
    for (const [type, facts] of Object.entries(sf[system])) {
      for (const f of facts) {
        if (f.known) continue;
        suggested.add(type + "." + f.label);
        const spec = FV[type] && FV[type][f.label];
        const isLink = NT.link.indexOf(f.label) !== -1, isFree = NT.free.indexOf(type + "." + f.label) !== -1;
        const kinds = (spec ? 1 : 0) + (isLink ? 1 : 0) + (isFree ? 1 : 0);
        if (kinds !== 1) { fail(system + " " + type + "." + f.label + ": must be exactly one of a table, a page link, or free text (is " + kinds + ")"); continue; }
        if (spec && spec.dependsOn) {
          const base = pick(FV[type][spec.dependsOn], system);
          for (const v of base) if (!(spec.by[v] && spec.by[v].length)) fail(type + "." + f.label + " has no values for " + spec.dependsOn + " " + v);
        } else if (spec) {
          const list = pick(spec, system);
          if (!list || !list.length) fail(system + " " + type + "." + f.label + " has no values");
        }
      }
    }
  }
  for (const [type, tables] of Object.entries(FV)) {
    for (const [label, spec] of Object.entries(tables)) {
      if (!suggested.has(type + "." + label)) fail("table " + type + "." + label + " is for a fact nobody suggests");
      for (const sys of Object.keys(spec)) if (sys !== "dependsOn" && sys !== "by" && D.SYSTEMS.indexOf(sys) === -1) fail(type + "." + label + " has a list for unknown system " + sys);
      const lists = spec.by ? Object.values(spec.by) : D.SYSTEMS.map((x) => spec[x]).filter(Boolean);
      for (const list of lists) {
        const texts = list.map((e) => (typeof e === "string" ? e : e.v || (e.fromJobs ? "jobs" : e.fromTrades ? "trades" : "")));
        if (texts.some((t) => !t)) fail(type + "." + label + " has an empty value");
        if (new Set(texts).size !== texts.length) fail(type + "." + label + " repeats a value");
        for (const e of list) if (typeof e === "object" && e.w !== undefined && !(e.w > 0)) fail(type + "." + label + " has a bad weight");
      }
    }
  }
  for (const link of NT.link) if (!Array.from(suggested).some((x) => x.endsWith("." + link))) fail("page link " + link + " is not a suggested fact");
  return Object.values(FV).reduce((n, t) => n + Object.keys(t).length, 0);
}

/* ── The rolls ── */
function checkCompany(c, trade, size, tag) {
  const ids = c.people.map((p) => p.job);
  const [lo, hi] = trade.headcount[size];
  if (c.people.length < lo || c.people.length > hi) fail(tag + ": headcount " + c.people.length + " outside " + lo + "-" + hi);
  if (c.trade.id !== trade.id || c.size !== size) fail(tag + ": wrong trade or size");
  if (ids[0] !== trade.runBy[size]) fail(tag + ": the first person is not the one who runs it");
  const tally = {};
  for (const id of ids) tally[id] = (tally[id] || 0) + 1;
  const need = {};
  for (const id of [trade.runBy[size], ...(trade.requires[size] || [])]) need[id] = (need[id] || 0) + 1;
  for (const id of Object.keys(need)) if ((tally[id] || 0) < need[id]) fail(tag + ": required job " + id + " is missing");
  const eligible = new Set(E.eligibleJobs(trade.id, size).map((j) => j.id));
  for (const id of Object.keys(tally)) {
    if (!eligible.has(id)) fail(tag + ": " + id + " does not belong in this trade and size");
    if (tally[id] > (jobById.get(id).max || 1)) fail(tag + ": too many of " + id);
  }
  const traits = c.people.map((p) => p.trait);
  if (new Set(traits).size !== traits.length) fail(tag + ": a trait is repeated");
  const names = c.people.map((p) => p.name);
  if (new Set(names).size !== names.length) fail(tag + ": two people share a name");

  // The name of the company agrees with the rolled owner.
  const owner = c.people[0];
  if (!owner.isOwner || c.people.slice(1).some((p) => p.isOwner)) fail(tag + ": exactly the first person is the owner");
  if (/\{given's\}/.test(c.pattern) && c.name.indexOf(N.possessive(owner.given)) === -1) fail(tag + ": '" + c.name + "' does not carry the owner's given name " + owner.given);
  else if (/\{given\}/.test(c.pattern) && c.name.indexOf(owner.given) === -1) fail(tag + ": '" + c.name + "' does not carry " + owner.given);
  if (/\{surname\}/.test(c.pattern) && c.name.indexOf(owner.surname) === -1) fail(tag + ": '" + c.name + "' does not carry the owner's surname " + owner.surname);
  if (/\{place\}/.test(c.pattern) && c.name.indexOf(c.location.place) === -1) fail(tag + ": '" + c.name + "' does not carry its place");
  if (/[{}]/.test(c.name)) fail(tag + ": an unfilled slot in the name '" + c.name + "'");

  // Blood relatives share the owner's surname; an in-law married in and keeps
  // their own; nobody else shares it (#1328).
  const inLaws = new Set(D.RELATIONS.filter((r) => r.inLaw).map((r) => r.label));
  for (const p of c.people.slice(1)) {
    const inLaw = p.relation && inLaws.has(p.relation);
    if (p.relation && !inLaw && p.surname !== owner.surname) fail(tag + ": relative " + p.name + " does not share the owner's surname");
    if (inLaw && p.surname === owner.surname) fail(tag + ": in-law " + p.name + " shares the owner's surname");
    if (!p.relation && p.surname === owner.surname) fail(tag + ": " + p.name + " shares the owner's surname but is not marked as kin");
    if (inLaw) stats.inLaws++;
    if (p.name !== p.given + " " + p.surname) fail(tag + ": name parts do not make the name for " + p.name);
  }
  if (c.people.filter((p) => p.relation).length > Math.max(1, Math.floor(c.people.length / 2))) fail(tag + ": too many relatives");

  // The place suits the trade.
  if (trade.needs.length) {
    if (!trade.needs.includes(c.location.need) || !c.location.features[c.location.need]) fail(tag + ": the place does not suit the trade");
  } else if (c.location.need) fail(tag + ": a place was needed that the trade does not ask for");

  // Nothing left unfilled, and the right amount of it.
  const texts = [...c.does, c.secret, c.want, c.fear, ...c.rumours, c.location.text];
  for (const x of texts) if (/[{}]|undefined|null/.test(x)) fail(tag + ": unfilled or broken text: " + x);
  for (const p of c.people) if (!p.title || !p.trait || /[{}]/.test(p.title + p.trait)) fail(tag + ": a person lacks a title or trait");
  if (c.does.length !== (size === "small" ? 1 : 2)) fail(tag + ": wrong number of what-it-does lines");
  if (new Set(c.does).size !== c.does.length) fail(tag + ": the same line twice");
  if (c.does.length === 2 && E.nearlySame(c.does[0], c.does[1])) fail(tag + ": two what-it-does lines say nearly the same: " + c.does.join(" | "));
  // No gendered family names (D346), and a family name only with a blood relative in it.
  if (/& (Sons|Daughters?)\b/.test(c.name)) fail(tag + ": a gendered family name '" + c.name + "' (D346)");
  if (/& (Kin|Family|Children)\b/.test(c.name)) {
    stats.familyNames++;
    if (!c.people.some((p) => p.relation && !inLaws.has(p.relation))) fail(tag + ": '" + c.name + "' names the family but nobody in it is the owner's blood kin");
  }
  if (c.rumours.length !== 2 || c.rumours[0] === c.rumours[1]) fail(tag + ": rumours");
  if (c.name !== c.name.trim() || /\s{2,}/.test(c.name)) fail(tag + ": whitespace in the name");
  if (c.name.charAt(0) !== c.name.charAt(0).toUpperCase()) fail(tag + ": name does not start with a capital");
}

/* Names are drawn from the generators ahead of time, so the bulk of the rolls test the
   recipes rather than the speed of the name engine. A smaller pass at the end draws live. */
const pools = {};
function poolDraw(styleId) {
  if (!pools[styleId]) {
    const st = N.styles.find((x) => x.id === styleId), out = [];
    for (let tries = 0; out.length < 1500 && tries < 60000; tries++) { const n = st.make(); if (n && N.ok(n, st)) out.push(n); }
    pools[styleId] = out;
  }
  const p = pools[styleId];
  return p[Math.floor(Math.random() * p.length)];
}

function run() {
  checkData();
  const factTables = process.argv[3] ? checkFacts(process.argv[3]) : 0;
  let rolls = 0;
  const styleSets = [["hearth"], ["hearth", "sun", "north"], E.personStyles()];
  for (const trade of D.TRADES) {
    for (const size of trade.sizes) {
      for (let i = 0; i < ROLLS; i++) {
        // Most rolls use one style (fast); some mix them all, so the surname rule is tried on every style.
        const styles = i % 10 === 0 ? styleSets[2] : i % 10 < 3 ? styleSets[1] : styleSets[0];
        let c;
        try { c = E.roll({ trade: trade.id, size, nameStyles: styles, draw: poolDraw }); }
        catch (e) { fail(trade.id + " " + size + ": roll threw " + e.message); break; }
        checkCompany(c, trade, size, trade.id + " " + size);
        rolls++;
      }
    }
  }

  // Surprise me, any size: always a real trade and size.
  for (let i = 0; i < ROLLS; i++) {
    const c = E.roll({ draw: poolDraw });
    const t = tradeById.get(c.trade.id);
    if (!t || t.sizes.indexOf(c.size) === -1) fail("surprise me gave " + c.trade.id + " " + c.size);
    checkCompany(c, t, c.size, "surprise " + c.trade.id + " " + c.size);
    rolls++;
  }
  // A size, any trade; and magic switched off.
  for (const size of D.SIZES) {
    for (let i = 0; i < ROLLS / 4; i++) {
      const c = E.roll({ size, magic: false, draw: poolDraw });
      if (c.trade.magic) fail("magic came up while switched off (" + size + ")");
      if (c.size !== size) fail("asked for " + size + " and got " + c.size);
      rolls++;
    }
  }
  const magic = D.TRADES.find((t) => t.magic);
  let threw = false;
  try { E.roll({ trade: magic.id, magic: false }); } catch (e) { threw = true; }
  if (!threw) fail("asking for the magic trade while it is switched off did not stop");
  let sawMagic = false;
  for (let i = 0; i < 4000 && !sawMagic; i++) sawMagic = E.roll({ draw: poolDraw }).trade.magic;
  if (!sawMagic) fail("the magic trade never came up in 4000 surprise rolls while switched on");
  threw = false;
  try { E.roll({ trade: "mercenary", size: "small" }); } catch (e) { threw = true; }
  if (!threw) fail("a size the trade does not come in was accepted");

  // The same checks with names drawn live from the generators, mixed styles throughout.
  for (const trade of D.TRADES) {
    for (const size of trade.sizes) {
      for (let i = 0; i < LIVE; i++) {
        let c;
        try { c = E.roll({ trade: trade.id, size, nameStyles: i % 2 ? styleSets[2] : styleSets[1] }); }
        catch (e) { fail("live " + trade.id + " " + size + ": roll threw " + e.message); break; }
        checkCompany(c, trade, size, "live " + trade.id + " " + size);
        rolls++;
      }
    }
  }

  // Every job, trade and size reached at least once, so no recipe is dead data.
  const reached = new Set();
  for (const trade of D.TRADES) for (const size of trade.sizes) for (let i = 0; i < 300; i++) for (const p of E.roll({ trade: trade.id, size, draw: poolDraw }).people) reached.add(p.job + "@" + trade.id);
  for (const j of D.JOBS) for (const t of j.trades) {
    const t0 = tradeById.get(t);
    const largest = t0.sizes[t0.sizes.length - 1];
    if (idx(j.minSize) <= idx(largest) && !reached.has(j.id + "@" + t)) fail("job " + j.id + " never came up in " + t + " across 300 rolls of each size");
  }
  // The new rules were actually exercised, not just never reached.
  if (!stats.inLaws) fail("no in-law came up in any roll");
  if (!stats.familyNames) fail("no family-named company (& Kin, & Family) came up in any roll");
  return { rolls, factTables };
}

const done = run();
console.log(JSON.stringify({
  rolls: done.rolls, factTables: done.factTables, stats, failures: failures.slice(0, 60), failureCount: failures.length,
  tradeIds: D.TRADES.map((t) => t.id), counts: { jobs: D.JOBS.length, trades: D.TRADES.length },
}));
