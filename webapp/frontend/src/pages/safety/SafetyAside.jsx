/**
 * This week's Table rules & safety card (IS-205; `lane2.html`'s aside; lane 7,
 * #733).
 *
 * "Anything you raise here is anonymous — no name is stored, ever" stays on a
 * page opened every week because it is D20's own exception: it is the reason
 * somebody presses the button, not a description of where a setting lives.
 *
 * The flag from here is about no session in particular (T2(a)).
 */

import { Icon } from "../../ui/index.js";
import { TABLE_RULES } from "../../vocabulary.js";
import { FlagConcern } from "./FlagConcern.jsx";

export function SafetyAside({ campaignId, gmNames }) {
  return (
    <div className="qb-safety-aside">
      <span className="label">
        <Icon name="safety" /> {TABLE_RULES}
      </span>
      <p className="faint qb-safety-aside__say">
        Lines and veils this table has agreed. Anything you raise here is anonymous: Wayside Table never stores a name.
      </p>
      <FlagConcern campaignId={campaignId} gmNames={gmNames} size="sm" block />
    </div>
  );
}
