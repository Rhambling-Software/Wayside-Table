/**
 * The Tools sheet (D42, PR-011): on a phone, and wherever the sheet is too
 * narrow for the margin beside it, the header's Tools button opens the same
 * seven drawers over the page.
 *
 * A modal dialog (the kit's `Modal`, a real `<dialog>`): focus moves into it,
 * stays in it, and goes back to the Tools button when it closes; Escape
 * closes it. Drawn as a sheet from the foot of the screen on a phone.
 */

import { Button, Modal } from "../../../ui/index.js";
import { Margin } from "./Margin.jsx";

export function ToolsSheet({ open, onClose, tools, onTools, onBeat }) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Tools"
      className="tools-sheet"
      // Beside the title, not at the foot of seven drawers: on a phone the
      // foot is a long scroll away (the drawing puts Close in the head).
      actions={
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      }
    >
      {open && <Margin inSheet tools={tools} onTools={onTools} onBeat={onBeat} />}
    </Modal>
  );
}
