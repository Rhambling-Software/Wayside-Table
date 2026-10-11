/**
 * A drawn NPC as a wiki page's fields (#1121): pronouns and occupation where
 * the page keeps them, the rest under the headings the NPC template uses, and
 * the secret inside the GM block so the table never reads it.
 */

export function npcPage(n) {
  const sections = [
    n.voice_cue && `## Personality\n\nVoice: ${n.voice_cue}`,
    n.want && `## Wants\n\n${n.want}`,
    n.secret && `:::gm\n## Secrets\n\n${n.secret}\n\n:::`,
  ].filter(Boolean);
  const fields = { body: sections.join("\n\n") };
  if (n.pronouns) fields.pronouns = n.pronouns;
  if (n.occupation) fields.sidebar_fields = [{ label: "Occupation", value: n.occupation }];
  return fields;
}
