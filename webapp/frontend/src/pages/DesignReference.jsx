/**
 * /design — the design system's reference page (build plan §3.5).
 *
 * Every component in every state, collected from each `src/ui/<component>/states.jsx`, in
 * the current theme, with a switch for the other one and for Table mode.
 * Open to anyone in the dev build; in production only a server administrator
 * sees it (`DesignAccess` in App.jsx shows anyone else the not-found page). It
 * is what the prototype's `look` and `icons` pages are, inside the app; there
 * is no Storybook.
 */

import { useEffect, useState } from "react";
import { applyMode, currentMode, resolveMode } from "../ui/theme.js";
import { Button } from "../ui/Button/index.jsx";
import { SectionBoundary } from "../ui/SectionBoundary/index.jsx";
import { cx } from "../ui/cx.js";
import "./DesignReference.css";

const modules = import.meta.glob("../ui/*/states.jsx", { eager: true });

export const SPECS = Object.entries(modules)
  .map(([path, m]) => ({ path, ...m.default }))
  .sort((a, b) => a.title.localeCompare(b.title));

function slug(s) {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, "-");
}

export default function DesignReference() {
  // `?mode=dark|light` and `?table=1` pick the starting state, and `?only=`
  // (a component's slug, or several with commas) narrows the page to it, so a
  // headless browser can render one component both ways without clicking or
  // scrolling (the render check the prototype pages have).
  const [only] = useState(() => {
    const q = new URLSearchParams(window.location.search).get("only");
    return q ? q.split(",").filter(Boolean) : null;
  });
  const shown = only ? SPECS.filter((s) => only.includes(slug(s.title))) : SPECS;
  const [mode, setMode] = useState(() => {
    const q = new URLSearchParams(window.location.search).get("mode");
    return q === "dark" || q === "light" ? q : (currentMode() ?? resolveMode());
  });
  const [table, setTable] = useState(() => new URLSearchParams(window.location.search).get("table") === "1");

  useEffect(() => {
    applyMode(mode);
  }, [mode]);

  return (
    <div className={cx("qb design", table && "tablemode")}>
      <header className="design__head">
        <div>
          <span className="label">Quest Board · the design system</span>
          <h1>Every component, every state</h1>
          <p className="muted">
            {SPECS.length} components, {SPECS.reduce((n, s) => n + s.states.length, 0)} states. The
            prototype is the drawing; this is the build. Dev only.
          </p>
        </div>
        <div className="row-wrap" role="group" aria-label="Theme">
          <Button size="sm" aria-pressed={mode === "light"} onClick={() => setMode("light")}>
            Light
          </Button>
          <Button size="sm" aria-pressed={mode === "dark"} onClick={() => setMode("dark")}>
            Dark
          </Button>
          <Button size="sm" aria-pressed={table} onClick={() => setTable((t) => !t)}>
            Table mode
          </Button>
        </div>
      </header>
      <nav className="design__nav" aria-label="Components">
        {SPECS.map((s) => (
          <a key={s.title} href={`#${slug(s.title)}`}>
            {s.title}
          </a>
        ))}
      </nav>
      {shown.map((s) => (
        <section key={s.title} className="design__sec" id={slug(s.title)}>
          <h2>{s.title}</h2>
          {s.blurb && <p className="muted design__blurb">{s.blurb}</p>}
          <div className="design__states">
            {s.states.map((st) => (
              <div key={st.name} className={cx(
                  "design__state",
                  st.width === "phone" && "design__state--phone",
                  st.width === "full" && "design__state--full",
                )}>
                <div className="design__cap">
                  <b>{st.name}</b>
                  {st.note && <span className="faint"> · {st.note}</span>}
                </div>
                <div className="design__box">
                  <SectionBoundary name={`${s.title}: ${st.name}`}>{st.render()}</SectionBoundary>
                </div>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
