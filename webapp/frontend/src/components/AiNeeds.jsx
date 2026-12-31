/**
 * Why the AI features on this page are greyed out (`useCampaignAi`), with the
 * add-on's link to what can be done about it. Always shown, because a phone has
 * no tooltips, and once on a page however many features it has.
 */

import { Link } from "react-router";
import { Icon } from "../ui/index.js";
import "./AiNeeds.css";
import { reasonText } from "../hooks/useCampaignAi.js";
import { isPath } from "./AddonNotices.jsx";

export default function AiNeeds({ reason, className = "" }) {
  if (!reason) return null;
  return (
    <p className={`form__hint ai-needs ${className}`.trim()}>
      <Icon name="warning" /> {reasonText(reason)}
      {reason.action && isPath(reason.action.href) && (
        <>
          {" "}
          <Link className="linkish" to={reason.action.href}>
            {reason.action.label}
          </Link>
        </>
      )}
    </p>
  );
}
