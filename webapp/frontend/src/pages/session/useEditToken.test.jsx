/** The version an open editor saves against (#1732). */

import { act, renderHook } from "@testing-library/react";
import { useEditToken } from "./useEditToken.js";

const open = () =>
  renderHook(({ value, at }) => useEditToken(value, at), { initialProps: { value: "Old.", at: "v1" } });

it("follows the page while what is being edited has not changed", () => {
  const { result, rerender } = open();
  rerender({ value: "Old.", at: "v2" });
  expect(result.current.token).toBe("v2");
});

it("stays at the version the edit began on once someone else has changed it", () => {
  const { result, rerender } = open();
  rerender({ value: "Theirs.", at: "v2" });
  expect(result.current.token).toBe("v1");
  rerender({ value: "Theirs.", at: "v3" });
  expect(result.current.token).toBe("v1");
});

it("goes on from the newer version when the GM chooses it", () => {
  const { result, rerender } = open();
  rerender({ value: "Theirs.", at: "v2" });
  act(() => result.current.begin());
  expect(result.current.token).toBe("v2");
});
