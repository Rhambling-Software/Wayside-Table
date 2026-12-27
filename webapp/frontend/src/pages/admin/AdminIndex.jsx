/**
 * Admin's index (§2.1, `GET /api/admin/overview`, #855) — grouped by what each
 * section is for, each with a status line, so the failed backup and the open
 * notice are the first things seen.
 *
 * D142's leftovers box and D141's offer banner sit above the groups: the
 * server's own state, not any one section's business.
 */

import { Link, Navigate, useSearchParams } from "react-router";
import { Banner, Busy, Button, Icon, InlineError, useAsync } from "../../ui/index.js";
import { adminSection, adminSectionForTab } from "../../shell/adminSections.js";
import { adminStepHref, setupStep } from "../../firstRun.js";
import {
  acceptServerOwnershipOffer,
  declineServerOwnershipOffer,
  fetchAdminOverview,
  fetchServerOwner,
} from "../../api/admin.js";
import { fetchMyPlan } from "../../api/plan.js";
import { whyNot } from "../../utils/plainError.js";
import { addonHref, useAddon } from "../../hooks/useAddon.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { AdminDoc } from "./AdminDoc.jsx";

/** The groups the drawing sorts the sections into (§2.1). A section
 *  not built yet (`adminSections.js`) is simply absent from its group, the
 *  same rule `settingsSections.js` follows — never a dead row (D36). Plans &
 *  entitlements is filtered a second way below (`hostedOnly`): it is
 *  `built: true` on every server, but only a hosted one ever shows it. */
const GROUPS = [
  ["This server", ["about", "plans"]],
  ["People and campaigns", ["users", "campaigns"]],
  ["Keeping things", ["recording", "files", "backup", "import"]],
  ["Content", ["packs", "notices"]],
  ["AI and delivery", ["ai", "usage", "discord", "email"]],
  ["Watching it", ["health", "audit"]],
];

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** One section's status line, from the one overview read (§3.1). Absent
 *  (`undefined`) draws nothing rather than an empty span. */
function statusFor(id, o) {
  switch (id) {
    case "about":
      return o.owner_name ? `Run by ${o.owner_name}` : "No contact yet";
    case "users":
      return `${plural(o.user_count, "person", "people")} · ${plural(o.admin_count, "administrator")}`;
    case "campaigns":
      return (
        <>
          {plural(o.campaign_count, "campaign")}
          {o.campaign_failing_count > 0 && (
            <>
              {" · "}
              <span className="bad">
                {plural(o.campaign_failing_count, "campaign")} not getting its Discord posts
              </span>
            </>
          )}
        </>
      );
    case "recording":
      return (
        <>
          {plural(o.recordings_on_disk, "recording")} on disk
          {o.recordings_failed > 0 && <span className="bad"> · {o.recordings_failed} failed</span>}
        </>
      );
    case "backup":
      if (!o.last_backup_status) return "Never run";
      if (o.last_backup_status === "failed") return <span className="bad">Last backup failed</span>;
      return o.last_backup_at
        ? `Last backup ${new Date(o.last_backup_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })}`
        : "Backed up";
    case "packs": {
      const bits = [plural(o.pack_count, "pack")];
      if (o.pack_failed_count > 0) bits.push(<span className="bad">{o.pack_failed_count} failed</span>);
      if (o.pack_importing_count > 0) bits.push(`${o.pack_importing_count} importing`);
      return bits.reduce((acc, b, i) => (i === 0 ? [b] : [...acc, " · ", b]), []);
    }
    case "notices":
      return o.open_notices > 0 ? <span className="bad">{plural(o.open_notices, "notice")} open</span> : "Nothing open";
    case "ai": {
      const gaps = Object.values(o.ai_gap_counts ?? {}).reduce((a, b) => a + b, 0);
      const both = o.asr_configured && o.llm_configured;
      return (
        <>
          {both ? "Both set up" : o.asr_configured || o.llm_configured ? "1 set up" : "Not set up"}
          {gaps > 0 && ` · ${plural(gaps, "thing")} worth knowing`}
        </>
      );
    }
    case "usage":
      return `${plural(o.usage_runs_this_month, "run")} this month`;
    case "discord":
      if (o.bot_reachable === null) return "Not set up";
      if (o.bot_reachable === false) return <span className="bad">Not answering</span>;
      return o.bot_key_ok === false ? <span className="bad">Answered, but the key doesn’t match</span> : "The bot is connected";
    case "email":
      return o.email_configured ? `Sending from ${o.email_from_address}` : "Not set up";
    case "health":
      if (o.any_secret_unreadable) return <span className="bad">A secret can’t be read</span>;
      // The overview knows only these two things (#1680): a stuck task is for
      // the page itself to report.
      return o.ai_queue_backed_up ? "Work is waiting for the AI" : "Every secret can be read";
    case "audit":
      return `${o.audit_total.toLocaleString()} entries`;
    default:
      return undefined;
  }
}

/** D141: "Dana is offering you this server", accept or decline. Shown only to
 *  the recipient — the owner sees their own open offer on Users instead
 *  (IS-397's "Hand the server on…"), not this banner. */
function OwnerOffer({ offer, ownerName, onResolved }) {
  const { user } = useAuth();
  const accept = useAsync(async () => {
    await acceptServerOwnershipOffer(offer.id);
    onResolved();
  });
  const decline = useAsync(async () => {
    await declineServerOwnershipOffer(offer.id);
    onResolved();
  });
  if (!user || offer.to_user_id !== user.id) return null;
  return (
    <div className="offerbox">
      <Banner
        kind="warn"
        // The offer's own `from_user_id` is who is offering — but the offer
        // has not resolved yet, so the overview's still-current `owner_name`
        // names the same person without a second request.
        title={ownerName ? `${ownerName} is offering you this server` : "You have been offered this server"}
        actions={
          <>
            <Button size="sm" variant="primary" busy={accept.busy} onClick={() => accept.run()}>
              Accept
            </Button>
            <Button size="sm" busy={decline.busy} onClick={() => decline.run()}>
              Decline
            </Button>
          </>
        }
      >
        Only another administrator can be offered it. Accepting makes you its owner; declining changes nothing.
      </Banner>
      {(accept.failed || decline.failed) && (
        <InlineError>
          {accept.failed ? whyNot(accept.error, "accept the offer") : whyNot(decline.error, "decline the offer")}
        </InlineError>
      )}
    </div>
  );
}

/**
 * D142: what setting up skipped, above the groups — quiet, not a warning, and
 * gone once each step is finished here (D70). Filtered through the
 * frontend's own `firstRun.js`, not the API's `section` field: two steps —
 * confirming who you are, and the key's checkbox — are only ever asked in
 * the wizard, and nothing in Admin does them, so a skip of either is not
 * listed here (the same filter the legacy `SetupWaiting` banner applied).
 */
function Leftovers({ steps }) {
  const rows = steps.map((s) => setupStep(s.step)).filter((step) => step && adminStepHref(step.id));
  if (!rows.length) return null;
  return (
    <div className="leftovers">
      <p style={{ margin: 0 }}>
        <b>Setting this server up skipped {plural(rows.length, "step")}.</b> Finish them here, any time.
      </p>
      <ul>
        {rows.map((step) => (
          <li key={step.id}>
            <Link to={adminStepHref(step.id)}>Set up {step.short}</Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function AdminIndex() {
  // `/admin?tab=x` redirects to its section (R1-8 published those addresses;
  // paths are contracts, build plan §2.4). `bot` is ambiguous — it fed both
  // AI models and Discord — and goes to AI models per §2.1; an unknown tab
  // falls through to the index itself rather than guessing.
  const [params] = useSearchParams();
  const tab = params.get("tab");
  const target = tab ? adminSectionForTab(tab) : null;

  const overview = useAsync(fetchAdminOverview, { immediate: !target });
  const owner = useAsync(fetchServerOwner, { immediate: !target });
  // Whether this instance bills anybody (A7, D144) — the same fact
  // `AppFrame.jsx`'s `useHostedPlan` reads, asked here too because the index
  // is reached straight from the account menu as well as through the shell.
  // Failure reads as `false`, the safe answer every real instance gives today.
  const plan = useAsync(fetchMyPlan, { immediate: !target });
  const added = useAddon().pages.filter((page) => page.slot === "admin");
  const hosted = plan.status === "done" && Boolean(plan.result?.hosted);

  if (target) return <Navigate to={`/admin/${target.id}`} replace />;

  const reload = () => {
    overview.run();
    owner.run();
  };

  return (
    <AdminDoc index lead="About this server, not any one campaign. Only its administrators see it.">
      {owner.status === "done" && owner.result.open_offer && (
        <OwnerOffer offer={owner.result.open_offer} ownerName={owner.result.owner_name} onResolved={reload} />
      )}

      {overview.failed && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load this server’s status"
          actions={
            <Button size="sm" onClick={overview.retry}>
              Try again
            </Button>
          }
        >
          Its sections are all still reachable below.
        </Banner>
      )}

      {overview.status === "done" && <Leftovers steps={overview.result.skipped_setup_steps} />}

      {overview.status !== "done" && !overview.failed ? (
        <Busy>Loading…</Busy>
      ) : (
        GROUPS.map(([label, ids]) => {
          const rows = ids.map((id) => adminSection(id)).filter((s) => s && s.built && (!s.hostedOnly || hosted));
          if (!rows.length) return null;
          return (
            <div key={label}>
              <h2 className="setgroup">{label}</h2>
              <nav className="setnav" aria-label={label}>
                {rows.map((s) => (
                  <Link key={s.id} className="setnav__row" to={`/admin/${s.id}`}>
                    <Icon name={s.icon} />
                    <span className="setnav__main">
                      <span className="setnav__name">{s.label}</span>
                      <span className="setnav__sum">{s.summary}</span>
                    </span>
                    {overview.status === "done" && (
                      <span className="setnav__st">{statusFor(s.id, overview.result)}</span>
                    )}
                  </Link>
                ))}
              </nav>
            </div>
          );
        })
      )}

      {added.length > 0 && (
        <div>
          <h2 className="setgroup">Added to this server</h2>
          <nav className="setnav" aria-label="Added to this server">
            {added.map((page) => (
              <Link key={page.path} className="setnav__row" to={addonHref(page)}>
                <Icon name="owner" />
                <span className="setnav__main">
                  <span className="setnav__name">{page.label}</span>
                </span>
              </Link>
            ))}
          </nav>
        </div>
      )}
    </AdminDoc>
  );
}
