/**
 * ADMIN-12 · Plans & entitlements (IS-398, A7, D144). Hosted only.
 *
 * No real instance is hosted today, the same fact `pages/Plan.jsx` and
 * `AppFrame.jsx`'s `useHostedPlan` are built around — `GET /api/me/plan`
 * answers `{hosted: false}` everywhere that exists, which is why this section
 * is absent from Admin's index and from the Contents (`adminSections.js`,
 * `shell/useContents.js`) on every server today. A self-hoster who still
 * lands on this address — an old link, a bookmark from before self-hosting —
 * gets the drawing's own third state instead of a hard 404: "nothing to show,
 * so no section" (`lane7.html`'s `plansDoc`, the self-hosted shot).
 *
 * **A7's scope, not the whole drawing.** Only the four prices `/api/me/plan`
 * already reads (`PlanPricing`: a slot's monthly price, a credit block's price
 * and size, and credits per hour) are built here. The drawing's per-feature
 * credit table and the per-owner placeholder page have no storage and nothing
 * that charges them yet — a control nothing reads is a dead one (D36) — and
 * wait for #642.
 */

import { useState } from "react";
import { Banner, Busy, Button, Field, Form, FormActions, FormTwo, Section, useAsync, useLeaveGuard } from "../../ui/index.js";
import { fetchMyPlan } from "../../api/plan.js";
import { fetchPlanPricing, savePlanPricing } from "../../api/admin.js";
import { whyNot } from "../../utils/plainError.js";
import { readNumbers } from "../../utils/readNumber.js";
import { useUnsavedForm } from "../../hooks/useUnsavedForm.js";
import { AdminDoc } from "./AdminDoc.jsx";

const PRICE = { min: 0, whole: false };
const COUNT = { min: 0 };

function PricingForm({ pricing }) {
  const [form, setForm] = useState(() => ({
    slot_price_monthly: String(pricing.slot_price_monthly),
    credit_block_size: String(pricing.credit_block_size),
    credit_block_price: String(pricing.credit_block_price),
    credits_per_hour: String(pricing.credits_per_hour),
  }));
  const [dirty, settle] = useUnsavedForm(form);
  useLeaveGuard(dirty, "Plans & entitlements");
  const save = useAsync(async (body) => {
    const updated = await savePlanPricing(body);
    settle(form);
    return updated;
  });
  const [errors, setErrors] = useState({});
  const set = (key) => (e) => {
    const { value } = e.target;
    // "Saved" isn't true of a form edited since.
    if (save.status === "done") save.reset();
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((was) => ({ ...was, [key]: undefined }));
  };

  const submit = () => {
    const { values, errors: wrong } = readNumbers({
      slot_price_monthly: [form.slot_price_monthly, PRICE],
      credit_block_size: [form.credit_block_size, COUNT],
      credit_block_price: [form.credit_block_price, PRICE],
      credits_per_hour: [form.credits_per_hour, COUNT],
    });
    setErrors(wrong ?? {});
    if (!wrong) save.run(values);
  };

  return (
    <Form noValidate onSubmit={submit}>
      <Section first title="Prices">
        <Field
          label="A campaign slot"
          type="number"
          min="0"
          step="0.01"
          inputMode="decimal"
          value={form.slot_price_monthly}
          error={errors.slot_price_monthly}
          onChange={set("slot_price_monthly")}
          hint="A dollar amount, a month. Plan & billing shows this on every owner’s page."
        />
        <FormTwo>
          <Field
            label="AI credits: how many"
            type="number"
            min="0"
            step="1"
            inputMode="numeric"
            value={form.credit_block_size}
            error={errors.credit_block_size}
            onChange={set("credit_block_size")}
          />
          <Field
            label="AI credits: for how much"
            type="number"
            min="0"
            step="0.01"
            inputMode="decimal"
            value={form.credit_block_price}
            error={errors.credit_block_price}
            onChange={set("credit_block_price")}
          />
        </FormTwo>
        <Field
          label="Credits an hour"
          type="number"
          min="0"
          step="1"
          inputMode="numeric"
          value={form.credits_per_hour}
          error={errors.credits_per_hour}
          onChange={set("credits_per_hour")}
          hint="What an hour of recording and summarizing uses. Plan & billing works out how long a balance lasts from this."
        />
      </Section>

      {save.status === "done" && !Object.values(errors).some(Boolean) && (
        <Banner kind="quiet" title="Saved">
          Plan &amp; billing shows these prices from now. A change applies from each owner’s next bill; credits
          already bought keep their value.
        </Banner>
      )}
      {save.failed && (
        <Banner kind="warn" title="Not saved">
          {whyNot(save.error, "save the prices")} Nothing has changed.
        </Banner>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>
    </Form>
  );
}

export default function AdminPlans() {
  const plan = useAsync(fetchMyPlan, { immediate: true });
  const hosted = plan.status === "done" && Boolean(plan.result?.hosted);
  const pricing = useAsync(fetchPlanPricing, { immediate: true });

  return (
    <AdminDoc
      section="Plans & entitlements"
      lead="The slot and the credits: what every owner on this server pays for them."
    >
      {plan.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={plan.retry}>Try again</Button>} />
      ) : plan.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : !hosted ? (
        <p className="muted" style={{ margin: 0 }}>
          There is no Plans &amp; entitlements section on a self-hosted server: nobody is billed.
        </p>
      ) : pricing.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={pricing.retry}>Try again</Button>} />
      ) : pricing.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <PricingForm pricing={pricing.result} />
      )}
    </AdminDoc>
  );
}
