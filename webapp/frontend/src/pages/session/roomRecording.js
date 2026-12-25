/**
 * Recording the room, said one way (#1541, D392 to D396; the drawings'
 * `micPanel` and `filePanel`). Pure, so the words and the rules about files
 * and levels are tested without a browser.
 */

import { hms } from "../../shell/usePoll.js";
import { isElsewhere } from "./recordingMark.js";

const plural = (n, one, many) => (n === 1 ? one : many);

/** The files the server can use (a .mp3, .m4a, .wav or .opus file, and the other audio containers it reads). */
export const ACCEPT = ".mp3,.m4a,.wav,.opus,.ogg,.webm,.flac";
const EXTENSIONS = new Set(ACCEPT.split(",").map((e) => e.slice(1)));

/** The drawn refusal, for a file that is not audio. */
export const wrongFile = (name) => ({
  title: "Wayside Table can’t use this file",
  text: `${name} isn’t audio. Choose an .mp3, .m4a, .wav or .opus file.`,
});

export const extensionOf = (name) => {
  const m = /\.([A-Za-z0-9]+)$/.exec(String(name ?? ""));
  return m ? m[1].toLowerCase() : "";
};

/** Checked before anything is sent. */
export const isAudioFile = (file) => EXTENSIONS.has(extensionOf(file?.name));

const BY_EXTENSION = {
  mp3: "audio/mpeg",
  m4a: "audio/mp4",
  wav: "audio/wav",
  opus: "audio/opus",
  ogg: "audio/ogg",
  webm: "audio/webm",
  flac: "audio/flac",
};

/** A file's type: the browser's when it has one, else from its extension. */
export const contentTypeOf = (file) => file?.type || BY_EXTENSION[extensionOf(file?.name)] || "application/octet-stream";

/** The first of the recorder's formats this browser can make: webm/opus, then mp4 (Safari). */
export function pickMimeType(Recorder = globalThis.MediaRecorder) {
  if (!Recorder) return null;
  const supported = (t) => (typeof Recorder.isTypeSupported === "function" ? Recorder.isTypeSupported(t) : false);
  for (const t of ["audio/webm;codecs=opus", "audio/mp4"]) if (supported(t)) return t;
  return null;
}

/** "audio/webm;codecs=opus" → "audio/webm". */
export const baseType = (mime) => String(mime ?? "").split(";")[0].trim();

/** "212 MB": whole megabytes, never "0 MB" for something that has started. */
export const megabytes = (bytes) => `${Math.max(bytes > 0 ? 1 : 0, Math.round(bytes / 1048576))} MB`;

/** "less than 1 minute", "1 minute", "3 minutes". */
export function minutesWords(seconds) {
  const m = Math.ceil(Math.max(0, seconds) / 60);
  if (m < 1) return "less than 1 minute";
  return `${m} ${plural(m, "minute", "minutes")}`;
}

/** "12 seconds", "1 minute", "3 minutes": seconds while under a minute, then minutes rounded up. */
export function leftWords(seconds) {
  const s = Math.max(0, Math.ceil(seconds));
  if (s < 60) return `${s} ${plural(s, "second", "seconds")}`;
  return minutesWords(s);
}

/** "212 of 480 MB · about 3 minutes left" (the drawing's upload line). */
export function uploadLine(sent, total, bytesPerSecond) {
  const of = `${Math.round(sent / 1048576)} of ${megabytes(total)}`;
  if (!(bytesPerSecond > 0) || sent <= 0) return of;
  const left = (total - sent) / bytesPerSecond;
  return `${of} · ${left < 60 ? `${leftWords(left)} left` : `about ${minutesWords(left)} left`}`;
}

/** The microphone's level as 0 to 12 bars, from a root-mean-square of 0 to 1 (a log scale, as a meter is). */
export function levelBars(rms) {
  if (!(rms > 0.0005)) return 0;
  const db = 20 * Math.log10(rms); // -66 dB .. 0
  return Math.max(0, Math.min(12, Math.round(((db + 60) / 60) * 12)));
}

/** Bars at or below this are "very quiet"; said after this long (the drawing: about 20 seconds). */
export const QUIET_BARS = 2;
export const QUIET_AFTER_MS = 20_000;

/** "1:12:40" for a part's end on the recording's clock. */
export const stoppedAt = (seconds) => hms(Math.max(0, seconds) * 1000);

/** "Sent to Wayside Table up to 1:42:10." */
export const sentLine = (seconds) => `Sent to Wayside Table up to ${stoppedAt(seconds)}.`;

/** "Sent up to 1:31:02. 11 minutes are waiting on this device." */
export function waitingLine(sentSeconds, elapsedSeconds) {
  const wait = Math.max(0, elapsedSeconds - sentSeconds);
  const under = wait < 60;
  const n = under ? Math.max(1, Math.round(wait)) : Math.round(wait / 60);
  const unit = under ? plural(n, "second is", "seconds are") : plural(n, "minute is", "minutes are");
  return `Sent up to ${stoppedAt(sentSeconds)}. ${n} ${unit} waiting on this device.`;
}

/** The backoff between tries when the server can't be reached: 1 s, 2 s, 4 s, up to 15 s. */
export const backoff = (attempt) => Math.min(15_000, 1000 * 2 ** Math.max(0, attempt));

/** A failure worth waiting out (no answer, or the server was busy), as against a refusal worth reading. */
export const transient = (e) => e?.status == null || e.status >= 500 || e.status === 429 || e.status === 408;

/** The bytes the server says it has, from a 409's `part`. */
export const serverBytes = (e) => {
  const n = e?.body?.part?.bytes_received;
  return Number.isFinite(n) ? n : null;
};

/** What a device lost when another one took the recording over (#1728). */
export function takenOverText(savedSeconds, lostSeconds) {
  const saved = `Everything up to ${stoppedAt(savedSeconds)} is saved.`;
  if (lostSeconds < 1) return saved;
  const one = Math.ceil(lostSeconds) === 1 || (lostSeconds >= 60 && Math.ceil(lostSeconds / 60) === 1);
  return `${saved} The last ${leftWords(lostSeconds)} ${one ? "wasn’t" : "weren’t"} sent.`;
}

/**
 * The recording this page isn't making: the last part, while the recording is not finished. `holder` is
 * `recordingMark.js`'s: `elsewhere` when it is running in another tab or on another device, `here` when it
 * was this browser's.
 */
export function leftOpen(room, session, holder = null) {
  if (!room || session?.recording_source === "room") return null;
  const parts = room.parts ?? [];
  if (!parts.length) return null;
  const last = parts[parts.length - 1];
  return {
    last,
    open: room.open_seq != null && last.seq === room.open_seq,
    seconds: room.total_seconds ?? 0,
    elsewhere: isElsewhere(holder) ? holder : null,
    here: holder === "here",
  };
}
