/**
 * A page of the add-on's (#1143, docs/design/add-on-seam.md, section 6).
 *
 * The app draws the frame and this empty box; the add-on's script draws what is
 * in it, with its own copy of React or none. What the script is given is
 * written down in the backend's `app/addons/pages.py`.
 *
 * An address no page has is "no such place", as anywhere else. A script that
 * can't be loaded, or fails as it starts, is said here and nowhere else.
 */

import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { Busy, Doc, InlineError } from "../ui/index.js";
import { addStyle, loadScript } from "../addonScript.js";
import { apiRequest } from "../api/client.js";
import { addonPageAt, useAddon } from "../hooks/useAddon.js";
import { useTheme } from "../hooks/useTheme.jsx";
import NotFound from "./NotFound.jsx";

const START = "/addon/";

function AddonPage({ addon, path, theme }) {
  const box = useRef(null);
  const drawn = useRef(null); // what `mount` answered
  const navigate = useNavigate();
  const [attempt, setAttempt] = useState(0); // up after each failure
  const [mounts, setMounts] = useState(0); // up to draw it afresh
  const [state, setState] = useState("loading"); // "loading" | "drawn" | "failed"

  // What the script is given, always the newest.
  const props = useRef(null);
  useEffect(() => {
    props.current = { path, theme, navigate, api: apiRequest };
  });

  useEffect(() => {
    let here = true;
    addStyle(addon.style);
    loadScript(addon.script, attempt)
      .then((script) => {
        if (!here) return;
        drawn.current = script.mount(box.current, props.current) ?? {};
        setState("drawn");
      })
      .catch((error) => {
        console.error("The add-on's page failed", error);
        if (here) setState("failed");
      });
    const element = box.current;
    return () => {
      here = false;
      drawn.current?.unmount?.();
      drawn.current = null;
      element.replaceChildren();
    };
  }, [addon.script, addon.style, attempt, mounts]);

  // Another of its pages, or the other theme.
  useEffect(() => {
    if (!drawn.current) return;
    if (drawn.current.update) drawn.current.update(props.current);
    else setMounts((n) => n + 1);
  }, [path, theme]);

  return (
    <Doc className="qb">
      {state === "loading" && <Busy>Loading…</Busy>}
      {state === "failed" && (
        <InlineError
          onRetry={() => {
            setState("loading");
            setAttempt((n) => n + 1);
          }}
        >
          Wayside Table couldn’t load this page.
        </InlineError>
      )}
      <div ref={box} />
    </Doc>
  );
}

export default function Addon() {
  const { pathname } = useLocation();
  const { theme } = useTheme();
  const addon = useAddon();
  if (!addon.ready) return <Busy>Loading…</Busy>;
  if (!addonPageAt(addon.pages, pathname)) return <NotFound />;
  return <AddonPage addon={addon} path={pathname.slice(START.length)} theme={theme} />;
}
