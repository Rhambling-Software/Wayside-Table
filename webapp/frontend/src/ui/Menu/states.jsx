import { useState } from "react";
import { Menu, MenuGroup, MenuItem } from "./index.jsx";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";

/* The bed: a panel is absolutely positioned under its trigger, so a still
   needs room under the trigger for it to hang in. Not the component's own
   size — the page it lands on gives it that. */
function Bed({ children }) {
  return <div style={{ minHeight: "18rem" }}>{children}</div>;
}

/* The stills start open, which is the state worth looking at, and stay open
   (#1020): a panel closes on a press anywhere outside it and on Escape, and on
   this page "outside" is everything else, so pressing anything blanked every
   one of them with nothing to bring it back. The one that starts closed is the
   one that opens and shuts. */
function Demo({ label, triggerLabel, startOpen = true, children, ...rest }) {
  const [open, setOpen] = useState(startOpen);
  return (
    <Bed>
      <Menu
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => {
          if (!startOpen) setOpen(false);
        }}
        label={label}
        trigger={({ ref, props }) => (
          <Button ref={ref} {...props}>
            {triggerLabel}
          </Button>
        )}
        {...rest}
      >
        {children}
      </Menu>
    </Bed>
  );
}

export default {
  title: "Menu",
  blurb:
    "A popover hung on the control that opened it: the kit's one panel shape, for the actions on a thing, the account menu and the bell. The head and the foot stay put; the middle scrolls.",
  states: [
    {
      name: "The actions on a session",
      note: "two groups; the rule marks the one that leaves",
      render: () => (
        <Demo label="Session actions" triggerLabel="More">
          <MenuGroup>
            <MenuItem icon="edit" onSelect={() => {}}>
              Rename…
            </MenuItem>
            <MenuItem icon="calendar-add" onSelect={() => {}}>
              Move this session
            </MenuItem>
            <MenuItem icon="recap" onSelect={() => {}}>
              Send the recap again
            </MenuItem>
          </MenuGroup>
          <MenuGroup last>
            <MenuItem icon="no" onSelect={() => {}}>
              Cancel the session
            </MenuItem>
          </MenuGroup>
        </Demo>
      ),
    },
    {
      name: "An item that cannot be chosen, and why",
      note: "it keeps its place in the order, so the reason can be read",
      render: () => (
        <Demo label="The Amberwake Accord" triggerLabel="Campaign">
          <MenuGroup>
            <MenuItem icon="settings" onSelect={() => {}}>
              Settings
            </MenuItem>
            <MenuItem icon="members" onSelect={() => {}}>
              Members
            </MenuItem>
            <MenuItem icon="owner" why="Only Dana, who owns this campaign, can hand it on.">
              Hand the campaign on
            </MenuItem>
          </MenuGroup>
        </Demo>
      ),
    },
    {
      name: "A head, a foot, and a middle that scrolls",
      note: "the bell, wide; the foot is how you reach the settings",
      render: () => (
        <Demo
          label="Notifications"
          triggerLabel="Notifications"
          wide
          head={
            <>
              <b>Notifications</b>
              <Button size="sm" variant="ghost">
                Mark all read
              </Button>
            </>
          }
          foot={
            <Button size="sm" variant="ghost">
              <Icon name="settings" /> Notification settings
            </Button>
          }
        >
          <MenuGroup>
            <MenuItem icon="vote" onSelect={() => {}}>
              Priya voted on Session 14
            </MenuItem>
            <MenuItem icon="discussions" onSelect={() => {}}>
              Dana answered your question
            </MenuItem>
            <MenuItem icon="recap" onSelect={() => {}}>
              Session 13's summary is ready
            </MenuItem>
            <MenuItem icon="lore" onSelect={() => {}}>
              Odile Marsh was made canon
            </MenuItem>
            <MenuItem icon="attendance" onSelect={() => {}}>
              Tomás said he cannot make Thursday
            </MenuItem>
          </MenuGroup>
        </Demo>
      ),
    },
    {
      name: "Nothing in it",
      note: "the panel says so rather than opening empty",
      render: () => (
        <Demo
          label="Notifications"
          triggerLabel="Notifications"
          wide
          empty="Nothing waiting. Questions, votes and finished summaries turn up here."
        />
      ),
    },
    {
      name: "Hung from the left of its trigger",
      note: "for a control at the left edge of a page",
      render: () => (
        <Demo label="Add to the shelf, in" triggerLabel="Add to shelf" align="left" head={<b>Add to the shelf, in</b>}>
          <MenuGroup>
            <MenuItem onSelect={() => {}}>No scene</MenuItem>
            <MenuItem onSelect={() => {}}>The coast road</MenuItem>
            <MenuItem onSelect={() => {}}>Sallow Reach ferry</MenuItem>
            <MenuItem onSelect={() => {}}>Kettlebridge</MenuItem>
          </MenuGroup>
          <MenuGroup last>
            <MenuItem icon="add" onSelect={() => {}}>
              New scene…
            </MenuItem>
          </MenuGroup>
        </Demo>
      ),
    },
    {
      name: "Closed",
      note: "what the trigger looks like before anything is open",
      render: () => (
        <Demo label="Session actions" triggerLabel="More" startOpen={false}>
          <MenuGroup>
            <MenuItem icon="edit" onSelect={() => {}}>
              Rename…
            </MenuItem>
          </MenuGroup>
        </Demo>
      ),
    },
  ],
};
