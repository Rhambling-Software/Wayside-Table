/**
 * StatusBanners — the installed app's two standing notices (EX-053, EX-054,
 * D13, lane 10 PR 7b, #736): offline, and a new version waiting. A read-only
 * campaign's reason is drawn with them (#1143), above every page of it.
 *
 * The first two are facts about the *app*, not about any one page, so they are drawn
 * once in the frame rather than by each page that might care. Offline is an
 * `alert` (WCAG expects a lost connection to interrupt). A waiting version
 * applies itself at a safe moment (`autoUpdate.js`); only if none comes does a
 * `quiet` banner offer **Reload**.
 *
 * `useAppUpdate` is the only caller of `pwaUpdate.js`'s real hook, which needs
 * the `VitePWA` plugin's virtual module and so cannot run under `npm test`'s
 * plain jsdom environment — this component's own test replaces it with
 * `vi.mock`, exercising the presentation the two states draw rather than the
 * service-worker plumbing underneath it.
 */

import { useEffect, useState } from "react";
import { Banner, Button } from "../ui/index.js";
import AddonNotices from "../components/AddonNotices.jsx";
import { useOnline } from "../hooks/useOnline.js";
import { useAppUpdate } from "../pwaUpdate.js";
import { hasTypedText, hasUnsavedWork } from "../hooks/unsavedWork.js";
import { clearUpdatedFlag, peekUpdatedFlag, useAutoUpdate } from "./autoUpdate.js";

/** UP4: how long "Wayside Table was updated." stays after an automatic update. */
export const UPDATED_NOTICE_MS = 5000;

/**
 * Read once on load, cleared in an effect (not in the initialiser, which
 * StrictMode runs twice).
 */
function useJustUpdated() {
  const [shown, setShown] = useState(peekUpdatedFlag);
  useEffect(() => {
    if (!shown) return undefined;
    clearUpdatedFlag();
    const t = setTimeout(() => setShown(false), UPDATED_NOTICE_MS);
    return () => clearTimeout(t);
  }, [shown]);
  return shown;
}

export function StatusBanners({ className, pathname, liveSessionId, readOnlyReason, notices = [] }) {
  const online = useOnline();
  const { ready, reload } = useAppUpdate();
  const { showBanner } = useAutoUpdate({ ready, apply: reload, pathname, liveSessionId });
  const justUpdated = useJustUpdated();

  if (online && !showBanner && !justUpdated && !readOnlyReason && !notices.length) return null;

  return (
    <div className={className}>
      {!online && (
        <Banner kind="warn" title="You’re offline">
          Wayside Table can’t load or save anything until you’re back online. What you see was already on
          screen.
        </Banner>
      )}
      {/* An add-on's own words for this person say more than the reason does. */}
      {readOnlyReason && !notices.length && (
        <Banner kind="quiet" icon="lock" title={readOnlyReason} />
      )}
      <AddonNotices notices={notices} />
      {justUpdated && <Banner kind="quiet" title="Wayside Table was updated" />}
      {showBanner && (
        <Banner
          kind="quiet"
          title="Wayside Table has been updated"
          actions={
            <Button size="sm" onClick={reload}>
              Reload the page
            </Button>
          }
        >
          {hasUnsavedWork() || hasTypedText()
            ? "Save what you’re writing, then reload to use the new version."
            : "Reload to use the new version."}
        </Banner>
      )}
    </div>
  );
}
