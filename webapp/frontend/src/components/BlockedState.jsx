/**
 * BlockedState — the whole page, when the page is not for you (#382).
 *
 * Four wiki surfaces and Prep ended a non-GM's navigation with one grey line
 * — "GM access only." — and nothing else on the screen: no explanation of
 * what the page is, and nowhere to go except the browser's back button. That
 * is the shape a shared link takes when a GM pastes it into the party chat,
 * so it is a page players reach by *following an invitation*, not by
 * wandering.
 *
 * CampaignHighlights already had the right idea (a "Back to dashboard" link on
 * its blocked state); this is that pattern, once, with somewhere useful to go
 * from each of them.
 *
 * `message` says what the restriction is, in a sentence rather than a label.
 * `detail` is the optional "and here is what to do instead". `links` is where
 * to go — deepest-first, so the first one is usually the campaign this page
 * belongs to rather than the dashboard.
 */

import { Link } from "react-router";

export default function BlockedState({ message, detail = null, links = [] }) {
  return (
    <div
      role="status"
      className="flex flex-1 flex-col items-center justify-center gap-4 px-6 py-16 text-center"
    >
      <div className="max-w-md space-y-1">
        <p className="text-gray-700 dark:text-gray-300">{message}</p>
        {detail && (
          <p className="text-sm text-gray-500 dark:text-gray-500">{detail}</p>
        )}
      </div>
      {links.length > 0 && (
        <nav className="flex flex-wrap items-center justify-center gap-4">
          {links.map(({ to, label }) => (
            <Link
              key={to}
              to={to}
              className="text-sm text-indigo-400 transition hover:text-indigo-300 hover:underline"
            >
              {label}
            </Link>
          ))}
        </nav>
      )}
    </div>
  );
}
