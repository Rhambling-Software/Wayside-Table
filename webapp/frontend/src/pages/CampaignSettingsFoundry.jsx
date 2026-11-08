/**
 * Settings → Foundry (CAMP-16, #5, #6): pairing a Foundry world with the
 * campaign, with Quest Board's own Foundry module.
 *
 * Lane 2b drew four states of one page: not paired; a code made; paired and
 * connected, as the owner sees it; paired with the world closed, as a GM who
 * is not the owner sees it. There is no address and no key (D333): the module
 * connects out from the GM's open world, and the GM types a one-time code into
 * Foundry once.
 *
 * **The status is polled**, every 15 seconds while the page is visible, so
 * Connected and Not connected follow the world being opened and closed. A
 * hidden tab stops asking and asks once when it comes back. A poll that fails
 * keeps what is on screen rather than replacing it with an error.
 *
 * **Who may remove whom (D336):** the owner may remove any GM, a GM only the
 * ones whose code they made. The server decides (403); this page just does
 * not offer what it would refuse. A GM row's "Holds the link" and "Waiting"
 * come from comparing `link.holder.foundry_user_name` with the row.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import {
  Busy,
  Button,
  Icon,
  InlineError,
  Modal,
  Section,
  SectionBoundary,
  useAsync,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { plainError } from "../utils/plainError.js";
import { agoText } from "./discussions/talk.js";
import { fetchFoundry, makePairingCode, removeFoundryGm, unpairFoundry } from "../api/foundry.js";
import "./CampaignSettingsFoundry.css";

// ac-030, approved: what unpairing does. Shown in the band and in its confirm.
const UNPAIR_SAYS =
  "Every GM’s pairing goes, and Foundry stops hearing from Quest Board until the world is paired again. Nothing in Foundry is deleted.";

const SECTION = settingsSection("foundry");
const LEAD =
  "Pair a Foundry world with this campaign, so what you prepare here can go straight to your table there.";
const POLL_MS = 15000;

/** "ABCD-EFGH" as a screen reader should say it: "A B C D, E F G H". */
export function spellCode(code) {
  return String(code ?? "")
    .split("-")
    .map((half) => half.split("").join(" "))
    .join(", ");
}

const dayOf = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // A refused clipboard is not worth a message: the text is on screen and
    // selectable, which is the fallback anyway.
  }
}

/* ── Step 1: the module ───────────────────────────────────────────────────── */

function Install({ url }) {
  return (
    <Section
      first
      title={
        <>
          <Icon name="add" /> 1. Add the Quest Board module to Foundry
        </>
      }
    >
      <p className="muted fdy__say">
        In Foundry’s setup screen, open Add-on Modules, choose Install Module, and paste this link
        into Manifest URL. It is this server’s own copy, so it always matches this version of Quest
        Board.
      </p>
      <div className="row-wrap" style={{ marginTop: "var(--sp-2)" }}>
        <input
          className="field fdy__url"
          readOnly
          value={url}
          aria-label="Manifest URL"
          onFocus={(e) => e.target.select()}
        />
        <Button aria-label="Copy the manifest link" onClick={() => copyText(url)}>
          Copy
        </Button>
      </div>
      <p className="faint fdy__note">
        Then turn it on in your world’s Manage Modules. It needs Foundry 14.
      </p>
    </Section>
  );
}

/* ── Step 2, and "Pair another GM": a code ────────────────────────────────── */

function Code({ campaignId, again, first = false }) {
  const make = useAsync(() => makePairingCode(campaignId));
  const code = make.status === "done" ? make.result?.code : null;
  const failure = plainError(
    make.error,
    "Could not make a pairing code just now. Try again in a moment.",
  );

  return (
    <Section
      first={first}
      title={
        <>
          <Icon name="invite" /> {again ? "Pair another GM" : "2. Pair your world"}
        </>
      }
    >
      {code ? (
        <>
          <p className="muted fdy__say">
            In Foundry, open Game Settings, then Quest Board, and type this code.
          </p>
          <p className="fdy__code" role="img" aria-label={`Pairing code ${spellCode(code)}`}>
            {code}
          </p>
          <p className="faint fdy__note">
            It works once, for the next 10 minutes. Each GM who opens the world pairs once, with
            their own code.
          </p>
          <div className="row-wrap" style={{ marginTop: "var(--sp-2)" }}>
            <Button aria-label="Copy the code" onClick={() => copyText(code)}>
              Copy
            </Button>
            <Button variant="ghost" busy={make.busy} onClick={() => make.run()}>
              Make a new code
            </Button>
          </div>
        </>
      ) : (
        <>
          <p className="muted fdy__say">
            {again
              ? "Another GM who opens the world in Foundry pairs once, with a code of their own."
              : "With the module on, make a code here and type it into Foundry. Only a Foundry Gamemaster can pair."}
          </p>
          <div className="row-wrap" style={{ marginTop: "var(--sp-2)" }}>
            <Button
              variant={again ? undefined : "primary"}
              busy={make.busy}
              onClick={() => make.run()}
            >
              Get a code
            </Button>
          </div>
        </>
      )}
      {make.failed && <InlineError onRetry={make.retry}>{failure}</InlineError>}
    </Section>
  );
}

/* ── Paired ───────────────────────────────────────────────────────────────── */

function Status({ data }) {
  const { link, world } = data;
  const on = link?.state === "connected";
  const waiting = link?.standby ?? 0;
  const seen = world?.last_seen_at ? agoText(world.last_seen_at) : null;
  return (
    <div role="status" style={{ marginTop: "var(--sp-3)" }}>
      {on ? (
        <p>
          <Icon name="good" /> <b>Connected</b>
          {link.holder && <> · {link.holder.foundry_user_name}’s browser holds the link</>}
          {waiting > 0 && (
            <span className="faint">
              {" "}
              · {waiting === 1 ? "1 more GM waiting" : `${waiting} more GMs waiting`}
            </span>
          )}
        </p>
      ) : (
        <p>
          <Icon name="warning" /> <b>Not connected:</b> open the world in Foundry.
          {seen && <span className="faint"> Last seen {seen}.</span>}
        </p>
      )}
    </div>
  );
}

function GmRow({ gm, data, me, onRemove, busy }) {
  const on = data.link?.state === "connected";
  const holds = on && data.link.holder?.foundry_user_name === gm.foundry_user_name;
  const state = on
    ? holds
      ? "Holds the link"
      : "Waiting"
    : gm.last_seen_at
      ? `Last seen ${agoText(gm.last_seen_at)}`
      : null;
  const by = gm.paired_by
    ? `Paired by ${gm.paired_by.id === me ? "you" : gm.paired_by.display_name} on ${dayOf(gm.created_at)}`
    : `Paired on ${dayOf(gm.created_at)}`;
  const mayRemove = data.can_unpair || (gm.paired_by && gm.paired_by.id === me);
  return (
    <li className="fdy__pair">
      <span className="fdy__who">{gm.foundry_user_name}</span>
      <span className="fdy__by">
        {by}
        {state && ` · ${state}`}
      </span>
      {mayRemove && (
        <Button
          size="sm"
          variant="ghost"
          busy={busy}
          aria-label={`Remove ${gm.foundry_user_name}`}
          onClick={() => onRemove(gm.id)}
        >
          Remove
        </Button>
      )}
    </li>
  );
}

function Paired({ campaignId, data, me, refresh }) {
  const [asking, setAsking] = useState(false);
  const remove = useAsync(async (tokenId) => {
    await removeFoundryGm(campaignId, tokenId);
    await refresh();
  });
  const unpair = useAsync(async () => {
    await unpairFoundry(campaignId);
    setAsking(false);
    await refresh();
  });
  const { world } = data;
  const facts = [
    [world.system_id, world.system_version].filter(Boolean).join(" "),
    world.core_version && `Foundry ${world.core_version}`,
    world.module_version && `module ${world.module_version}`,
  ].filter(Boolean);

  return (
    <>
      <Section
        first
        title={
          <>
            <Icon name="table" /> {world.world_title}
          </>
        }
      >
        {facts.length > 0 && <p className="faint fdy__note">{facts.join(" · ")}</p>}
        <Status data={data} />
      </Section>

      <Section
        title={
          <>
            <Icon name="gm" /> Foundry GMs paired
          </>
        }
      >
        <ul className="fdy__pairs">
          {data.gms.map((gm) => (
            <GmRow
              key={gm.id}
              gm={gm}
              data={data}
              me={me}
              busy={remove.busy}
              onRemove={(id) => remove.run(id)}
            />
          ))}
        </ul>
        {remove.failed && (
          <InlineError>
            {plainError(remove.error, "Could not remove that GM just now. Try again in a moment.")}
          </InlineError>
        )}
        <p className="faint fdy__note">
          Only one GM’s browser holds the link at a time. When it closes, the next one takes over.
        </p>
      </Section>

      <Code campaignId={campaignId} again />

      {data.can_unpair && (
        <Section
          className="sec--danger"
          title={
            <>
              <Icon name="warning" /> Unpair this world
            </>
          }
        >
          <p className="muted fdy__say">{UNPAIR_SAYS}</p>
          <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
            <Button
              variant="danger"
              onClick={() => {
                unpair.reset();
                setAsking(true);
              }}
            >
              Unpair…
            </Button>
          </div>
          <Modal
            open={asking}
            onClose={() => !unpair.busy && setAsking(false)}
            tier="confirm"
            title="Unpair this world?"
            confirmLabel="Unpair"
            confirmVariant="danger"
            busy={unpair.busy}
            onConfirm={() => unpair.run()}
          >
            {/* The band's sentence again: a confirm says what it will do (ac-030). */}
            <p>{UNPAIR_SAYS}</p>
            {unpair.failed && (
              <InlineError>
                {plainError(unpair.error, "Could not unpair just now. Try again in a moment.")}
              </InlineError>
            )}
          </Modal>
        </Section>
      )}
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function Foundry({ campaignId }) {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    try {
      const d = await fetchFoundry(campaignId);
      if (alive.current) {
        setData(d);
        setFailed(false);
      }
    } catch {
      // Keep what is on screen; only a first load with nothing to show says so.
      if (alive.current) setFailed(true);
    }
  }, [campaignId]);

  // The first read goes through `useAsync`, as the other sections' do.
  const first = useAsync(refresh);
  const { run: firstRead } = first;
  useEffect(() => {
    firstRead();
  }, [firstRead, campaignId]);

  useEffect(() => {
    alive.current = true;
    let timer = null;
    const start = () => {
      if (timer == null) timer = setInterval(refresh, POLL_MS);
    };
    const stop = () => {
      if (timer != null) clearInterval(timer);
      timer = null;
    };
    const onVisible = () => {
      if (document.visibilityState === "hidden") {
        stop();
      } else {
        refresh();
        start();
      }
    };
    if (document.visibilityState !== "hidden") start();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive.current = false;
      stop();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh]);

  if (!data) {
    return failed ? (
      <InlineError onRetry={refresh}>
        Could not load the Foundry pairing just now. Try again in a moment.
      </InlineError>
    ) : (
      <Busy>Loading…</Busy>
    );
  }

  return (
    <SectionBoundary name="Foundry">
      {data.world ? (
        <Paired campaignId={campaignId} data={data} me={user?.id} refresh={refresh} />
      ) : (
        <>
          <Install url={data.module?.manifest_url ?? ""} />
          <Code campaignId={campaignId} />
        </>
      )}
    </SectionBoundary>
  );
}

export default function CampaignSettingsFoundry() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <Foundry key={access.campaign?.id} campaignId={campaignId} />
    </SettingsSection>
  );
}
