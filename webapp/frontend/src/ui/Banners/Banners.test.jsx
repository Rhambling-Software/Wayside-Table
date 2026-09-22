import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Banners } from "./index.jsx";

const noGm = { id: "noGm", kind: "warn", name: "nobody is GM", title: "This campaign has no GM", desc: "Nobody can schedule sessions until someone is." };
const discord = { id: "discord", kind: "warn", name: "Discord is not receiving notices", title: "Discord is not receiving this campaign’s notices", desc: "The channel was not found." };
const offer = { id: "offer", kind: "gm", name: "an ownership offer for you", title: "Dana has offered you this campaign", desc: "The offer expires on 23 September." };
const pending = { id: "pending", kind: "quiet", name: "your ownership offer to Priya", title: "You have offered this campaign to Priya", desc: "Waiting for her to accept." };

describe("Banners", () => {
  it("is nothing when there is nothing to say", () => {
    const { container } = render(<Banners items={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it("one condition is just the banner, with no fold", () => {
    render(<Banners items={[noGm]} />);
    expect(screen.getByRole("alert")).toHaveTextContent("This campaign has no GM");
    expect(screen.queryByRole("button", { name: /Also:/ })).toBeNull();
  });

  it("shows the worst one, whatever order it arrived in", () => {
    render(<Banners items={[pending, offer, noGm]} />);
    expect(screen.getByText("This campaign has no GM")).toBeInTheDocument();
    expect(screen.queryByText("Dana has offered you this campaign")).toBeNull();
    expect(screen.queryByText("You have offered this campaign to Priya")).toBeNull();
  });

  it("keeps the order it was given between two of the same kind", () => {
    render(<Banners items={[discord, noGm]} />);
    expect(screen.getByText("Discord is not receiving this campaign’s notices")).toBeInTheDocument();
    expect(screen.queryByText("This campaign has no GM")).toBeNull();
  });

  it("lets a condition outrank its own kind", () => {
    const archived = { id: "archived", kind: "quiet", rank: 0, name: "this campaign is archived", title: "This campaign is archived", desc: "Everything in it is kept." };
    render(<Banners items={[noGm, archived]} />);
    expect(screen.getByText("This campaign is archived")).toBeInTheDocument();
    expect(screen.queryByText("This campaign has no GM")).toBeNull();
  });

  it("names what is folded behind it rather than counting it", () => {
    render(<Banners items={[noGm, discord, pending]} />);
    const more = screen.getByRole("button", { expanded: false });
    expect(more).toHaveTextContent("Also: Discord is not receiving notices; your ownership offer to Priya");
    expect(more).toHaveClass("banner__more");
  });

  it("falls back to a banner's title when it has no short name", () => {
    render(<Banners items={[noGm, { ...discord, name: undefined }]} />);
    expect(screen.getByRole("button", { expanded: false })).toHaveTextContent(
      "Also: Discord is not receiving this campaign’s notices",
    );
  });

  it("opens the rest, and folds them back", async () => {
    render(<Banners items={[noGm, discord, pending]} />);
    await userEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText("Discord is not receiving this campaign’s notices")).toBeInTheDocument();
    expect(screen.getByText("You have offered this campaign to Priya")).toBeInTheDocument();

    const fold = screen.getByRole("button", { expanded: true });
    expect(fold).toHaveTextContent("Fold the other 2 back");
    await userEvent.click(fold);
    expect(screen.queryByText("You have offered this campaign to Priya")).toBeNull();
  });
});
