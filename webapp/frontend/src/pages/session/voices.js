/**
 * Naming the voices, said one way (#1541, D392 to D396; lane 3 `voices`).
 * Pure, so the page and its tests word each thing the same.
 */

import { hms } from "../../shell/usePoll.js";

const plural = (n, one, many) => (n === 1 ? one : many);

/** "37 s", "1 m", "34 m", "1 h 18 m": how long a voice talked; seconds while it is under a minute. */
export function talkTime(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  if (total < 60) return `${total} s`;
  const minutes = Math.round(total / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h} h ${m} m` : `${m} m`;
}

/** "0:12:40": where in the recording a clip starts. */
export const clipTime = (seconds) => hms((Number(seconds) || 0) * 1000);

/** A member as the picker lists them: the GM as "Dana (GM)", a player as "Priya (Wren)". */
export function memberLabel(member) {
  const name = member.display_name || "Someone";
  if (member.role === "gm") return `${name} (GM)`;
  return member.character_name ? `${name} (${member.character_name})` : name;
}

/** The picker's options, GM first, as the drawing orders them. */
export function whoOptions(members = []) {
  const ordered = [...members].sort((a, b) => (a.role === "gm" ? -1 : 0) - (b.role === "gm" ? -1 : 0));
  return [
    { value: "", label: "Who is this?" },
    ...ordered.map((m) => ({ value: `member:${m.user_id}`, label: memberLabel(m) })),
    { value: "guest", label: "A guest" },
    { value: "several", label: "More than one person" },
    { value: "noise", label: "Not a voice" },
  ];
}

/** An assignment (or none) as the picker's value. */
export function toValue(v) {
  if (!v?.assignment) return "";
  return v.assignment === "member" ? `member:${v.user_id}` : v.assignment;
}

/** …and back: `{assignment, user_id}`. */
export function fromValue(value) {
  if (!value) return { assignment: null, user_id: null };
  if (value.startsWith("member:")) return { assignment: "member", user_id: value.slice(7) };
  return { assignment: value, user_id: null };
}

/**
 * "Voice 4 is Tomás too. Their lines are joined.": for a voice named as a
 * member an earlier voice already is. Null for the first, and for anyone else.
 */
export function joinedNote(voice, voices, members) {
  if (voice.assignment !== "member" || !voice.user_id) return null;
  const earlier = voices.find((v) => v.number < voice.number && v.assignment === "member" && v.user_id === voice.user_id);
  if (!earlier) return null;
  const who = members.find((m) => m.user_id === voice.user_id)?.display_name ?? "the same person";
  return `Voice ${earlier.number} is ${who} too. Their lines are joined.`;
}

/** "You name its lines in the transcript. Lines you don’t name stay “Voice 6”." */
export const severalHint = (n) => `You name its lines in the transcript. Lines you don’t name stay “Voice ${n}”.`;

/** "{n} of {m} named". */
export const namedCount = (voices) => `${voices.filter((v) => v.assignment).length} of ${voices.length} named`;

/** "Voice 6", "Voice 2 and Voice 6", "Voice 2, Voice 3 and Voice 6". */
function voiceList(numbers) {
  const names = numbers.map((n) => `Voice ${n}`);
  return names.length < 2 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** What "Write the summary" asks when some voices are not named; null when they all are. */
export function unnamedQuestion(voices) {
  const open = voices.filter((v) => !v.assignment).map((v) => v.number);
  if (!open.length) return null;
  const its = open.length === 1 ? "its" : "their";
  const ones = open.length === 1 ? "it" : "them";
  return {
    title: `Write the summary with ${open.length} ${plural(open.length, "voice", "voices")} unnamed?`,
    body:
      open.length === 1
        ? `Wayside Table summarizes ${voiceList(open)}’s lines as “someone”. You can name ${ones} later and write the summary again.`
        : `Wayside Table summarizes ${voiceList(open)} as “someone”. You can name ${ones} later and write the summary again.`,
    its,
  };
}

/** The body of PUT and POST write-summary. */
export const payload = (voices) =>
  voices.map((v) => ({ number: v.number, assignment: v.assignment ?? null, user_id: v.assignment === "member" ? v.user_id : null }));
