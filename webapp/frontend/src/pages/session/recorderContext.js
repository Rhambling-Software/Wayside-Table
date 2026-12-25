/**
 * This device's recorder, for whoever needs to know about it (#1726).
 *
 * Two contexts, because the recorder's own reading changes four times a second
 * (the level meter): the panel reads that one, and everything else (the bar at
 * the top of the app, Table mode, signing out) reads the few facts that change
 * when something happens.
 */

import { createContext, useContext } from "react";

/** The recorder itself (`useRecorderEngine`), or null with no provider above. */
export const RecorderContext = createContext(null);

const NOTHING = {
  sessionId: null,
  label: null,
  status: "idle",
  since: null,
  watched: false,
  stopped: false,
  muted: false,
  problem: false,
};

export const RecorderStatusContext = createContext(NOTHING);

/**
 * `{ sessionId, label, status, since, watched, stopped, muted, problem }`: what this
 * device's recorder is doing. `watched` is whether its panel is on screen.
 */
export const useRecorderStatus = () => useContext(RecorderStatusContext);

/** Still taking or sending audio: signing out now would lose the end of it. */
export const holdsAudio = (recorder) =>
  recorder.status === "starting" ||
  recorder.status === "recording" ||
  // An end Wayside Table refused can't be waited for, so it holds nobody here.
  (recorder.status === "stopping" && !recorder.problem);
