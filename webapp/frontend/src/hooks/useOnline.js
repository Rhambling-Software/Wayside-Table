/**
 * useOnline — `navigator.onLine`, kept live (EX-053, lane 10 PR 7b, #736).
 *
 * `online`/`offline` fire on the same signal the browser already tracks for
 * the network stack, so this is cheap and needs no polling. It is not proof a
 * request will succeed — a captive portal or a dead upstream still reports
 * `online` — but a false "online" fails the same way an ordinary fetch does
 * (the app's normal error states), while a false "offline" would hide a
 * working app behind a banner, which is the worse of the two to get wrong.
 */

import { useEffect, useState } from "react";

export function useOnline(win = window) {
  const [online, setOnline] = useState(() => win.navigator.onLine);

  useEffect(() => {
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    win.addEventListener("online", onOnline);
    win.addEventListener("offline", onOffline);
    return () => {
      win.removeEventListener("online", onOnline);
      win.removeEventListener("offline", onOffline);
    };
  }, [win]);

  return online;
}
