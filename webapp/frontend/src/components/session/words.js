/**
 * Counts written as words, for a session's sentences (#730, lane 4): "Three
 * in, one maybe", "The four answers you already have are deleted". Here rather
 * than in the page's own `sessionText.js` because the session pieces This week
 * shares (`PreviouslyOn`) say them too.
 */

const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];

/** "four", or "12": a count written out while it is small enough to read as a word. */
export const countWord = (n) => (n >= 0 && n < WORDS.length ? WORDS[n] : String(n));

/** The same, starting a sentence. */
export const countWordCap = (n) => {
  const w = countWord(n);
  return w.charAt(0).toUpperCase() + w.slice(1);
};
