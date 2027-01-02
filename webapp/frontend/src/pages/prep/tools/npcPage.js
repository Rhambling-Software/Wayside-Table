/**
 * A drawn NPC as a wiki page's fields (#1121): pronouns and occupation where
 * the page keeps them, the rest under the headings the NPC template uses, and
 * the secret inside the GM block so the table never reads it.
 *
 * Every field is model output, so each is made one plain line before it goes
 * in. The parser reads a fence as a line that is `:::` after spaces or tabs,
 * with anything after it (`wiki_text.py:111` MARKER, mirrored by
 * `wiki/wikiText.js`), on text whose CR and CRLF are already newlines. A field
 * on one line cannot start a second line of its own, and one that begins with
 * `:::` is written `\:::`, the page's own way to say a literal `:::`. A leading
 * `#` is dropped so a field cannot become a heading.
 */

/** One line that is no fence and no heading. */
export function oneLine(value, { alone = true } = {}) {
  let line = String(value ?? "")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^#+\s*/, "");
  // A quotation mark before it makes no difference: `> :::` is one too.
  if (alone) line = line.replace(/^((?:[ \t]*>)*[ \t]*):::/, "$1\\:::");
  return line;
}

export function npcPage(n) {
  // After "Voice: " it is not at the start of a line, so it needs no escape.
  const voice = oneLine(n.voice_cue, { alone: false });
  const look = oneLine(n.look);
  const want = oneLine(n.want);
  const secret = oneLine(n.secret);
  const sections = [
    look && `## Appearance\n\n${look}`,
    voice && `## Personality\n\nVoice: ${voice}`,
    want && `## Wants\n\n${want}`,
    secret && `:::gm\n## Secrets\n\n${secret}\n\n:::`,
  ].filter(Boolean);
  const fields = { body: sections.join("\n\n") };
  const pronouns = oneLine(n.pronouns);
  const occupation = oneLine(n.occupation);
  if (pronouns) fields.pronouns = pronouns;
  if (occupation) fields.sidebar_fields = [{ label: "Occupation", value: occupation }];
  return fields;
}
