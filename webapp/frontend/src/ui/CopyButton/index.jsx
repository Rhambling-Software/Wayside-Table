/**
 * CopyButton: puts `text` on the clipboard and says so beside itself (#1686).
 *
 * The button never leaves. Swapping it for the word "Copied" drops the focus
 * of whoever pressed it, and the word lands in a region that was not there to
 * be listened to. So the region is always here, and empty until there is
 * something to say.
 *
 * `refused` is what to say when the browser will not copy. Left out, nothing
 * is said: right where the text is on screen and can be selected by hand.
 * `linkish` draws a text link rather than a button; the rest goes to `Button`.
 */

import { useEffect, useRef, useState } from "react";
import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";
import "./CopyButton.css";

/** How long "Copied" stays. */
const COPIED_FOR = 2000;

export function CopyButton({ text, children = "Copy", refused, linkish = false, className, ...rest }) {
  const [said, setSaid] = useState(null); // null | "copied" | "refused"
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const copy = async () => {
    clearTimeout(timer.current);
    try {
      await navigator.clipboard.writeText(text);
      setSaid("copied");
      timer.current = setTimeout(() => setSaid(null), COPIED_FOR);
    } catch {
      setSaid("refused");
    }
  };

  return (
    <span className={cx("copyb", className)}>
      {linkish ? (
        <button type="button" className="linkish linkish--block" onClick={copy} {...rest}>
          {children}
        </button>
      ) : (
        <Button onClick={copy} {...rest}>
          {children}
        </Button>
      )}
      <span className="copyb__said" role="status">
        {said === "copied" && (
          <>
            <Icon name="good" /> Copied
          </>
        )}
        {said === "refused" && refused}
      </span>
    </span>
  );
}
