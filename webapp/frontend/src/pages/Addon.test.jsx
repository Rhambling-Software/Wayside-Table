/** The box an add-on draws its pages in (#1143). */

import { useEffect } from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router";
import Addon from "./Addon.jsx";

const api = vi.hoisted(() => ({ fetchAddon: vi.fn() }));
vi.mock("../api/addon.js", () => api);
const load = vi.hoisted(() => ({ loadScript: vi.fn(), addStyle: vi.fn() }));
vi.mock("../addonScript.js", () => load);
const look = vi.hoisted(() => ({ theme: "light" }));
vi.mock("../hooks/useTheme.jsx", () => ({ useTheme: () => look }));
vi.mock("./NotFound.jsx", () => ({ default: () => <p>Not found</p> }));

const THINGS = { slot: "account", path: "things", label: "Your things" };
const nav = vi.hoisted(() => ({ go: null }));
function Go() {
  const navigate = useNavigate();
  useEffect(() => {
    nav.go = navigate;
  }, [navigate]);
  return null;
}
const draw = (at) =>
  render(
    <MemoryRouter initialEntries={[at]}>
      <Go />
      <Routes>
        <Route path="/addon/*" element={<Addon />} />
        <Route path="*" element={<p>Somewhere else</p>} />
      </Routes>
    </MemoryRouter>,
  );

let page;
beforeEach(() => {
  vi.clearAllMocks();
  look.theme = "light";
  api.fetchAddon.mockResolvedValue({ pages: [THINGS], script: "/api/addon/ui/index.js?v=1", style: "/s.css" });
  page = { update: vi.fn(), unmount: vi.fn() };
  load.loadScript.mockResolvedValue({
    mount: vi.fn((element, props) => {
      element.textContent = `Drawn: ${props.path}`;
      return page;
    }),
  });
});

it("draws the page, and tells it when the address changes and when it is left", async () => {
  draw("/addon/things");
  expect(await screen.findByText("Drawn: things")).toBeInTheDocument();
  expect(load.addStyle).toHaveBeenCalledWith("/s.css");
  await waitFor(() => expect(screen.queryByText("Loading…")).not.toBeInTheDocument());
  await act(() => nav.go("/addon/things/7"));
  expect(page.update).toHaveBeenLastCalledWith(expect.objectContaining({ path: "things/7", theme: "light" }));
  expect(page.unmount).not.toHaveBeenCalled();
  await act(() => nav.go("/elsewhere"));
  expect(page.unmount).toHaveBeenCalledTimes(1);
});

it("mounts again for a script that takes no updates", async () => {
  const mount = vi.fn((element, { path }) => void (element.textContent = path));
  load.loadScript.mockResolvedValue({ mount });
  draw("/addon/things");
  await screen.findByText("things");
  await act(() => nav.go("/addon/things/7"));
  expect(await screen.findByText("things/7")).toBeInTheDocument();
  expect(load.loadScript).toHaveBeenLastCalledWith(expect.any(String), 0);
});

it("lets the script go to the app's own pages", async () => {
  let props;
  load.loadScript.mockResolvedValue({ mount: (_element, given) => void (props = given) });
  draw("/addon/things");
  await waitFor(() => expect(props).toBeTruthy());
  await act(() => props.navigate("/profile"));
  expect(screen.getByText("Somewhere else")).toBeInTheDocument();
});

it("says when the script can't be loaded, and tries again", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  load.loadScript.mockRejectedValueOnce(new Error("404"));
  draw("/addon/things");
  expect(await screen.findByText("Wayside Table couldn’t load this page.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Drawn: things")).toBeInTheDocument();
  expect(load.loadScript).toHaveBeenLastCalledWith(expect.any(String), 1);
});

it.each(["/addon/other", "/addon/thingsandmore", "/addon"])("has no page at %s", async (at) => {
  draw(at);
  expect(await screen.findByText("Not found")).toBeInTheDocument();
  expect(load.loadScript).not.toHaveBeenCalled();
});

it("has no page at all without an add-on", async () => {
  api.fetchAddon.mockRejectedValue(new Error("down"));
  draw("/addon/things");
  expect(await screen.findByText("Not found")).toBeInTheDocument();
});
