/**
 * StatusBanners — the installed app's two standing notices (EX-053, EX-054,
 * D13, lane 10 PR 7b, #736): offline, and a new version waiting.
 *
 * Both are facts about the *app*, not about any one page, so they are drawn
 * once in the frame rather than by each page that might care. Offline is an
 * `alert` (WCAG expects a lost connection to interrupt); the update notice is
 * `quiet` — nothing is broken, nothing must happen now, so it waits to be
 * dismissed with **Reload** rather than announcing itself.
 *
 * `useAppUpdate` is the only caller of `pwaUpdate.js`'s real hook, which needs
 * the `VitePWA` plugin's virtual module and so cannot run under `npm test`'s
 * plain jsdom environment — this component's own test replaces it with
 * `vi.mock`, exercising the presentation the two states draw rather than the
 * service-worker plumbing underneath it.
 */

import { Banner, Button } from "../ui/index.js";
import { useOnline } from "../hooks/useOnline.js";
import { useAppUpdate } from "../pwaUpdate.js";

export function StatusBanners({ className }) {
  const online = useOnline();
  const { ready, reload } = useAppUpdate();

  if (online && !ready) return null;

  return (
    <div className={className}>
      {!online && (
        <Banner kind="warn" title="You are offline">
          Nothing here can load or be saved until you&rsquo;re back. What you see is
          what was already on screen.
        </Banner>
      )}
      {ready && (
        <Banner
          kind="quiet"
          title="Quest Board has been updated"
          actions={
            <Button size="sm" onClick={reload}>
              Reload
            </Button>
          }
        >
          Reload to use the new version. Nothing you have typed is lost.
        </Banner>
      )}
    </div>
  );
}
