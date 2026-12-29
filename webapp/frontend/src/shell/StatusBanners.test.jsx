import { act, render, screen } from "@testing-library/react";
import { StatusBanners, UPDATED_NOTICE_MS } from "./StatusBanners.jsx";
import { BANNER_AFTER_MS, UPDATED_FLAG } from "./autoUpdate.js";
import { registerUnsavedWork } from "../hooks/unsavedWork.js";

const online = vi.hoisted(() => ({ value: true }));
const update = vi.hoisted(() => ({ ready: false, reload: vi.fn() }));

vi.mock("../hooks/useOnline.js", () => ({
  useOnline: () => online.value,
}));
vi.mock("../pwaUpdate.js", () => ({
  useAppUpdate: () => update,
}));

describe("StatusBanners", () => {
  beforeEach(() => {
    online.value = true;
    update.ready = false;
    update.reload.mockClear();
    window.sessionStorage.clear();
  });
  afterEach(() => vi.useRealTimers());

  it("draws nothing while online with no update waiting", () => {
    const { container } = render(<StatusBanners />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says so while offline (EX-053)", () => {
    online.value = false;
    render(<StatusBanners />);
    expect(screen.getByRole("alert")).toHaveTextContent("You’re offline");
  });

  it("keeps the banner back for half an hour, then offers a quiet Reload (UP3, D13, EX-054)", () => {
    vi.useFakeTimers();
    update.ready = true;
    // Unsaved work keeps the automatic update from getting there first.
    const withdraw = registerUnsavedWork();
    render(<StatusBanners />);
    expect(screen.queryByText("Wayside Table has been updated")).toBeNull();
    act(() => vi.advanceTimersByTime(BANNER_AFTER_MS));
    expect(screen.getByText("Wayside Table has been updated")).toBeInTheDocument();
    expect(screen.getByText(/^Save what you’re writing, then reload/)).toBeInTheDocument();
    act(() => screen.getByRole("button", { name: "Reload the page" }).click());
    expect(update.reload).toHaveBeenCalled();
    withdraw();
  });

  it("shows both at once when offline with an update that has waited", () => {
    vi.useFakeTimers();
    online.value = false;
    update.ready = true;
    render(<StatusBanners />);
    act(() => vi.advanceTimersByTime(BANNER_AFTER_MS));
    expect(screen.getByRole("alert")).toHaveTextContent("You’re offline");
    expect(screen.getByText("Wayside Table has been updated")).toBeInTheDocument();
  });

  it("says it was updated once after an automatic reload, then goes (UP4)", () => {
    vi.useFakeTimers();
    window.sessionStorage.setItem(UPDATED_FLAG, "1");
    const { unmount } = render(<StatusBanners />);
    expect(screen.getByRole("status")).toHaveTextContent("Wayside Table was updated");
    expect(window.sessionStorage.getItem(UPDATED_FLAG)).toBeNull();
    act(() => vi.advanceTimersByTime(UPDATED_NOTICE_MS));
    expect(screen.queryByText("Wayside Table was updated")).toBeNull();
    unmount();
    const again = render(<StatusBanners />);
    expect(again.container).toBeEmptyDOMElement();
  });

  it("says nothing after a load that was not an automatic update", () => {
    const { container } = render(<StatusBanners />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says an add-on's words in place of the reason, for whoever they are for (#1145)", () => {
    const reason = "This campaign is read-only.";
    const { rerender } = render(<StatusBanners readOnlyReason={reason} />);
    expect(screen.getByText(reason)).toBeInTheDocument();
    rerender(<StatusBanners readOnlyReason={reason} notices={[{ kind: "warn", title: "Yours to fix" }]} />);
    expect(screen.queryByText(reason)).not.toBeInTheDocument();
    expect(screen.getByText("Yours to fix")).toBeInTheDocument();
  });
});
