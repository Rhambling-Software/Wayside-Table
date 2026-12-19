/**
 * Foundry moved the players (#689, D383): the offer's hook asks on a poll,
 * keeps what it had when a read fails, and "Don’t archive it" holds only until Foundry
 * activates a map again.
 */

import { act, renderHook, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SceneMapOffer, useSceneMapOffer, OFFER_EVERY } from "./SceneMapOffer.jsx";
import * as mapsApi from "../../api/sceneMaps.js";

vi.mock("../../api/sceneMaps.js", () => ({ fetchSceneOffer: vi.fn() }));

const OFFER = { map_id: "m1", map_name: "Coast road — fog", scene_id: "sc1", scene_name: "The coast road", at: "t1" };

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  mapsApi.fetchSceneOffer.mockReset();
});
afterEach(() => vi.useRealTimers());

const tick = () => act(async () => vi.advanceTimersByTimeAsync(OFFER_EVERY));

describe("useSceneMapOffer", () => {
  it("reads the offer for the session, and again on each poll", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValueOnce({ offer: null }).mockResolvedValue({ offer: OFFER });
    const { result } = renderHook(() => useSceneMapOffer("s-14"));
    await act(async () => {});
    expect(mapsApi.fetchSceneOffer).toHaveBeenCalledWith("s-14");
    expect(result.current.offer).toBeNull();
    await tick();
    expect(result.current.offer).toEqual(OFFER);
  });

  it("keeps the offer it had when a read fails", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValueOnce({ offer: OFFER }).mockRejectedValue(new Error("down"));
    const { result } = renderHook(() => useSceneMapOffer("s-14"));
    await act(async () => {});
    expect(result.current.offer).toEqual(OFFER);
    await tick();
    expect(result.current.offer).toEqual(OFFER);
  });

  it("Not now holds until Foundry activates a map again", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValue({ offer: OFFER });
    const { result } = renderHook(() => useSceneMapOffer("s-14"));
    await act(async () => {});
    act(() => result.current.dismiss());
    expect(result.current.offer).toBeNull();
    await tick();
    expect(result.current.offer).toBeNull(); // the same activation, still put away
    mapsApi.fetchSceneOffer.mockResolvedValue({ offer: { ...OFFER, at: "t2" } });
    await tick();
    expect(result.current.offer).toEqual({ ...OFFER, at: "t2" });
  });

  it("asks nothing without a session", async () => {
    renderHook(() => useSceneMapOffer(null));
    await act(async () => {});
    expect(mapsApi.fetchSceneOffer).not.toHaveBeenCalled();
  });
});

describe("SceneMapOffer", () => {
  it("says what Foundry is showing, which scene it is paired with, and offers it", async () => {
    const onShow = vi.fn();
    const onDismiss = vi.fn();
    render(<SceneMapOffer offer={OFFER} onShow={onShow} onDismiss={onDismiss} />);
    expect(screen.getByRole("status")).toHaveTextContent("Foundry is showing the players Coast road — fog");
    expect(screen.getByText("That map is paired with The coast road.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show The coast road" }));
    await userEvent.click(screen.getByRole("button", { name: "Don’t archive it" }));
    expect(onShow).toHaveBeenCalledTimes(1);
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});
