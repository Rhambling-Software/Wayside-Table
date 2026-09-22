/**
 * Target — a target is rendered only when it can work (D36).
 *
 * A "Send to Discord" or "Send to Foundry" control appears only when the
 * campaign has somewhere for it to go. Not greyed, not tooltipped: absent.
 * `otherwise` is for the rare case where the page should say so instead.
 *
 *   <Target can={campaign.discordChannel}>
 *     <Button>Post to Discord</Button>
 *   </Target>
 */

export function Target({ can, children, otherwise = null }) {
  return can ? children : otherwise;
}
