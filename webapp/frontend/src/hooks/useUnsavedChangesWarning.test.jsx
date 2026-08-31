import { renderHook } from "@testing-library/react";
import { useUnsavedChangesWarning } from "./useUnsavedChangesWarning.jsx";

/** Fire a beforeunload and report whether something asked to block it. */
function fireUnload() {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

describe("useUnsavedChangesWarning", () => {
  it("does not interrupt someone with nothing to lose", () => {
    renderHook(() => useUnsavedChangesWarning(false));

    expect(fireUnload()).toBe(false);
  });

  it("blocks the unload while there are unsaved changes", () => {
    renderHook(() => useUnsavedChangesWarning(true));

    expect(fireUnload()).toBe(true);
  });

  it("stops warning once the changes are saved", () => {
    const { rerender } = renderHook(
      ({ dirty }) => useUnsavedChangesWarning(dirty),
      { initialProps: { dirty: true } },
    );
    expect(fireUnload()).toBe(true);

    rerender({ dirty: false });

    // Otherwise every page that ever had an edit would nag on the way out.
    expect(fireUnload()).toBe(false);
  });

  it("removes its listener on unmount", () => {
    const { unmount } = renderHook(() => useUnsavedChangesWarning(true));
    unmount();

    // A leaked listener would warn on pages the user has never typed into.
    expect(fireUnload()).toBe(false);
  });
});
