import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Form, FormActions, FormTwo } from "./index.jsx";
import { Field } from "../Field/index.jsx";

describe("Form", () => {
  it("submits on Enter in a field, without navigating", async () => {
    const onSubmit = vi.fn();
    render(
      <Form onSubmit={onSubmit}>
        <Field label="Name" />
      </Form>,
    );
    await userEvent.type(screen.getByLabelText("Name"), "Tidewater Nights{Enter}");
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0].defaultPrevented).toBe(true);
  });

  it("is a real form element", () => {
    const { container } = render(<Form />);
    expect(container.querySelector("form")).toHaveClass("form");
  });

  it("draws the two-up row and the actions row", () => {
    render(
      <Form>
        <FormTwo>
          <Field label="From" />
          <Field label="Until" />
        </FormTwo>
        <FormActions>
          <button type="submit">Save</button>
        </FormActions>
      </Form>,
    );
    expect(document.querySelector(".form__two")).toBeInTheDocument();
    expect(document.querySelector(".form__acts")).toBeInTheDocument();
  });
});
