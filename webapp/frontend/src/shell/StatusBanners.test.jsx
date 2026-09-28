import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StatusBanners } from "./StatusBanners.jsx";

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
  });

  it("draws nothing while online with no update waiting", () => {
    const { container } = render(<StatusBanners />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says so while offline (EX-053)", () => {
    online.value = false;
    render(<StatusBanners />);
    expect(screen.getByRole("alert")).toHaveTextContent("You are offline");
  });

  it("offers a quiet Reload once an update is waiting (D13, EX-054)", async () => {
    update.ready = true;
    const user = userEvent.setup();
    render(<StatusBanners />);

    expect(screen.getByText("Quest Board has been updated")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reload" }));
    expect(update.reload).toHaveBeenCalled();
  });

  it("shows both at once when offline with an update waiting", () => {
    online.value = false;
    update.ready = true;
    render(<StatusBanners />);
    expect(screen.getByRole("alert")).toHaveTextContent("You are offline");
    expect(screen.getByText("Quest Board has been updated")).toBeInTheDocument();
  });
});
