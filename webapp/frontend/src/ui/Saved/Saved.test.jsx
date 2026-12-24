import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { Saved } from "./index.jsx";

it("is a live region before there is anything to say, and the same one after (#1686)", () => {
  const { rerender } = render(<Saved show={false} />);
  const region = screen.getByRole("status");
  expect(region).toBeEmptyDOMElement();
  rerender(<Saved show />);
  expect(screen.getByRole("status")).toBe(region);
  expect(region).toHaveTextContent("Saved.");
});
