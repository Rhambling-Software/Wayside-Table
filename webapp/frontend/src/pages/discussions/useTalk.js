/**
 * The reads lane 7's pages share: a list of threads, the campaign's roster
 * for the audience picker, and reading again when the reader comes back.
 *
 * **Live enough, with no socket** (survey §4). A board is a forum, not a chat
 * (D59): it is read on arrival and again whenever the tab regains focus or
 * becomes visible, and a reply by somebody else reaches the bell within the
 * frame's minute. Two people replying at once each see the other's on focus.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { fetchMembers } from "../../api/campaigns.js";
import { fetchTalkCounts, fetchThreads } from "../../api/discussions.js";
import { rosterFromMembers } from "./talk.js";

/** Call `refresh` when the window regains focus or the tab becomes visible. */
export function useFocusRefresh(refresh) {
  const ref = useRef(refresh);
  // In the commit, not after it (#1036). A passive effect runs a moment after
  // the page is drawn, and for that moment the ref still held the callback from
  // the render before: Thread's says "only once the thread has loaded", so a
  // focus arriving just as it loaded was dropped.
  useLayoutEffect(() => {
    ref.current = refresh;
  });
  useEffect(() => {
    const again = () => {
      if (document.visibilityState === "visible") ref.current?.();
    };
    window.addEventListener("focus", again);
    document.addEventListener("visibilitychange", again);
    return () => {
      window.removeEventListener("focus", again);
      document.removeEventListener("visibilitychange", again);
    };
  }, []);
}

/**
 * The threads for `filters`, newest activity first, with "Show older" by the
 * server's cursor. The last good answer stays on screen while a new one is
 * asked for, so a refresh on focus never blanks the list under the reader.
 *
 * `status`: "loading" (nothing yet), "ready", or "failed" (nothing to show,
 * and the read failed). A refresh that fails over a list already drawn keeps
 * the list and says nothing: the next focus tries again.
 */
export function useThreads(campaignId, filters) {
  const key = JSON.stringify([campaignId, filters]);
  const [state, setState] = useState({ key: null, threads: [], next: null, failed: false });
  const [more, setMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const seq = useRef(0);

  const load = useCallback(() => {
    const [cid, f] = JSON.parse(key);
    if (!cid) return undefined;
    const id = ++seq.current;
    const ctrl = new AbortController();
    fetchThreads(cid, f, { signal: ctrl.signal })
      .then((d) => {
        if (id !== seq.current) return;
        setState({ key, threads: d?.threads ?? [], next: d?.next_cursor ?? null, failed: false });
      })
      .catch((e) => {
        if (id !== seq.current || e?.name === "AbortError") return;
        setState((prev) => (prev.key === key ? prev : { key, threads: [], next: null, failed: true }));
      });
    return () => ctrl.abort();
  }, [key]);

  useEffect(() => load(), [load]);
  useFocusRefresh(load);

  const loadMore = useCallback(async () => {
    const [cid, f] = JSON.parse(key);
    if (!state.next || state.key !== key) return;
    setMore(true);
    setMoreFailed(false);
    try {
      const d = await fetchThreads(cid, { ...f, cursor: state.next });
      setState((prev) =>
        prev.key === key
          ? { ...prev, threads: [...prev.threads, ...(d?.threads ?? [])], next: d?.next_cursor ?? null }
          : prev,
      );
    } catch {
      setMoreFailed(true);
    } finally {
      setMore(false);
    }
  }, [key, state.next, state.key]);

  const current = state.key === key;
  return {
    threads: current ? state.threads : [],
    next: current ? state.next : null,
    status: !current ? "loading" : state.failed ? "failed" : "ready",
    retry: load,
    loadMore,
    loadingMore: more,
    moreFailed,
  };
}

/**
 * Who can be chosen in the picker, and who the GMs are: the campaign's
 * members, read once per campaign (the shared client de-dupes it with the
 * frame's and the session page's reads). Null until it answers; an empty
 * roster if it fails, so the picker still offers the kinds that name nobody.
 */
export function useRoster(campaignId, me) {
  const [state, setState] = useState({ id: null, members: null });
  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    fetchMembers(campaignId, { signal: ctrl.signal })
      .then((m) => setState({ id: campaignId, members: Array.isArray(m) ? m : [] }))
      .catch((e) => {
        if (e?.name !== "AbortError") setState({ id: campaignId, members: [] });
      });
    return () => ctrl.abort();
  }, [campaignId]);
  const members = state.id === campaignId ? state.members : null;
  return useMemo(() => (members ? rosterFromMembers(members, me) : null), [members, me]);
}

/**
 * The count on a Talk tab (IS-156): the **open** threads about one session or
 * article, so an answered question stops asking for attention. Null until it
 * answers, and on a failure — a tab with no number is still a tab.
 */
export function useTalkCount(campaignId, about) {
  const kind = about?.kind ?? null;
  const id = about?.id ?? null;
  const [state, setState] = useState({ key: null, open: null });
  const key = campaignId && id ? `${campaignId}:${kind}:${id}` : null;
  const load = useCallback(() => {
    if (!key) return undefined;
    const ctrl = new AbortController();
    fetchTalkCounts(campaignId, kind === "session" ? { session_id: id } : { lore_entry_id: id }, {
      signal: ctrl.signal,
    })
      .then((d) => setState({ key, open: d?.about?.open ?? null }))
      .catch(() => {});
    return () => ctrl.abort();
  }, [key, campaignId, kind, id]);
  useEffect(() => load(), [load]);
  useFocusRefresh(load);
  return state.key === key ? state.open : null;
}

/** "the GM", "the GMs" — who a player asks — never by name (T10(b), D174). */
export function gmNames(roster) {
  const gms = roster?.gms ?? [];
  return gms.length <= 1 ? "the GM" : "the GMs";
}
