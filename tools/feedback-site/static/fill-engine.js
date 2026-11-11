/* "Fill it in" (#1328), slice 1: rolls a company from the recipes in
   fill-data.js, drawing people's and places' names from the names page's own
   generators (name-engine.js). Offline, no server, no AI.

   Needs, in this order: name-styles.js, name-engine.js, fill-data.js.

   roll({ trade, size, magic, nameStyles }) returns one company:
     trade       a trade id, or null for "Surprise me"
     size        "small" | "medium" | "large", or null for any the trade comes in
     magic       false leaves the magic trade out (default true)
     nameStyles  person-name style ids to draw people from (default ["hearth"])
     draw        (tests only) a function(styleId) returning a name, in place of the generators

   The rules (the engine test rolls every trade and size thousands of times
   and checks each):
     - who runs it, then the jobs the trade requires at that size, come first;
       the remaining places are filled from every job that lists the trade and
       is not above the size, never more of a job than its max
     - the headcount is within the trade's range for the size
     - no two people share a trait
     - a name built on the owner uses the rolled owner's name
     - a blood relative of the owner shares the owner's surname, and nobody
       else does: an in-law married in, so keeps their own (#1328)
     - a name on the family ("{surname} & Kin", "& Family", "& Children";
       D346) is only chosen when the company has a blood relative in it
     - a company's two "what it does" lines are never the same or nearly so */
window.QB_FILL_ENGINE = (function () {
  var D = window.QB_FILL, N = window.QB_NAME_ENGINE;
  var ORDER = D.SIZES;

  function rnd(n) { return Math.floor(Math.random() * n); }
  function pick(a) { return a[rnd(a.length)]; }
  function between(lo, hi) { return lo + rnd(hi - lo + 1); }
  var FAMILY_NAME = /& (Kin|Family|Children)\b/;
  /* Two lines say nearly the same thing when, past the small words, most of
     their words are shared (or one is the other). */
  var SMALL = { the: 1, a: 1, an: 1, and: 1, of: 1, to: 1, in: 1, for: 1, with: 1, on: 1, at: 1, by: 1, from: 1 };
  function words(s) { return s.toLowerCase().replace(/[^a-z' ]+/g, " ").split(/\s+/).filter(function (w) { return w && !SMALL[w]; }); }
  function nearlySame(a, b) {
    if (a.trim().toLowerCase() === b.trim().toLowerCase()) return true;
    var x = words(a), y = words(b);
    if (!x.length || !y.length) return false;
    var setY = {}; y.forEach(function (w) { setY[w] = 1; });
    var shared = x.filter(function (w) { return setY[w]; }).length;
    return shared / Math.min(x.length, y.length) >= 0.75;
  }
  function shuffled(a) {
    var out = a.slice();
    for (var i = out.length - 1; i > 0; i--) { var j = rnd(i + 1), t = out[i]; out[i] = out[j]; out[j] = t; }
    return out;
  }
  function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
  function low(s) { return s.charAt(0).toLowerCase() + s.slice(1); }
  function byId(list, id) { for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i]; return null; }
  function style(id) { return byId(N.styles, id); }

  /* A name from one of the names page's generators, passed through the same
     checks every name on that page passes. */
  function drawName(styleId) {
    var s = style(styleId);
    for (var i = 0; i < 400; i++) {
      var n = s.make();
      if (n && N.ok(n, s)) return n;
    }
    throw new Error("could not draw a " + styleId + " name");
  }
  function split(full) {
    var i = full.indexOf(" ");
    return { given: full.slice(0, i), surname: full.slice(i + 1) };
  }
  /* The styles a company's people can come from: those whose names have a given name and
     a family name. Leshy names are one word or "of the Grove", and a deity's is a saint's
     title, so neither can share a surname. */
  var NO_FAMILY = { leshy: 1, deity: 1 };
  function personStyles() { return N.styles.filter(function (s) { return s.kind === "person" && !NO_FAMILY[s.id]; }).map(function (s) { return s.id; }); }

  /* ── The jobs a trade can have at a size ── */
  function sizeIndex(size) { return ORDER.indexOf(size); }
  var eligibleCache = {};
  function eligibleJobs(tradeId, size) {
    var key = tradeId + "/" + size;
    return eligibleCache[key] || (eligibleCache[key] = D.JOBS.filter(function (j) { return j.trades.indexOf(tradeId) !== -1 && sizeIndex(j.minSize) <= sizeIndex(size); }));
  }
  function titleOf(job, tradeId) { return (job.titles && job.titles[tradeId]) || job.label; }

  /* ── Where it is ── */
  function placeName(size, draw) {
    var id = size === "small" ? pick(["village", "village", "towns"]) : size === "medium" ? pick(["towns", "towns", "village", "city"]) : pick(["city", "city", "towns"]);
    return draw(id);
  }
  function featureName(need, draw) {
    if (need === "river") return "River " + N.riverName();
    if (need === "water") return N.riverName() + " Brook";
    var id = need === "coast" ? "coast" : "mountain";
    return draw(id).replace(/^The /, "the ");
  }

  /* ── Filling {slots} ── */
  var PROPER = { sign: 1, kind: 1, given: 1, "given's": 1, surname: 1, surname2: 1, place: 1, town: 1, river: 1, coast: 1, hills: 1, water: 1 };
  function fill(text, ctx) {
    var used = {};
    return text.replace(/\{([a-z0-9']+)\}/g, function (all, key, at) {
      var v;
      if (ctx.fixed.hasOwnProperty(key)) {
        v = ctx.fixed[key];
      } else {
        var base = key.replace(/[0-9]+$/, "");
        var words = ctx.words[base];
        if (!words) throw new Error("no word list for {" + key + "} in " + text);
        var pool = words.filter(function (w) { return !used[base + ":" + w]; });
        v = pick(pool.length ? pool : words);
        used[base + ":" + v] = true;
      }
      if (at === 0 && (key === "company" || !ctx.fixed.hasOwnProperty(key))) return cap(v);
      return PROPER[key.replace(/[0-9]+$/, "")] || ctx.fixed.hasOwnProperty(key) ? v : low(v);
    });
  }
  var PLACE_SLOTS = ["river", "coast", "hills", "water"];
  function usesMissingPlace(line, location) {
    return PLACE_SLOTS.some(function (k) { return line.indexOf("{" + k + "}") !== -1 && !(location.features && location.features[k]); });
  }

  /* ── The roll ── */
  function chooseTrade(opts) {
    var allowMagic = opts.magic !== false;
    if (opts.trade) {
      var t = byId(D.TRADES, opts.trade);
      if (!t) throw new Error("unknown trade " + opts.trade);
      if (t.magic && !allowMagic) throw new Error("magic is switched off");
      if (opts.size && t.sizes.indexOf(opts.size) === -1) throw new Error(t.label + " does not come in " + opts.size);
      return t;
    }
    var pool = D.TRADES.filter(function (t) { return (allowMagic || !t.magic) && (!opts.size || t.sizes.indexOf(opts.size) !== -1); });
    if (!pool.length) throw new Error("no trade fits");
    return pick(pool);
  }

  function roll(opts) {
    opts = opts || {};
    var trade = chooseTrade(opts);
    var size = opts.size || pick(trade.sizes);
    var draw = opts.draw || drawName; // a test may hand in names it drew earlier
    var styles = (opts.nameStyles && opts.nameStyles.length ? opts.nameStyles : ["hearth"]);
    styles.forEach(function (id) { if (NO_FAMILY[id] || !style(id)) throw new Error(id + " names cannot be used for a company's people"); });

    /* Where: a place that suits the trade. */
    var need = trade.needs.length ? pick(trade.needs) : null;
    var location = { place: placeName(size, draw), need: need, features: {} };
    if (need) location.features[need] = featureName(need, draw);
    location.text = location.place + (need ? ", " + (need === "river" ? "on the " + location.features.river : need === "coast" ? "on the coast, by " + location.features.coast : need === "hills" ? "under " + location.features.hills : "beside the " + location.features.water) : "");
    location.needsText = trade.needs.length ? trade.needs.map(function (k) { return D.NEEDS[k]; }).join(", or ") : "";

    /* Who: the one who runs it, what the trade requires, then whoever fits. */
    var range = trade.headcount[size];
    var count = between(range[0], range[1]);
    var jobs = [];
    var tally = {};
    function add(id) { jobs.push(byId(D.JOBS, id)); tally[id] = (tally[id] || 0) + 1; }
    add(trade.runBy[size]);
    (trade.requires[size] || []).forEach(add);
    var eligible = eligibleJobs(trade.id, size);
    while (jobs.length < count) {
      var open = eligible.filter(function (j) { return (tally[j.id] || 0) < (j.max || 1); });
      if (!open.length) break;
      // A job not yet in the company is four times as likely as a second of one.
      var bag = [];
      open.forEach(function (j) { var w = tally[j.id] ? 1 : 4; for (var i = 0; i < w; i++) bag.push(j); });
      add(pick(bag).id);
    }

    /* The people: the owner first, whose name the company may carry. */
    var ownerStyle = pick(styles);
    var ownerName = draw(ownerStyle), o = split(ownerName);
    var people = [], givens = {}, fulls = {};
    givens[o.given] = true; fulls[ownerName] = true;
    var maxKin = Math.max(1, Math.floor(count / 2));
    var kin = 0;
    var usedTraits = {};
    // A trait nobody in the company has: the job's own, or one from the general pool.
    function unused(list) {
      for (var i = 0; i < 24; i++) { var t = pick(list); if (!usedTraits[t]) return t; }
      var left = list.filter(function (t) { return !usedTraits[t]; });
      return left.length ? pick(left) : null;
    }
    function traitFor(job) {
      var t = (Math.random() < 0.65 && unused(job.traits)) || unused(D.GENERAL_TRAITS) || unused(job.traits);
      usedTraits[t] = true;
      return t;
    }
    jobs.forEach(function (job, i) {
      var p = { job: job.id, title: titleOf(job, trade.id), isOwner: i === 0, relation: null };
      if (i === 0) {
        p.name = ownerName; p.given = o.given; p.surname = o.surname; p.style = ownerStyle;
      } else {
        var kinHere = kin < maxKin && Math.random() < job.relativeChance;
        var pool = D.RELATIONS.filter(function (r) { return r.young === !!job.young; });
        var relation = kinHere ? pick(pool) : null;
        if (relation && !relation.inLaw) {
          // The owner's blood kin: a given name from the owner's style, the owner's surname.
          for (var tries = 0; tries < 60; tries++) {
            var k = split(draw(ownerStyle));
            if (givens[k.given]) continue;
            p.given = k.given; p.surname = o.surname; p.name = k.given + " " + o.surname; p.style = ownerStyle;
            break;
          }
          p.relation = relation.label;
          p.blood = true;
          kin++;
        } else {
          for (var t2 = 0; t2 < 200; t2++) {
            var st = pick(styles), n = draw(st), s = split(n);
            if (givens[s.given] || fulls[n] || s.surname === o.surname) continue;
            p.given = s.given; p.surname = s.surname; p.name = n; p.style = st;
            break;
          }
          // An in-law married in: kin, but with a family name of their own.
          if (relation) { p.relation = relation.label; kin++; }
        }
        if (!p.name) throw new Error("could not draw a name for " + job.id);
      }
      givens[p.given] = true; fulls[p.name] = true;
      p.trait = traitFor(job);
      people.push(p);
    });
    var owner = people[0];

    /* What it is called: a pattern fitted to the trade and the size. */
    var words = trade.slotWords;
    var surname2;
    for (var s3 = 0; s3 < 40; s3++) { surname2 = N.surname(); if (surname2 && surname2 !== owner.surname) break; }
    var ctx = { words: words, fixed: { given: owner.given, "given's": N.possessive(owner.given), surname: owner.surname, surname2: surname2 || "Marsh", place: location.place, town: location.place } };
    PLACE_SLOTS.forEach(function (k) { if (location.features[k]) ctx.fixed[k] = location.features[k]; });
    var hasBlood = people.some(function (p) { return p.blood; });
    var patterns = trade.namePatterns.filter(function (n) {
      if (n.sizes && n.sizes.indexOf(size) === -1) return false;
      // "& Kin", "& Family", "& Children" promise a relative in the business.
      return hasBlood || !FAMILY_NAME.test(n.p);
    });
    var name = null, chosen = null;
    for (var tries2 = 0; tries2 < 60 && !name; tries2++) {
      chosen = pick(patterns);
      // A family name that starts with a particle (da Veldi, of the Grove) reads badly at the front of a company's name.
      if (/\{surname\}/.test(chosen.p) && /^[a-z]/.test(owner.surname)) continue;
      var made = fill(chosen.p, ctx).replace(/\s+/g, " ").trim();
      if (N.ok(made)) name = made;
    }
    if (!name) throw new Error("could not name a " + trade.id);

    /* What it does: one line for a small place, two for the rest. */
    var lines = shuffled(trade.does.filter(function (l) { return !usesMissingPlace(l, location); }));
    var want = size === "small" ? 1 : 2, does = [];
    for (var li = 0; li < lines.length && does.length < want; li++) {
      var filled = fill(lines[li], ctx);
      // Never the same line twice, nor one that says nearly the same thing.
      if (does.some(function (d) { return nearlySame(d, filled); })) continue;
      does.push(filled);
    }

    /* The owner's secret, want and fear; two rumours. */
    var inText = name.replace(/^The /, "the "); // mid-sentence, a leading "The" is lower case
    var self = { company: inText, place: location.place };
    function line(list) { return fill(pick(list), { words: {}, fixed: self }); }
    var staff = people.filter(function (p) { return !p.isOwner; });
    var folk = shuffled(staff.length >= 2 ? staff : people);
    var rctx = { words: {}, fixed: { company: inText, owner: owner.name, place: location.place, trade: trade.noun, person: folk[0].name, other: folk[1] ? folk[1].name : owner.name } };
    var about = shuffled(["company", "person"]);
    var rumours = about.map(function (a) {
      return fill(pick(D.RUMOURS.filter(function (r) { return r.about === a; })).text, rctx);
    });

    return {
      trade: { id: trade.id, label: trade.label, noun: trade.noun, group: trade.group, magic: !!trade.magic },
      size: size, name: name, pattern: chosen.p, does: does, location: location, people: people,
      secret: line(D.SECRETS), want: line(D.WANTS), fear: line(D.FEARS), rumours: rumours
    };
  }

  return { roll: roll, eligibleJobs: eligibleJobs, personStyles: personStyles, nearlySame: nearlySame };
})();
