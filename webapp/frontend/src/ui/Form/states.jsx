import { Form, FormActions, FormTwo } from "./index.jsx";
import { Button } from "../Button/index.jsx";
import { Field } from "../Field/index.jsx";

export default {
  title: "Form",
  blurb: "The column a form's rows sit in, and the row of actions at its foot.",
  states: [
    {
      name: "A form",
      render: () => (
        <Form>
          <Field label="Name" defaultValue="Tidewater Nights" />
          <Field
            label="When, roughly"
            defaultValue="Sat 4 Oct, afternoon"
            hint="Pencilled in, not fixed: the table can still move it."
          />
          <FormActions>
            <Button size="lg" variant="primary">
              Create the campaign
            </Button>
            <Button size="lg" variant="ghost">
              Cancel
            </Button>
          </FormActions>
        </Form>
      ),
    },
    {
      name: "Two up",
      note: "Fields that belong side by side; one column when there is no room.",
      render: () => (
        <Form>
          <FormTwo>
            <Field label="From" placeholder="Start date" />
            <Field label="Until" placeholder="End date" />
          </FormTwo>
        </Form>
      ),
    },
    {
      name: "Busy, and a control that says why it cannot",
      render: () => (
        <FormActions>
          <Button variant="primary" busy>
            Creating…
          </Button>
          <Button variant="ghost" why="Wait for the campaign to be created.">
            Cancel
          </Button>
        </FormActions>
      ),
    },
  ],
};
