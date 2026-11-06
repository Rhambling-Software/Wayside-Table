import { renderHook } from "@testing-library/react";
import { hasUnsavedWork } from "./unsavedWork.js";
import { useUnsavedChangesPrompt, useUnsavedChangesWarning } from "./useUnsavedChangesWarning.jsx";

describe("the unsaved-work registry", () => {
  it.each([
    ["useUnsavedChangesWarning", useUnsavedChangesWarning],
    ["useUnsavedChangesPrompt", useUnsavedChangesPrompt],
  ])("%s marks dirty while dirty and clears on unmount", (_name, hook) => {
    expect(hasUnsavedWork()).toBe(false);
    const { rerender, unmount } = renderHook(({ dirty }) => hook(dirty), { initialProps: { dirty: false } });
    expect(hasUnsavedWork()).toBe(false);
    rerender({ dirty: true });
    expect(hasUnsavedWork()).toBe(true);
    rerender({ dirty: false });
    expect(hasUnsavedWork()).toBe(false);
    rerender({ dirty: true });
    unmount();
    expect(hasUnsavedWork()).toBe(false);
  });
});
