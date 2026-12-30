/** The lines an add-on shows on one of the app's pages (`useAddonNotices`). */

import { Link } from "react-router";
import { Banner } from "../ui/index.js";

/** Only a page of this server. The server checks it too. */
export const isPath = (href) => /^\/(?![/\\])[^\s\\]*$/.test(href ?? "");

export default function AddonNotices({ notices }) {
  return notices.map(({ kind, title, text, action }) =>
    kind === "hint" ? (
      <p key={title} className="form__hint">
        {title}
        {text && ` ${text}`}
      </p>
    ) : (
      <Banner
        key={title}
        kind={kind}
        title={title}
        actions={
          action && isPath(action.href) ? (
            <Link className="btn btn--sm btn--primary" to={action.href}>
              {action.label}
            </Link>
          ) : undefined
        }
      >
        {text}
      </Banner>
    ),
  );
}
