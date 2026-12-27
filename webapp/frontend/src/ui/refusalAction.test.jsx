/** The link an add-on's refusal can bring (#1143), wherever the refusal is drawn. */

import { render, screen } from "@testing-library/react";
import { Banner, InlineError } from "./index.js";
import { request } from "../api/client.js";
import { whyNot } from "../utils/plainError.js";

const refuse = async (body, status = 409) => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));
  return request("/api/campaigns", { method: "POST" }).catch((error) => error);
};
const FULL = "Dana’s plan has room for 2 campaigns.";
const refusal = (action, detail = FULL) => ({ detail, code: "addon.refused", action });
afterEach(() => vi.unstubAllGlobals());

it("is beside the sentence, in an error or a banner", async () => {
  const error = await refuse(refusal({ label: "See options", href: "/addon/plan" }));
  const { rerender } = render(<InlineError>{whyNot(error, "make the campaign")}</InlineError>);
  expect(screen.getByRole("alert")).toHaveTextContent(FULL);
  expect(screen.getByRole("link", { name: "See options" })).toHaveAttribute("href", "/addon/plan");
  rerender(<Banner kind="warn" title="It didn’t start">Not recorded: {error.message}</Banner>);
  expect(screen.getByRole("link", { name: "See options" })).toBeInTheDocument();
  rerender(<InlineError>Something else went wrong.</InlineError>);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it.each(["https://evil.example/", "//evil.example", "/\\evil.example", "/\t/evil.example", "javascript:alert(1)", undefined])(
  "never leads off this server: %s",
  async (href) => {
    const error = await refuse(refusal({ label: "See options", href }, `No room left (${href}).`));
    render(<InlineError>{error.message}</InlineError>);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  },
);

it("goes with its own sentence only", async () => {
  await refuse(refusal({ label: "See options", href: "/addon/plan" }, "No room"));
  await refuse(refusal({ label: "See options", href: "/addon/plan" }, "..."));
  const { rerender } = render(<InlineError>No roommates found. Try again.</InlineError>);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  rerender(<InlineError>There is No room here.</InlineError>);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  rerender(<InlineError>It didn’t start. No room. Try again.</InlineError>);
  expect(screen.getByRole("link", { name: "See options" })).toBeInTheDocument();
});

it("is only an add-on's", async () => {
  const error = await refuse({ detail: "Not now, thank you.", action: { label: "Go", href: "/x" } });
  render(<InlineError>{error.message}</InlineError>);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
