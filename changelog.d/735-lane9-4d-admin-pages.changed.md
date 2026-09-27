- **[webapp] Admin's Content packs, Content notices and Plans & entitlements
  are rebuilt, and the legacy Admin page is gone (lane 9 page 4d, #735).**
  Content packs takes lane 3's kit pieces rather than the old Tailwind
  component, and adds starter packs and an instance pack's own default
  ("Every member", AD-120). Content notices gets a screen for the first
  time: where a rightsholder writes, filing and filtering notices, and
  acting on one (turning a pack off, or removing it or just the records
  named, all or nothing). Plans & entitlements shows the four prices
  Plan & billing already reads, hosted servers only. `pages/Admin.jsx`
  and its last two orphaned panels (`AdminAiUsage`, `AdminHardwareProfile`)
  are deleted. Also fixes two dialogs (making an administrator, handing
  the server or a campaign on) that drew no buttons at all, and a narrow
  screen squeezing a table's columns instead of letting it scroll.
