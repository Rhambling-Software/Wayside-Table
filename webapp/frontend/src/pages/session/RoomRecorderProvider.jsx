/**
 * One recorder for the whole app, above the routes (#1726): the GM can open the
 * wiki or the table while this device records, and come back to a recording
 * that never stopped. It goes when the person does: signing out, or a session
 * that expired, lets go of the microphone, and what was sent is saved.
 */

import { useEffect, useMemo } from "react";
import { useAuth } from "../../hooks/useAuth.jsx";
import { RecorderContext, RecorderStatusContext } from "./recorderContext.js";
import { useRecorderEngine } from "./useRoomRecorder.js";

export function RoomRecorderProvider({ children }) {
  const { user } = useAuth();
  const engine = useRecorderEngine();
  const { reset } = engine;
  const who = user?.id ?? null;
  useEffect(() => () => reset(), [who, reset]);

  const { sessionId, label, status, stopped, muted } = engine.view;
  const since = status === "recording" ? engine.view.since : null;
  const problem = Boolean(engine.view.problem);
  const watched = sessionId != null && engine.watched === sessionId;
  const summary = useMemo(
    () => ({ sessionId, label, status, since, watched, stopped, muted, problem }),
    [sessionId, label, status, since, watched, stopped, muted, problem],
  );

  return (
    <RecorderStatusContext.Provider value={summary}>
      <RecorderContext.Provider value={engine}>{children}</RecorderContext.Provider>
    </RecorderStatusContext.Provider>
  );
}
