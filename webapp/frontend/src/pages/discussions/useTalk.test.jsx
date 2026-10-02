import { useLayoutEffect, useState } from "react";
import { act, render } from "@testing-library/react";
import { useFocusRefresh } from "./useTalk.js";

describe("useFocusRefresh — the callback is the current one as soon as the page is drawn (#1036)", () => {
  it("answers a focus that arrives inside the commit with that commit's callback", () => {
    const seen = [];
    let load;
    function Page() {
      const [loaded, setLoaded] = useState(false);
      load = () => setLoaded(true);
      useFocusRefresh(() => seen.push(loaded));
      // A focus as early as one can arrive: in the same commit that drew the
      // loaded page, before any passive effect has run.
      useLayoutEffect(() => {
        if (loaded) window.dispatchEvent(new Event("focus"));
      }, [loaded]);
      return null;
    }
    render(<Page />);
    act(() => load());
    expect(seen).toEqual([true]);
  });

  it("refreshes on focus and on the tab becoming visible, and stops when it is gone", () => {
    const refresh = vi.fn();
    function Page() {
      useFocusRefresh(refresh);
      return null;
    }
    const { unmount } = render(<Page />);
    window.dispatchEvent(new Event("focus"));
    document.dispatchEvent(new Event("visibilitychange"));
    expect(refresh).toHaveBeenCalledTimes(2);
    unmount();
    window.dispatchEvent(new Event("focus"));
    expect(refresh).toHaveBeenCalledTimes(2);
  });
});
