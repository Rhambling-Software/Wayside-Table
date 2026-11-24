// Strips pf2e character actors from a COPY of a Foundry pack down to structure.
// Contract: docs/design/foundry-sheets.md, "Fixtures from the iconics".
//
// usage (inside the Foundry container, on a copy of the pack with LOCK removed):
//   node foundry_strip_actor.mjs <pack copy dir> <actor id> [<actor id> ...] > out.json
//
// An ALLOWLIST, not a denylist: a key that is not named here is dropped, so no
// description, rules array, publication block or any text Paizo wrote can reach
// a committed fixture. Names, ids, slugs, numbers and types are kept.
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { ClassicLevel } = require(process.env.CLASSIC_LEVEL ?? "/home/node/resources/app/node_modules/classic-level");

const pick = (obj, paths) => {
  const out = {};
  for (const path of paths) {
    const keys = path.split(".");
    let src = obj;
    for (const k of keys) src = src == null ? undefined : src[k];
    if (src === undefined) continue;
    let dst = out;
    keys.forEach((k, i) => {
      if (i === keys.length - 1) dst[k] = src;
      else dst = dst[k] ??= {};
    });
  }
  return out;
};

const ACTOR = [
  "name", "type", "system.details.level.value", "system.details.keyability.value",
  "system.build.attributes.manual", "system.build.attributes.boosts", "system.skills",
  "system.resources", "system.attributes.hp.value", "system.attributes.hp.temp",
  "system.details.languages.value",
];
const ITEM = [
  "name", "type", "_stats.compendiumSource", "system.slug", "system.level.value",
  "system.category", "system.location", "system.quantity", "system.equipped",
  "system.containerId", "system.traits.value", "system.slots", "system.prepared",
  "system.tradition", "system.ability", "system.proficiency", "system.proficient",
  "system.uses", "system.hp", "system.speed", "system.size", "system.boosts",
  "system.keyAbility", "system.acBonus", "system.baseItem", "system.runes",
  "system.price", "flags.pf2e.grantedBy", "flags.core.sourceId",
];

const [dir, ...ids] = process.argv.slice(2);
const db = new ClassicLevel(dir, { valueEncoding: "json" });
await db.open();
const out = {};
for (const id of ids) {
  const actor = await db.get(`!actors!${id}`);
  const stripped = pick(actor, ACTOR);
  stripped._id = id;
  stripped.items = [];
  for await (const [, item] of db.iterator({ gte: `!actors.items!${id}.`, lt: `!actors.items!${id}/` })) {
    const it = pick(item, ITEM);
    it._id = item._id;
    stripped.items.push(it);
  }
  stripped.items.sort((a, b) => (a._id < b._id ? -1 : 1));
  out[id] = stripped;
}
await db.close();
process.stdout.write(JSON.stringify(out));
