/**
 * Saved: the word beside a form's Save button once the save has landed (#1686).
 *
 * The region is on the page from the start and only its words change. A live
 * region that arrives with its words already in it is often not read out, so
 * a page renders this always and passes `show`, never `{done && <Saved />}`.
 * A document that saves itself uses `SaveState` instead.
 */

export function Saved({ show, children = "Saved." }) {
  return (
    <span className="faint" role="status">
      {show ? children : ""}
    </span>
  );
}
