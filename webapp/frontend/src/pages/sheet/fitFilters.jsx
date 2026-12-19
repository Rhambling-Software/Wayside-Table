/**
 * The sheet's pickers open on what fits (#1243, D314; drawn in lane6h.html,
 * "sheet"). One shared piece for the "Add to the sheet" modal and level-up's
 * feat step: the API names the selection that fits the character (`fits`), the
 * filters with counts for the current selection (`filters`) and the total.
 *
 *   - the first request carries no `f_*`; its `fits` becomes the selection and
 *     the list is asked for again with it;
 *   - any filter change asks again for the whole selection, from page 1,
 *     after a short wait, and abandons the request before it;
 *   - "Show every one" clears the selection and asks with `all=1`;
 *   - an answer with no `fits` or `filters` (an older server) draws no row.
 *
 * Stage 3's controls (`../wiki/rulesFilters.jsx`) do the filtering; the
 * Picker itself is untouched and the row is composed above it.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Button, Pager } from "../../ui/index.js";
import { FilterControls, useNarrow } from "../wiki/rulesFilters.jsx";
import "../wiki/Rules.css";
import "./FitFilters.css";

const FILTER_WAIT = 250;

const fmt = (n) => Number(n).toLocaleString("en-GB");
const canon = (o) =>
  JSON.stringify(
    Object.entries(o ?? {})
      .filter(([, v]) => v != null && v !== "")
      .sort(([a], [b]) => (a < b ? -1 : 1)),
  );

/** The result list of an answer: `results`, on the picker and on the level options alike. */
export const listOf = (r) => r?.results ?? [];

const plural = (word) => {
  const w = String(word ?? "").trim();
  if (!w) return "Results";
  const up = w.charAt(0).toUpperCase() + w.slice(1);
  if (/s$/i.test(up)) return up;
  return /[^aeiou]y$/i.test(up) ? `${up.slice(0, -1)}ies` : `${up}s`;
};

/**
 * `ask(params, { signal })` returns the answer. `extraKey` changes when anything
 * else the request depends on does (the search text, the kind); `wait` is the
 * delay for such a change. Returns the answer, its list and the fit state.
 */
export function useFitSearch({ ask, extraKey = "", wait = 0 }) {
  const [state, setState] = useState({ sel: null, all: false, page: 1, extraKey });
  const [resp, setResp] = useState(null);
  const [error, setError] = useState(null);
  const [tries, setTries] = useState(0);
  const askRef = useRef(ask);
  useEffect(() => {
    askRef.current = ask;
  });
  const adopted = useRef(false);
  const quick = useRef(true);
  const [pageSize, setPageSize] = useState(null);
  const sized = useRef(false);

  // Anything but the filters changing sends you back to page 1.
  if (state.extraKey !== extraKey) setState((s) => ({ ...s, extraKey, page: 1 }));

  const { sel, all, page } = state;
  const key = JSON.stringify({ sel, all, page, extraKey, tries });
  useEffect(() => {
    const ctl = new AbortController();
    const { sel: s, all: a, page: p } = JSON.parse(key);
    const fit = {};
    for (const [k, v] of Object.entries(s ?? {})) if (v != null && v !== "") fit[`f_${k}`] = v;
    const params = { ...fit, ...(a ? { all: 1 } : {}), ...(p > 1 ? { page: p } : {}) };
    const t = setTimeout(
      () => {
        Promise.resolve(askRef.current(params, { signal: ctl.signal }))
          .then((r) => {
            if (ctl.signal.aborted) return;
            const fits = r?.fits && typeof r.fits === "object" ? r.fits : {};
            // With no f_*, the counts in `filters` leave out the narrowing the
            // total has. When there is a fit, go straight on to asking with it
            // and draw only that answer, so counts and total agree.
            if (!adopted.current && !a && s === null && Object.keys(fits).length) {
              adopted.current = true;
              quick.current = true;
              setState((was) => (was.sel === null ? { ...was, sel: fits } : was));
              return;
            }
            adopted.current = true;
            setResp(r);
            setError(null);
            const list = listOf(r);
            if (p === 1 && !sized.current && r?.total > list.length) {
              sized.current = true;
              setPageSize(list.length);
            }
          })
          .catch((e) => {
            if (ctl.signal.aborted || e?.name === "AbortError") return;
            setError(e);
          });
      },
      quick.current ? wait : FILTER_WAIT,
    );
    quick.current = true;
    return () => {
      ctl.abort();
      clearTimeout(t);
    };
  }, [key, wait]);

  const onSet = useCallback((k, v) => {
    quick.current = false;
    setState((s) => {
      const next = { ...(s.sel ?? {}) };
      if (v == null || v === "") delete next[k];
      else next[k] = v;
      return { ...s, sel: next, all: false, page: 1 };
    });
  }, []);
  const showAll = useCallback(() => {
    quick.current = true;
    setState((s) => ({ ...s, sel: {}, all: true, page: 1 }));
  }, []);
  const setPage = useCallback((n) => {
    quick.current = true;
    setState((s) => ({ ...s, page: n }));
  }, []);
  const retry = useCallback(() => setTries((n) => n + 1), []);

  const list = error ? [] : listOf(resp);
  const fits = resp?.fits && typeof resp.fits === "object" ? resp.fits : {};
  const selection = sel ?? {};
  // The sheet's routes send `filters` as the list itself, with `sorts` beside
  // it; `/reference/filters` nests them (`{filters, sorts}`). Read either, so
  // the row is never silently empty (the #1243 render check found it was).
  const filters = Array.isArray(resp?.filters) ? resp.filters : (resp?.filters?.filters ?? []);
  const total = typeof resp?.total === "number" ? resp.total : null;
  const size = resp?.per_page || pageSize || 0;
  return {
    resp,
    list,
    error,
    retry,
    loaded: resp !== null || error !== null,
    filters,
    fits,
    fitsLabel: resp?.fits_label ?? null,
    selection,
    setCount: Object.keys(selection).filter((k) => selection[k] != null && selection[k] !== "").length,
    atFit: !all && Object.keys(fits).length > 0 && canon(fits) === canon(selection),
    total,
    page,
    pages: total != null && size ? Math.max(1, Math.ceil(total / size)) : 1,
    kindLabel: resp?.filters?.label ?? resp?.kind_label ?? null,
    onSet,
    showAll,
    setPage,
  };
}

/**
 * "Feats 61 · fit Ossian · 3 set  [Show every one]" above the filter row.
 * Draws nothing for an answer that carries neither `fits` nor `filters`.
 */
export function FitControls({ fit, title }) {
  const id = useId();
  const foldId = useId();
  const narrow = useNarrow();
  const [folded, setFolded] = useState(false);
  const toggleRef = useRef(null);
  const { filters, fits, selection, setCount, atFit, total, onSet } = fit;
  if (!filters.length && !Object.keys(fits).length) return null;
  const name = plural(fit.kindLabel ?? title);
  const folds = narrow && filters.length > 0;
  const foldSet = filters.filter((f) => selection[f.key] != null).length;
  const row = <FilterControls filters={filters} fvals={selection} onSet={onSet} />;
  return (
    <div className="fitctl">
      <div className="fitshead">
        <h3 id={id}>{name}</h3>
        {total != null && <span className="rk__n">{fmt(total)}</span>}
        {atFit && fit.fitsLabel && <span className="faint">· fit {fit.fitsLabel}</span>}
        {setCount > 0 && <span className="faint">· {setCount} set</span>}
        {(Object.keys(fits).length > 0 || setCount > 0) && (
          <Button variant="ghost" size="sm" onClick={fit.showAll}>
            Show every one
          </Button>
        )}
      </div>
      {filters.length > 0 && (
        <>
          <div className="rkf rkf--sys" role="group" aria-label={`Filter ${name.toLowerCase()}`}>
            {!folds && row}
            {folds && (
              <div>
                <Button
                  ref={toggleRef}
                  size="sm"
                  aria-expanded={folded}
                  aria-controls={foldId}
                  onClick={() => setFolded((v) => !v)}
                >
                  {`Filters (${foldSet})`}
                </Button>
              </div>
            )}
          </div>
          {folds && folded && (
            <div className="ffold" id={foldId} role="group" aria-label="Filters">
              <div className="spread">
                <b>Filters</b>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    setFolded(false);
                    toggleRef.current?.focus();
                  }}
                >
                  Close filters
                </Button>
              </div>
              {row}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function FitPager({ fit }) {
  return <Pager page={fit.page} pages={fit.pages} onPage={fit.setPage} />;
}
