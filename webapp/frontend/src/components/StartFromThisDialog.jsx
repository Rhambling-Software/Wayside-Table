/**
 * "Start a new campaign from this one…" and "Save the setup as a file…" (#125,
 * T8): one dialog for both, from Settings → Archive.
 *
 * What it asks is the same either way: which wiki pages to take (the world
 * starts ticked, the story so far does not, Q189), the maps, the lines and
 * veils, and, for a clone only, the new campaign's name, the campaign's own
 * content packs (which need the affirmation again, T5) and whether to invite
 * the same people (Q190). It ends in "Start the campaign" or "Save the file".
 *
 * Lines & Veils is ticked by default only while "Invite the same people" is
 * ticked (T6): they belong to a table. Once the person has touched that tick
 * themselves it stays as they left it.
 *
 * The clone is a background job like an import (#1054): the dialog shows that
 * it is under way, then opens the new campaign. When something ticked didn't
 * come (a content pack, the invitations), it stays and says what (#1655).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { Busy, Button, Check, Field, InlineError, Modal } from "../ui/index.js";
import { announceApiWrite } from "../api/client.js";
import { cloneCampaign, fetchCampaignSetup, fetchImportJob, saveSetupFile } from "../api/campaigns.js";
import { affirmationFromError } from "../api/contentPacks.js";
import { ENTRY_TYPE_PLURAL_LABELS } from "../entryTypes.js";
import "./StartFromThisDialog.css";

/** How often the clone job is asked after. */
export const CLONE_POLL_MS = 2000;

/** What the finished job says didn't come, or null when everything did. */
function leftOut(result) {
  const packs = result?.clone?.packs_left_out ?? [];
  const invitations = Boolean(result?.clone?.invitations_failed);
  return packs.length || invitations ? { packs, invitations } : null;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const kindLabel = (kind) => ENTRY_TYPE_PLURAL_LABELS[kind] ?? kind.replace(/_/g, " ");

/** A refusal as one plain sentence. */
function sayWhy(error, mode) {
  if (error?.status === 429) return "Another campaign is being copied or imported. Wait for it to finish, then try again.";
  if (error?.status === 422 && error?.body?.affirmation) {
    return "The wording for content packs has changed. Read it again and tick it.";
  }
  if (error?.status === 403) return "Only a GM of this campaign can do this.";
  if (typeof error?.message === "string" && error.fromJob) return error.message;
  return mode === "clone" ? "Wayside Table didn’t start the campaign and changed nothing. Try again." : "Wayside Table didn’t make the file. Try again.";
}

export function StartFromThisDialog({ open, onClose, campaign, mode }) {
  const navigate = useNavigate();
  const clone = mode === "clone";
  const [setup, setSetup] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [name, setName] = useState("");
  const [ticked, setTicked] = useState(() => new Set());
  const [maps, setMaps] = useState(false);
  const [packs, setPacks] = useState(false);
  const [affirmed, setAffirmed] = useState(false);
  const [invite, setInvite] = useState(false);
  // null until the person touches Lines & Veils; then it is theirs.
  const [safetyChosen, setSafetyChosen] = useState(null);
  const [phase, setPhase] = useState("idle"); // idle | sending | waiting | working | saving
  const [error, setError] = useState(null);
  const [jobId, setJobId] = useState(null);
  // The new campaign, when it was made without something that was ticked.
  const [made, setMade] = useState(null);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const safety = safetyChosen ?? (clone && invite);

  /* What the dialog offers. It is mounted afresh each time it is opened, so its choices start clean. */
  useEffect(() => {
    if (!open) return undefined;
    let asked = true;
    fetchCampaignSetup(campaign.id)
      .then((s) => {
        if (!asked) return;
        setSetup(s);
        setTicked(new Set(s.groups.flatMap((g) => g.pages.filter((p) => p.default_ticked).map((p) => p.id))));
      })
      .catch(() => asked && setLoadFailed(true));
    return () => {
      asked = false;
    };
  }, [open, campaign.id]);

  /* Follow the clone job. */
  useEffect(() => {
    if (!jobId) return undefined;
    let stopped = false;
    let timer = null;
    const ask = async () => {
      let job = null;
      try {
        job = await fetchImportJob(jobId);
      } catch (e) {
        if (e?.status === 404) job = { status: "failed", detail: null };
      }
      if (stopped || !live.current) return;
      if (job?.status === "done") {
        announceApiWrite("POST", "/api/campaigns/import");
        setJobId(null);
        const missing = leftOut(job.result);
        if (missing) {
          setPhase("idle");
          setMade({ id: job.result.id, name: job.result.name, ...missing });
          return;
        }
        navigate(`/campaigns/${job.result.id}`);
        return;
      }
      if (job?.status === "failed") {
        setJobId(null);
        setPhase("idle");
        setError(Object.assign(new Error(job.detail ?? ""), { fromJob: Boolean(job.detail) }));
        return;
      }
      if (job) setPhase(job.status === "working" ? "working" : "waiting");
      timer = setTimeout(ask, CLONE_POLL_MS);
    };
    timer = setTimeout(ask, CLONE_POLL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [jobId, navigate]);

  const toggle = useCallback((id, on) => {
    setTicked((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);
  const allIds = useMemo(() => (setup ? setup.groups.flatMap((g) => g.pages.map((p) => p.id)) : []), [setup]);

  const working = phase === "sending" || phase === "waiting" || phase === "working" || phase === "saving";
  const hasPacks = clone && (setup?.packs?.length ?? 0) > 0;
  const people = setup ? setup.members.players + setup.members.gms : 0;

  const why = (() => {
    if (!setup) return "Wait for the choices to load.";
    if (clone && !name.trim()) return "Give the new campaign a name.";
    if (clone && packs && !affirmed) return "Tick the statement about the packs, or leave the packs out.";
    return undefined;
  })();

  const choices = () => ({
    pages: allIds.filter((id) => ticked.has(id)),
    maps: maps && Boolean(setup?.has_maps),
    include_safety: safety && (setup?.safety_entries ?? 0) > 0,
  });

  const go = async () => {
    setError(null);
    try {
      if (clone) {
        setPhase("sending");
        const job = await cloneCampaign(campaign.id, {
          name: name.trim(),
          ...choices(),
          include_packs: packs,
          affirmed: packs ? affirmed : null,
          affirmation_version: packs ? setup.affirmation.version : null,
          invite_same_people: invite,
        });
        if (!live.current) return;
        setPhase(job.status === "working" ? "working" : "waiting");
        setJobId(job.id);
      } else {
        setPhase("saving");
        await saveSetupFile(campaign.id, choices(), `${campaign.name} setup.zip`);
        if (!live.current) return;
        setPhase("idle");
        onClose();
      }
    } catch (e) {
      if (!live.current) return;
      setPhase("idle");
      setError(e);
      // The statement was reworded since this was opened: show the new words,
      // for them to read and tick.
      const { version, text } = affirmationFromError(e) ?? {};
      if (text) {
        setSetup((s) => ({ ...s, affirmation: { ...s.affirmation, version, text } }));
        setAffirmed(false);
      }
    }
  };

  const title = clone ? "Start a new campaign from this one" : "Save the setup as a file";
  const actions = made ? (
    <>
      <Button onClick={onClose}>Close</Button>
      <Button variant="primary" onClick={() => navigate(`/campaigns/${made.id}`)}>
        Open the campaign
      </Button>
    </>
  ) : (
    <>
      <Button onClick={onClose}>{working && clone ? "Close" : "Cancel"}</Button>
      <Button variant="primary" busy={working} onClick={go} why={why}>
        {phase === "saving" ? "Making the file…" : working ? "Starting…" : clone ? "Start the campaign" : "Save the file"}
      </Button>
    </>
  );

  return (
    <Modal open={open} onClose={onClose} title={title} actions={actions} stickyFoot className="qb-start">
      {made && (
        <div className="qb-start__body" role="status">
          <p>{made.name ? `${made.name} is ready, but not everything came.` : "The campaign is ready, but not everything came."}</p>
          {made.packs.length > 0 && (
            <p>
              {made.packs.length === 1 ? "This content pack wasn’t copied: " : "These content packs weren’t copied: "}
              {made.packs.join(", ")}. Import {made.packs.length === 1 ? "it" : "them"} again in the new campaign.
            </p>
          )}
          {made.invitations && (
            <p>The invitations weren’t made. Invite people from the new campaign’s Members page.</p>
          )}
        </div>
      )}
      {!setup && !loadFailed && <Busy>Loading the choices…</Busy>}
      {loadFailed && <InlineError>Wayside Table couldn’t load the choices. Close this and try again.</InlineError>}
      {setup && !made && (
        <div className="qb-start__body">
          {clone && (
            <Field
              label="Name of the new campaign"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={working}
              required
            />
          )}

          {allIds.length > 0 && (
            <fieldset className="qb-start__set" disabled={working}>
              <legend className="form__lab">Wiki pages to take</legend>
              <div className="row-wrap qb-start__all">
                <Button size="sm" onClick={() => setTicked(new Set(allIds))}>
                  Tick all
                </Button>
                <Button size="sm" onClick={() => setTicked(new Set())}>
                  Untick all
                </Button>
              </div>
              {setup.groups.map((g) => (
                <fieldset key={g.kind} className="qb-start__group">
                  <legend>{kindLabel(g.kind)}</legend>
                  {g.pages.map((p) => (
                    <Check
                      key={p.id}
                      label={p.title}
                      hint={p.audience === "gm" ? "GMs only" : undefined}
                      checked={ticked.has(p.id)}
                      onChange={(on) => toggle(p.id, on)}
                    />
                  ))}
                </fieldset>
              ))}
            </fieldset>
          )}

          <fieldset className="qb-start__set" disabled={working}>
            <legend className="form__lab">Also take</legend>
            {setup.has_maps && (
              <Check label={`Maps (${setup.map_count})`} checked={maps} onChange={setMaps} />
            )}
            {setup.safety_entries > 0 && (
              <Check
                label={`Lines & Veils (${setup.safety_entries === 1 ? "1 entry" : `${setup.safety_entries} entries`})`}
                checked={safety}
                onChange={setSafetyChosen}
              />
            )}
            {hasPacks && (
              <Check
                label={`The campaign’s own content packs (${setup.packs.map((p) => p.name).join(", ")})`}
                checked={packs}
                onChange={(on) => {
                  setPacks(on);
                  if (!on) setAffirmed(false);
                }}
              />
            )}
          </fieldset>

          {hasPacks && packs && (
            <fieldset className="qb-start__set" disabled={working}>
              <legend className="form__lab">About the packs</legend>
              <p className="qb-start__affirm">{setup.affirmation.text}</p>
              <Check label="I affirm this" checked={affirmed} onChange={setAffirmed} />
            </fieldset>
          )}

          {clone && people > 0 && (
            <fieldset className="qb-start__set" disabled={working}>
              <legend className="form__lab">The people</legend>
              <Check
                label={`Invite the same people (${plural(setup.members.players, "player")}, ${plural(setup.members.gms, "GM")})`}
                checked={invite}
                onChange={setInvite}
              />
            </fieldset>
          )}

          {(phase === "waiting" || phase === "working") && (
            <Busy>
              {phase === "waiting" ? "Waiting for its turn…" : "Copying the setup…"} This can take a minute.
            </Busy>
          )}
          {error && <InlineError>{sayWhy(error, mode)}</InlineError>}
        </div>
      )}
    </Modal>
  );
}
