/**
 * HelpPage — the two end-user guides, rendered in the app (#390).
 *
 * `docs/` is entirely developer- and operator-facing, and until now there was
 * nothing at all for the people who actually use Quest Board: a GM setting up
 * their first campaign, or a player who has just been handed an invite link.
 *
 * The guides live in `src/help/*.md` and are pulled in with Vite's `?raw`, so
 * they are plain markdown a non-programmer can edit and review, they are
 * version-controlled next to the features they describe, and they ship in the
 * bundle rather than being fetched at runtime — a help page that fails to load
 * is a poor kind of help.
 *
 * **Public routes**, deliberately. A player reads "Joining a campaign" before
 * they have an account: this is what the invite link and the login page point
 * at, and putting it behind AuthGuard would bounce exactly the reader it is
 * written for.
 *
 * The renderer is react-markdown with its own prose styling. It does not reuse
 * the wiki article's `BodyWithLinks`: that one is built around `[[wiki link]]`
 * resolution inside a campaign, needs a campaign id and an entry lookup, and
 * importing it here would pull the whole wiki page into this chunk.
 */

import { Link, useParams } from "react-router";
import ReactMarkdown from "react-markdown";
import gmGuide from "../help/running-your-first-campaign.md?raw";
import playerGuide from "../help/joining-a-campaign.md?raw";

export const GUIDES = {
  gm: { title: "Running your first campaign", body: gmGuide },
  player: { title: "Joining a campaign", body: playerGuide },
};

const components = {
  // Internal links stay in the SPA; anything else opens away from the app.
  a({ href, children }) {
    if (href?.startsWith("/")) {
      return (
        <Link to={href} className="text-indigo-500 hover:underline">
          {children}
        </Link>
      );
    }
    return (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="text-indigo-500 hover:underline"
      >
        {children}
      </a>
    );
  },
  h1: ({ children }) => (
    <h1 className="mt-2 mb-4 text-3xl font-bold text-gray-900 dark:text-white">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="mt-8 mb-2 border-b border-gray-200 dark:border-gray-800 pb-1 text-xl font-semibold text-gray-900 dark:text-white">
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 className="mt-5 mb-1.5 text-lg font-semibold text-gray-800 dark:text-gray-200">{children}</h3>
  ),
  p: ({ children }) => (
    <p className="mb-3 text-sm leading-relaxed text-gray-700 dark:text-gray-300">{children}</p>
  ),
  ul: ({ children }) => (
    <ul className="mb-3 list-disc space-y-1 pl-6 text-sm text-gray-700 dark:text-gray-300">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="mb-3 list-decimal space-y-1 pl-6 text-sm text-gray-700 dark:text-gray-300">{children}</ol>
  ),
  li: ({ children }) => <li className="leading-relaxed">{children}</li>,
  strong: ({ children }) => (
    <strong className="font-semibold text-gray-900 dark:text-white">{children}</strong>
  ),
  em: ({ children }) => <em className="italic">{children}</em>,
  hr: () => <hr className="my-6 border-gray-200 dark:border-gray-800" />,
  blockquote: ({ children }) => (
    <blockquote className="my-3 border-l-4 border-gray-300 dark:border-gray-700 pl-4 italic text-gray-600 dark:text-gray-400">
      {children}
    </blockquote>
  ),
  code: ({ children }) => (
    <code className="rounded bg-gray-100 dark:bg-gray-800 px-1.5 py-0.5 font-mono text-xs">
      {children}
    </code>
  ),
  pre: ({ children }) => (
    <pre className="mb-3 overflow-x-auto rounded-lg bg-gray-100 dark:bg-gray-900 p-3 text-xs">
      {children}
    </pre>
  ),
};

export default function HelpPage() {
  const { guide } = useParams();
  const entry = GUIDES[guide];

  return (
    <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4">
        <div className="mx-auto flex max-w-3xl items-center gap-4">
          <Link
            to="/dashboard"
            className="text-sm font-bold hover:text-indigo-500 dark:hover:text-indigo-400 transition"
          >
            Quest Board
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="text-sm text-gray-600 dark:text-gray-400">Help</span>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-8">
        {entry ? (
          <>
            <ReactMarkdown components={components}>{entry.body}</ReactMarkdown>
            <nav className="mt-10 border-t border-gray-200 dark:border-gray-800 pt-4 text-sm">
              {guide === "gm" ? (
                <Link to="/help/player" className="text-indigo-500 hover:underline">
                  Joining a campaign — the players' guide
                </Link>
              ) : (
                <Link to="/help/gm" className="text-indigo-500 hover:underline">
                  Running your first campaign — the GM's guide
                </Link>
              )}
            </nav>
          </>
        ) : (
          <>
            <h1 className="mb-4 text-3xl font-bold">Help</h1>
            <ul className="space-y-2 text-sm">
              <li>
                <Link to="/help/gm" className="text-indigo-500 hover:underline">
                  Running your first campaign
                </Link>
              </li>
              <li>
                <Link to="/help/player" className="text-indigo-500 hover:underline">
                  Joining a campaign
                </Link>
              </li>
            </ul>
          </>
        )}
      </main>
    </div>
  );
}
