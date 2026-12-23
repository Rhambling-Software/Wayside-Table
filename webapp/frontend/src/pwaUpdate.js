/**
 * A new version that is ready, but not needed yet (D13, EX-054, lane 10 PR
 * 7b, #736).
 *
 * This is the *quiet* half of "the app changed under you" — `newVersion.js`
 * has the other half, the loud one, for a chunk that is already 404ing
 * mid-visit. The two do not overlap: `vite.config.js`'s `registerType` moved
 * from `"autoUpdate"` to `"prompt"` in the same commit as this file, so the
 * waiting worker no longer activates, precache-swaps and reloads by itself —
 * it sits waiting until `reload()` here is called. `#108`'s original worry
 * (a route-split chunk going missing mid-visit) is the case `newVersion.js`
 * already guards with its own reload-once-on-404, which does not depend on
 * which `registerType` the service worker uses; the risk `autoUpdate` was
 * chosen to avoid is therefore covered either way, and `prompt` is what lets
 * this notice exist instead of the update happening silently underneath
 * whoever is mid-form.
 *
 * `virtual:pwa-register/react` is injected by the `VitePWA` plugin at build
 * (and dev-server) time; there is nothing to install, and nothing here runs
 * under `npm test`'s plain jsdom environment, which is why `useAppUpdate` is
 * called from exactly one place (`shell/StatusBanners.jsx`) and that
 * component's own test stubs this module rather than exercising the real
 * hook.
 */

import { useCallback, useRef, useState } from "react";
import { useRegisterSW } from "virtual:pwa-register/react";

/**
 * `{ ready, reload }` — `ready` is true once a new build is waiting, or once
 * another tab has switched to it.
 *
 * One worker serves every tab, so when one tab takes the new version the
 * others change hands too. Left alone, the plugin reloads them all there and
 * then, whatever is being typed in them (#1755). `onNeedReload` takes that
 * over: only the tab that asked reloads at once, and the others go on waiting
 * for their own safe moment. Nothing is waiting for them to activate by then,
 * so their `reload()` is a plain reload.
 */
export function useAppUpdate() {
  const asked = useRef(false);
  const [replaced, setReplaced] = useState(false);
  const onNeedReload = useCallback(() => {
    if (asked.current) window.location.reload();
    else setReplaced(true);
  }, []);
  const { needRefresh: [needRefresh], updateServiceWorker } = useRegisterSW({ onNeedReload });
  const reload = () => {
    asked.current = true;
    if (replaced) window.location.reload();
    else updateServiceWorker(true);
  };
  return { ready: needRefresh || replaced, reload };
}
