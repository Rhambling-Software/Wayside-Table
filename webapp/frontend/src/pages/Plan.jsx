/**
 * Plan & billing — what a hosted instance charges (HOME-7, D49, D71, #642).
 *
 * **No real instance is hosted yet**, so this page is reached only when
 * `GET /api/me/plan` says so: the frame asks once and shows the account
 * menu's row, the Contents entry and this route on the answer. Opened by hand
 * on a self-hosted Wayside Table it says so in plain words rather than drawing
 * an empty plan.
 *
 * Two things about it are the whole of D49's shape and are worth naming here,
 * because both are easy to undo by accident:
 *
 * 1. **Wayside Table never sees a card.** Buying credits and a first slot go to
 *    the payment provider's own page — a real navigation to a `checkout_url`
 *    the server hands back — and payment details, invoices and a failed
 *    payment are all dealt with there (IS-372, IS-374, IS-375). There is no
 *    card field here and there must never be one: that is what keeps card
 *    data out of this project's PCI scope.
 * 2. **Every price is read, never typed** (D71). The operator sets them in
 *    Admin → Plans & entitlements and they arrive in this response; a number
 *    written into this file would be a second place for the truth to live.
 *
 * Coming back from paying, the page believes the *server*, not the redirect
 * (IS-373): `?return=` says somebody is back, the plan's own `return` says
 * whether they paid, and where the two disagree the second wins.
 */

import { useCallback, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Choices,
  Doc,
  List,
  ListRow,
  Meter,
  Modal,
  Section,
  SectionBoundary,
  Stop,
  useAsync,
} from "../ui/index.js";
import { addSlot, buyCredits, fetchMyPlan, removeSlot } from "../api/plan.js";
import { PLAN_AND_BILLING, YOU } from "../vocabulary.js";
import "./You.css";

/** The blocks credits are sold in — the server's multiples of its block size. */
const BLOCKS = [5, 10, 20];

/**
 * "$4", "$8", "$4.50".
 *
 * Dollars because D49's provisional prices are, and because the one provider
 * anybody has drawn is Stripe's US account. A hosted instance in another
 * currency wants a `currency` in the plan response, which is a change to make
 * when there is one to make it for rather than a guess now.
 */
function money(amount) {
  const n = Number(amount) || 0;
  return `$${Number.isInteger(n) ? n : n.toFixed(2)}`;
}

/** "about 3½ hours of recording", or "about 38 minutes". */
function hours(credits, perHour) {
  if (!perHour || credits <= 0) return "none left";
  if (credits < perHour) return `about ${Math.round((credits / perHour) * 60)} minutes`;
  const h = Math.round((credits / perHour) * 2) / 2;
  return `about ${h} hours of recording`;
}

function day(at) {
  if (!at) return null;
  const when = new Date(at);
  if (Number.isNaN(when.getTime())) return null;
  return when.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

/* ── The banners across the top ───────────────────────────────────────────── */

function TopBanner({ plan, back, added, onBuy, onPortal }) {
  const credits = plan.credits ?? {};
  const payment = plan.payment;

  // A failed payment outranks everything: it is the one that takes the
  // campaigns read-only if nothing is done (IS-375).
  if (payment) {
    const until = day(payment.grace_until);
    return (
      <Banner
        kind="warn"
        title="Your last payment did not go through"
        actions={
          <Button variant="primary" onClick={onPortal}>
            Update your payment on {plan.provider?.name ?? "the provider"} ↗
          </Button>
        }
      >
        {plan.provider?.name ?? "The provider"} will try again, and has emailed you. Your
        campaigns carry on as they are{until ? ` until ${until}` : ""}; after that they
        become read-only — nothing is deleted, and export still works.
      </Banner>
    );
  }

  // Stripe sends people back before it confirms the payment, so the page waits
  // rather than claiming success (IS-373).
  if (back === "confirming") {
    return (
      <Busy>
        Confirming your payment with {plan.provider?.name ?? "the provider"}… your credits
        appear here in a moment.
      </Busy>
    );
  }
  if (back === "added") {
    return (
      <Banner kind="quiet" title={added ? `${added} credits added` : "Credits added"}>
        You have {credits.balance} now — {hours(credits.balance, credits.per_hour)}. The
        receipt is in your email.
      </Banner>
    );
  }
  if (back === "left") {
    return (
      <Banner kind="quiet" title="No payment was made">
        You left {plan.provider?.name ?? "the provider"}&rsquo;s page before paying.
        Nothing has changed.
      </Banner>
    );
  }

  const buy = (
    <Button variant="primary" onClick={onBuy}>
      Buy credits
    </Button>
  );
  if (credits.balance === 0) {
    const first = plan.credits?.used_this_month?.[0]?.name;
    return (
      <Banner kind="warn" title="Out of AI credits" actions={buy}>
        Recording and summaries are paused{first ? ` in ${first}` : ""} until you add
        more. Everything else works.
      </Banner>
    );
  }
  if (credits.per_hour && credits.balance < credits.per_hour) {
    return (
      <Banner kind="warn" title="Under an hour of recording left" actions={buy}>
        {credits.balance} credits.
      </Banner>
    );
  }
  return null;
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Plan() {
  const [params] = useSearchParams();
  const [ask, setAsk] = useState(null); // "buy" | "slot" | "remove"
  const [block, setBlock] = useState(null);
  const [keep, setKeep] = useState(null);

  // `immediate` runs on the next tick, after the first paint, and `retry` is
  // both "try again" and the refresh after a slot changes.
  const load = useAsync(fetchMyPlan, { immediate: true });
  const plan = load.result ?? null;
  const loading = load.status === "idle" || load.busy;
  const reload = load.retry;
  const close = useCallback(() => setAsk(null), []);

  const slots = plan?.slots;
  const credits = plan?.credits;
  const inUse = slots?.in_use ?? [];

  const blocks = useMemo(() => {
    if (!credits?.block_size) return [];
    return BLOCKS.map((n) => {
      const amount = credits.block_size * n;
      return {
        value: String(amount),
        title: `${amount.toLocaleString()} credits`,
        description: `${money(credits.price_per_block * n)} · ${hours(amount, credits.per_hour)}`,
      };
    });
  }, [credits]);

  // A real navigation, and off-site: this is the provider's page, and going
  // there through the router would keep a Wayside Table document open around a
  // payment form that is not ours.
  const leave = (url) => url && window.location.assign(url);

  const buy = useAsync(async (amount) => {
    const res = await buyCredits(Number(amount));
    leave(res?.checkout_url);
  });
  const add = useAsync(async () => {
    const res = await addSlot();
    if (res?.checkout_url) {
      leave(res.checkout_url);
      return;
    }
    close();
    reload();
  });
  const drop = useAsync(async (keeping) => {
    await removeSlot(keeping);
    close();
    reload();
  });

  if (loading) return <Busy>Loading your plan…</Busy>;

  if (load.failed || !plan) {
    return (
      <Doc className="qb qb-you" label={YOU} title={PLAN_AND_BILLING}>
        <Banner
          kind="warn"
          title="Your plan could not be loaded"
          actions={
            <Button size="sm" onClick={reload}>
              Try again
            </Button>
          }
        >
          Nothing has changed in it.
        </Banner>
      </Doc>
    );
  }

  // The self-hosted answer, which is every instance today. The page is not
  // linked to from anywhere here; somebody has typed the address.
  if (!plan.hosted) {
    return (
      <Doc className="qb qb-you">
        <Stop
          label={PLAN_AND_BILLING}
          voice="Nothing to pay here"
          plain="This Wayside Table is self-hosted, so there are no plans, no campaign slots and no AI credits — everything is unlimited and whoever runs the server pays for the server."
          actions={
            // A page's own link is a `Link`: the frame routes the chrome's
            // anchors and deliberately leaves the Book's alone.
            <Link className="btn btn--primary" to="/profile">
              Back to Profile
            </Link>
          }
        />
      </Doc>
    );
  }

  const back = plan.return ?? params.get("return");
  const added = params.get("credits");
  const provider = plan.provider?.name ?? "the provider";
  const perMonth = money(slots?.price_monthly ?? 0);
  const nextTotal = money((slots?.price_monthly ?? 0) * ((slots?.count ?? 0) + 1));
  const afterDrop = money((slots?.price_monthly ?? 0) * Math.max(0, (slots?.count ?? 1) - 1));
  const free = slots?.free ?? 0;
  const meterMax = Math.max(credits?.balance ?? 0, (credits?.block_size ?? 60) * 20);

  const openSlot = () => {
    setAsk("slot");
  };
  const openRemove = () => {
    setKeep(free > 0 ? null : (inUse[0]?.campaign_id ?? null));
    setAsk("remove");
  };
  const openBuy = () => {
    setBlock(blocks[1]?.value ?? blocks[0]?.value ?? null);
    setAsk("buy");
  };

  return (
    <Doc className="qb qb-you" label={YOU} title={PLAN_AND_BILLING}>
      <TopBanner
        plan={plan}
        back={back}
        added={added}
        onBuy={openBuy}
        onPortal={() => leave(plan.provider?.portal_url)}
      />

      <Section
        id="plan-slots"
        first
        title="Campaign slots"
        head={<span className="faint">{perMonth} a month each</span>}
      >
        <SectionBoundary name="Campaign slots">
          {slots?.count ? (
            <>
              <p>
                <span className="price">
                  {slots.count} {slots.count === 1 ? "slot" : "slots"}
                </span>{" "}
                <span className="muted">
                  · {money(slots.monthly_total)} a month ·{" "}
                  {plan.payment
                    ? `the payment due ${day(plan.payment.failed_at)} did not go through`
                    : slots.next_payment_at
                      ? `next payment ${day(slots.next_payment_at)}`
                      : "nothing due"}
                </span>
              </p>
              <List style={{ maxWidth: "44rem" }}>
                {inUse.map((use) => (
                  <ListRow
                    key={use.campaign_id}
                    title={use.name}
                    sub={use.role_line}
                    end={<Chip>In use</Chip>}
                  />
                ))}
                {Array.from({ length: free }, (_, i) => (
                  <ListRow
                    key={`free-${i}`}
                    title={<span className="faint">A free slot</span>}
                    sub="Ready for a new campaign"
                  />
                ))}
              </List>
              <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
                <Button size="sm" onClick={openSlot}>
                  Add a slot
                </Button>
                <Button size="sm" variant="ghost" onClick={openRemove}>
                  Remove a slot
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => leave(plan.provider?.portal_url)}
                >
                  Payment details and invoices ↗
                </Button>
              </div>
            </>
          ) : (
            <>
              <p>
                <span className="price">No slots yet</span>{" "}
                <span className="muted">· nothing to pay</span>
              </p>
              <p className="muted">
                A campaign needs a slot. Add one to start your first, or accept an offer
                to own one.
              </p>
              <div className="row-wrap">
                <Button variant="primary" onClick={openSlot}>
                  Add a slot
                </Button>
              </div>
            </>
          )}
          <p className="form__hint">
            Payments are handled by {provider}. Wayside Table never sees or keeps your card.
          </p>
        </SectionBoundary>
      </Section>

      <Section
        id="plan-credits"
        title="AI credits"
        head={
          <span className="faint">
            {money(credits?.price_per_block ?? 0)} for {credits?.block_size ?? 0}
          </span>
        }
      >
        <SectionBoundary name="AI credits">
          <p>
            <span className="price">{credits?.balance ?? 0} credits</span>{" "}
            <span className="muted">· {hours(credits?.balance ?? 0, credits?.per_hour)}</span>
          </p>
          <Meter
            value={credits?.balance ?? 0}
            max={meterMax}
            label={`${credits?.balance ?? 0} credits left`}
          />
          <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
            <Button size="sm" variant={plan.payment ? "default" : "primary"} onClick={openBuy}>
              Buy credits
            </Button>
          </div>

          <h3>Used this month</h3>
          {credits?.used_this_month?.length ? (
            <List style={{ maxWidth: "44rem" }}>
              {credits.used_this_month.map((use) => (
                <ListRow
                  key={use.campaign_id}
                  title={use.name}
                  sub={use.line}
                  end={`${use.credits} credits`}
                />
              ))}
            </List>
          ) : (
            <p className="muted">Nothing yet this month.</p>
          )}
          <p className="form__hint">A campaign using its own AI keys uses no credits.</p>

          <h3>What things cost</h3>
          <List style={{ maxWidth: "44rem" }}>
            {(credits?.costs ?? []).map((cost) => (
              <ListRow
                key={cost.label}
                title={cost.label}
                end={`${cost.credits} ${cost.credits === 1 ? "credit" : "credits"}`}
              />
            ))}
          </List>
        </SectionBoundary>
      </Section>

      {/* ── Buying credits, in blocks (IS-364) ───────────────────────────── */}
      <Modal
        open={ask === "buy"}
        onClose={close}
        title="Buy AI credits"
        actions={
          <>
            <Button onClick={close}>Cancel</Button>
            <Button variant="primary" busy={buy.busy} onClick={() => buy.run(block)}>
              Continue to payment ↗
            </Button>
          </>
        }
      >
        <Choices
          legend="How many?"
          name="credit-block"
          value={block}
          onChange={setBlock}
          options={blocks}
        />
        <p className="form__hint">
          You pay on {provider}&rsquo;s page, then come back here. Wayside Table never sees
          your card.
        </p>
        {buy.failed && (
          <Banner kind="warn" title="The payment page could not be opened">
            Nothing has been charged. Try again in a moment.
          </Banner>
        )}
      </Modal>

      {/* ── A slot: the first goes out to pay, a later one only asks ─────── */}
      {slots?.count ? (
        <Modal
          open={ask === "slot"}
          onClose={close}
          tier="confirm"
          title="Add a slot?"
          consequence={`${perMonth} a month more, from today: ${nextTotal} a month in all. ${provider} charges the payment details it holds for you, and this month only for the days left in it.`}
          confirmLabel="Add the slot"
          busy={add.busy}
          onConfirm={() => add.run()}
        />
      ) : (
        <Modal
          open={ask === "slot"}
          onClose={close}
          title="Add your first slot"
          actions={
            <>
              <Button onClick={close}>Cancel</Button>
              <Button variant="primary" busy={add.busy} onClick={() => add.run()}>
                Continue to payment ↗
              </Button>
            </>
          }
        >
          <p>
            {perMonth} a month. There is nothing at {provider} for you yet, so this goes
            to its page to pay; the slot is ready as soon as the payment is confirmed,
            and you come back here.
          </p>
          <p className="form__hint">Wayside Table never sees or keeps your card.</p>
        </Modal>
      )}

      {/* ── Removing one: a choice only when every slot is in use (IS-194) ─ */}
      {free > 0 ? (
        <Modal
          open={ask === "remove"}
          onClose={close}
          tier="confirm"
          title="Remove a slot?"
          consequence={`One of your slots is free, so no campaign is affected. From your next bill: ${afterDrop} a month.`}
          confirmLabel="Remove the slot"
          busy={drop.busy}
          onConfirm={() => drop.run(inUse.map((u) => u.campaign_id))}
        />
      ) : (
        <Modal
          open={ask === "remove"}
          onClose={close}
          title="Remove a slot"
          actions={
            <>
              <Button onClick={close}>Cancel</Button>
              <Button
                variant="primary"
                busy={drop.busy}
                onClick={() => drop.run(keep ? [keep] : [])}
              >
                Remove the slot
              </Button>
            </>
          }
        >
          <p>
            {inUse.length === 2 ? "Both your slots are" : "All your slots are"} in use, so
            one campaign has to stop being active. It becomes read-only: nothing is
            deleted, everyone can still read it, and export still works. Add a slot again
            and it picks up where it was.
          </p>
          <Choices
            legend="Which stays active?"
            name="keep-active"
            value={keep}
            onChange={setKeep}
            options={inUse.map((use) => ({
              value: use.campaign_id,
              title: use.name,
              description: use.role_line,
            }))}
          />
          <p className="form__hint">From your next bill: {afterDrop} a month.</p>
        </Modal>
      )}
    </Doc>
  );
}
