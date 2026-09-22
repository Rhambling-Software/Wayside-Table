import { useState } from "react";
import { Modal } from "./index.jsx";
import { Button } from "../Button/index.jsx";

function Opener({ label, children }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>{label}</Button>
      {children({ open, close: () => setOpen(false) })}
    </>
  );
}

export default {
  title: "Modal",
  blurb: "A question the page stops for. D12's tiers: undo is a Banner; confirm states the consequence; typed waits for the name.",
  states: [
    {
      name: "Ask: a plain dialog",
      render: () => (
        <Opener label="Open the ask">
          {({ open, close }) => (
            <Modal
              open={open}
              onClose={close}
              title="Show Odile Marsh to the table"
              actions={
                <>
                  <Button onClick={close}>Cancel</Button>
                  <Button variant="primary" onClick={close}>
                    Show it
                  </Button>
                </>
              }
            >
              <p>What the party will see on their side of the card. Everything else stays yours.</p>
            </Modal>
          )}
        </Opener>
      ),
    },
    {
      name: "Confirm: the consequence, then the one action (tier two)",
      render: () => (
        <Opener label="Remove a slot…">
          {({ open, close }) => (
            <Modal
              open={open}
              onClose={close}
              tier="confirm"
              title="Remove a slot"
              consequence="One campaign becomes read-only: nothing is deleted, everyone can still read it, and export still works."
              confirmLabel="Remove the slot"
              onConfirm={close}
            />
          )}
        </Opener>
      ),
    },
    {
      name: "Typed: the action waits for the name (tier three)",
      render: () => (
        <Opener label="Delete my account…">
          {({ open, close }) => (
            <Modal
              open={open}
              onClose={close}
              tier="typed"
              typedName="Dana"
              title="Delete your account"
              consequence="Removes you from every campaign. What you said in recorded sessions stays in their transcripts."
              confirmLabel="Delete my account"
              confirmVariant="danger"
              onConfirm={close}
            />
          )}
        </Opener>
      ),
    },
    {
      name: "Confirming, busy",
      render: () => (
        <Opener label="Hand over ownership…">
          {({ open, close }) => (
            <Modal
              open={open}
              onClose={close}
              tier="confirm"
              title="Hand The Amberwake Accord to Tomás?"
              consequence="You stay a GM. Tomás can accept or decline; nothing changes until he does."
              confirmLabel="Offering…"
              busy
            />
          )}
        </Opener>
      ),
    },
  ],
};
