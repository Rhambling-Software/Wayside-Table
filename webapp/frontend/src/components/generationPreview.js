/**
 * generationPreviewText — render a Prep generation `output` into a
 * compact plain-text preview for the Session Reference Shelf (#240).
 *
 * The shelf stores each generation's raw `output` in its snapshot, but every
 * tool has its own output shape (see workbenchTools.jsx). This maps the known
 * shapes to readable text (bulleted lists, newline-separated), and falls back
 * to the first list / any string fields for shapes it doesn't recognise — so a
 * new tool still shows *something* rather than a blank card. Keep the known
 * shapes in sync when a tool's output changes.
 */

function formatPrep(o) {
  const parts = [];
  if (o.strong_start) parts.push(o.strong_start);
  if (o.scenes?.length) {
    parts.push(`Scenes:\n${o.scenes.map((s, i) => `${i + 1}. ${s}`).join("\n")}`);
  }
  if (o.secrets_and_clues?.length) {
    parts.push(`Secrets & clues:\n${o.secrets_and_clues.map((s) => `• ${s}`).join("\n")}`);
  }
  if (o.npcs?.length) {
    parts.push(
      `NPCs:\n${o.npcs.map((n) => `• ${n.name}${n.note ? `: ${n.note}` : ""}`).join("\n")}`,
    );
  }
  if (o.loose_ends?.length) {
    parts.push(`Loose ends:\n${o.loose_ends.map((s) => `• ${s}`).join("\n")}`);
  }
  return parts.join("\n\n");
}

function bullet(x) {
  if (typeof x === "string") return `• ${x}`;
  return `• ${x?.text || x?.title || x?.name || ""}`;
}

/**
 * npcGlance — a structured "glance face" for an instant-NPC generation output:
 * a one-line lead (the want, else occupation), up to three quick facts, and a
 * voice/mannerism cue. Returns null for any other shape, so the caller falls
 * back to a clamped text gist. `secret` is returned separately so callers can
 * hold it back until the card is expanded.
 */
export function npcGlance(output) {
  const o = output && typeof output === "object" ? output : {};
  if (!o.name) return null;
  if (!(o.want || o.occupation || o.voice_cue || o.secret || o.pronouns)) return null;

  const lead = o.want ? `Wants ${o.want}` : o.occupation || null;
  const facts = [];
  if (o.occupation && o.occupation !== lead) facts.push(o.occupation);
  if (o.pronouns) facts.push(o.pronouns);

  return {
    lead,
    facts: facts.slice(0, 3),
    cue: o.voice_cue || null,
    secret: o.secret || null,
  };
}

export function generationPreviewText(output) {
  const o = output && typeof output === "object" ? output : {};

  // description / read-aloud
  if (o.one_liner || o.paragraph) {
    return [o.one_liner, o.paragraph].filter(Boolean).join("\n\n");
  }

  // rumor mill — list of rumors, each with a truth tag
  if (Array.isArray(o.rumors)) {
    return o.rumors
      .map((r) => `• ${r.text}${r.truth ? ` (${r.truth})` : ""}`)
      .join("\n");
  }

  // random table — roll → result rows
  if (Array.isArray(o.entries)) {
    return o.entries.map((e) => `${e.roll}. ${e.text}`).join("\n");
  }

  // loot parcel — optional flavor line, then items
  if (Array.isArray(o.items)) {
    const lines = o.items.map((it) => {
      const qty = it.qty ? ` ×${it.qty}` : "";
      const value = it.est_value
        ? ` — ${it.est_value} ${it.currency || ""}`.trimEnd()
        : "";
      return `• ${it.name}${qty}${value}`;
    });
    return [o.flavor, ...lines].filter(Boolean).join("\n");
  }

  // NPC voice cues — list of strings
  if (Array.isArray(o.cues)) {
    return o.cues.map((c) => `• ${c}`).join("\n");
  }

  // session prep sheet
  if (o.strong_start || o.scenes || o.secrets_and_clues || o.npcs || o.loose_ends) {
    return formatPrep(o);
  }

  // instant NPC — a single NPC object
  if (o.name && (o.occupation || o.want || o.secret || o.voice_cue || o.pronouns)) {
    return [
      o.pronouns,
      o.occupation && `Occupation: ${o.occupation}`,
      o.want && `Wants: ${o.want}`,
      o.secret && `Secret: ${o.secret}`,
      o.look && `Looks: ${o.look}`,
      o.voice_cue && `Voice: ${o.voice_cue}`,
    ]
      .filter(Boolean)
      .join("\n");
  }

  // read-aloud flavor-only
  if (o.flavor) return o.flavor;

  // generic fallback: the first list-shaped field, then any string fields
  for (const v of Object.values(o)) {
    if (Array.isArray(v) && v.length) {
      return v.map(bullet).filter((l) => l !== "• ").join("\n");
    }
  }
  return Object.values(o)
    .filter((v) => typeof v === "string" && v.trim())
    .join("\n\n");
}
