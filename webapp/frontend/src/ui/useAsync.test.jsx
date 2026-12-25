import { useLayoutEffect } from "react";
import { renderHook, act } from "@testing-library/react";
import { useAsync } from "./useAsync.js";

const tick = () => new Promise((r) => setTimeout(r, 0));

describe("useAsync", () => {
  it("goes idle → busy → done, keeping the result", async () => {
    const { result } = renderHook(() => useAsync(async (x) => x * 2));
    expect(result.current.status).toBe("idle");
    let p;
    act(() => {
      p = result.current.run(21);
    });
    expect(result.current.status).toBe("busy");
    expect(result.current.since).toBeTypeOf("number");
    await act(async () => {
      await p;
    });
    expect(result.current.status).toBe("done");
    expect(result.current.result).toBe(42);
  });

  it("runs the function of the render on the page, however soon after it (#1686)", async () => {
    const ran = [];
    const { rerender } = renderHook(
      ({ rows }) => {
        const { run } = useAsync(async () => void ran.push(rows));
        useLayoutEffect(() => {
          run();
        }, [rows, run]);
      },
      { initialProps: { rows: "none yet" } },
    );
    await act(tick);
    rerender({ rows: "two" });
    await act(tick);
    expect(ran).toEqual(["none yet", "two"]);
  });

  it("fails with the error, and retry runs again with the same arguments", async () => {
    let calls = 0;
    const { result } = renderHook(() =>
      useAsync(async (x) => {
        calls++;
        if (calls === 1) throw new Error("no");
        return x;
      }),
    );
    await act(async () => {
      await result.current.run("again");
    });
    expect(result.current.status).toBe("failed");
    expect(result.current.error.message).toBe("no");
    await act(async () => {
      await result.current.retry();
    });
    expect(result.current.status).toBe("done");
    expect(result.current.result).toBe("again");
  });

  it("`keep` holds the last result while the next run is on its way, and if it fails (#1718)", async () => {
    let answer;
    const next = () => new Promise((resolve, reject) => (answer = { resolve, reject }));
    const { result } = renderHook(() => useAsync(next, { keep: true }));
    const start = () => act(() => void result.current.run());
    const end = (how, value) =>
      act(async () => {
        answer[how](value);
        await tick();
      });

    start();
    expect(result.current.result).toBeUndefined();
    await end("resolve", "first");
    start();
    expect(result.current).toMatchObject({ status: "busy", result: "first" });
    await end("reject", new Error("no"));
    expect(result.current).toMatchObject({ status: "failed", result: "first" });
    start();
    await end("resolve", "second");
    expect(result.current).toMatchObject({ status: "done", result: "second" });
  });

  it("a newer run wins over an older one that finishes later", async () => {
    let resolveFirst;
    const { result } = renderHook(() =>
      useAsync((x) => (x === 1 ? new Promise((r) => (resolveFirst = r)) : Promise.resolve("second"))),
    );
    act(() => {
      result.current.run(1);
    });
    await act(async () => {
      await result.current.run(2);
    });
    expect(result.current.result).toBe("second");
    await act(async () => {
      resolveFirst("first");
      await tick();
    });
    expect(result.current.result).toBe("second");
  });

  it("keeps a newer success when an older run fails after it (#1763)", async () => {
    let rejectFirst;
    const { result } = renderHook(() =>
      useAsync((x) => (x === 1 ? new Promise((_, reject) => (rejectFirst = reject)) : Promise.resolve("second"))),
    );
    act(() => {
      result.current.run(1);
    });
    await act(async () => {
      await result.current.run(2);
    });
    await act(async () => {
      rejectFirst(new Error("late"));
      await tick();
    });
    expect(result.current).toMatchObject({ status: "done", result: "second", error: null });
  });

  it("hands an overtaken answer back to nobody, so a caller can't draw it either (#941)", async () => {
    let resolveFirst;
    const { result } = renderHook(() =>
      useAsync((x) => (x === 1 ? new Promise((r) => (resolveFirst = r)) : Promise.resolve("second"))),
    );
    let first;
    act(() => {
      first = result.current.run(1);
    });
    let second;
    await act(async () => {
      second = await result.current.run(2);
    });
    expect(second).toBe("second");
    await act(async () => {
      resolveFirst("first");
      await tick();
    });
    await expect(first).resolves.toBeUndefined();
  });

  it("hands back nothing for a run that reset overtook", async () => {
    let resolveIt;
    const { result } = renderHook(() => useAsync(() => new Promise((r) => (resolveIt = r))));
    let p;
    act(() => {
      p = result.current.run();
    });
    act(() => result.current.reset());
    await act(async () => {
      resolveIt("late");
      await tick();
    });
    await expect(p).resolves.toBeUndefined();
    expect(result.current.status).toBe("idle");
  });

  it("runs at once when asked to", async () => {
    const { result } = renderHook(() => useAsync(async () => "now", { immediate: true }));
    await act(tick);
    expect(result.current.status).toBe("done");
    expect(result.current.result).toBe("now");
  });
});
