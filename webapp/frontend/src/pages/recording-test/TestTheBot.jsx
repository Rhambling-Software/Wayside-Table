/**
 * "Test the bot" (CAMP-13, D124, D146, D149, D150, #824): a full check of the
 * recording pipeline — capture, transcription and the summary — that belongs
 * to no session. Lives under Settings → Recording, retention & AI, beneath
 * D123's start window that made an early practice recording impossible; the
 * session page offers a link here while that window is shut (`RecordingPanel`).
 *
 * Not in Table mode, and not in Admin (D146): every refusal names the
 * administrators by words, not a link into a page this GM may not open.
 *
 * **Thirty seconds** (`TEST_SECONDS` on the server), stoppable early (D221:
 * what was heard so far is still transcribed and summarised). **The audio is
 * always deleted once transcribed** (D150); `keep` only decides whether the
 * transcript and summary outlive the page — kept as a row here until deleted,
 * or removed the moment the GM closes the result.
 *
 * This is a settings form, so it explains itself in words rather than
 * assuming familiarity (D20).
 *
 * **D223.** An administrator reads "you run this server" with a link into
 * the right part of Admin; everyone else reads the server's own sentence,
 * which already names the administrators. This applies to a start refusal
 * that is the server's to fix (not set up, unreachable, too old — never
 * "nobody's in the voice channel" or "the bot is busy", which are about the
 * moment) and to a failed test's transcriber stage. The summariser failure
 * stays as it is for everyone: it already names the campaign's own settings
 * below, which is the GM's to fix whether or not they also administer the
 * server.
 *
 * **A known gap against the drawing:** "the bot isn't set up here" and "the
 * bot needs updating" are drawn as known *before* the button is pressed. The
 * campaign payload carries no such flag today (only `guild_id`, which tells
 * us "no Discord" ahead of time), so those two refusals — like "nobody's in
 * the voice channel" and "the bot is busy" — surface only after Test the bot
 * is pressed, in the server's own words. Nothing is recorded by a press that
 * is refused.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Banner,
  Button,
  Chip,
  Choices,
  Icon,
  InlineError,
  List,
  ListRow,
  Modal,
  Panel,
  useAsync,
} from "../../ui/index.js";
import { ApiError } from "../../api/client.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import {
  deleteRecordingTest,
  fetchRecordingTest,
  fetchRecordingTests,
  startRecordingTest,
  stopRecordingTest,
} from "../../api/recordingTests.js";
import { focusSoon } from "../../utils/focusSoon.js";
import { whyNot } from "../../utils/plainError.js";
import { usePoll } from "../session/usePoll.js";
import {
  ADMIN_START_LINK,
  ADMIN_START_SENTENCE,
  FINISHED_STATUSES,
  STAGE_LABELS,
  STAGE_ORDER,
  STAGE_WORDS,
  clock,
  failureAdminLink,
  failureSentence,
  failureTitle,
  heardSentence,
  isServerMatter,
  outcomeChip,
  outcomeDetail,
  outcomeWord,
  stageDuration,
  stageState,
} from "./testTheBot.js";
import "./TestTheBot.css";

/* Where the focus goes when what was pressed leaves the page (#1686): the
   title of the launch or of the run, whichever is drawn, and of the list. */
const HEADING = "test-the-bot";
const RUNS = "test-the-bot-runs";

/** D223: an administrator reads the short sentence with a link into Admin;
 *  everyone else reads the server's own sentence, which already names the
 *  administrators (`_not_set_up`/`_unreachable`, `app.routers.recording_tests`). */
function StartFailure({ error, isAdmin }) {
  const message =
    error instanceof ApiError && typeof error.message === "string" && error.message.trim()
      ? error.message
      : "The bot didn't answer. Nothing was recorded — try again in a minute.";
  const admin = isAdmin && error instanceof ApiError && isServerMatter(error.status, error.message);
  return (
    <p className="form__hint tbx__why" role="alert">
      <Icon name="warning" /> {admin ? ADMIN_START_SENTENCE : message}{" "}
      {admin && (
        <Button href={ADMIN_START_LINK.href} variant="ghost" size="sm">
          {ADMIN_START_LINK.label}
        </Button>
      )}
    </p>
  );
}

function StageRow({ status, failedStage, stageKey, stages, live }) {
  const st = stageState(status, stageKey, failedStage);
  const mark =
    st === "done" ? (
      <span className="stg__mk stg__mk--ok">
        <Icon name="good" />
      </span>
    ) : st === "fail" ? (
      <span className="stg__mk stg__mk--bad">
        <Icon name="warning" />
      </span>
    ) : st === "now" ? (
      <span className="stg__mk" aria-hidden="true">
        <span className="spin" />
      </span>
    ) : (
      <span className="stg__mk stg__mk--wait" aria-hidden="true" />
    );

  let name = STAGE_LABELS[stageKey];
  let detail = null;
  if (stageKey === "recording" && st === "now" && live) {
    name = (
      <>
        Recording · <span className="tbx__clock">{clock(live.elapsed_seconds)}</span>
      </>
    );
    detail = heardSentence(live.heard, { verb: "Hears" });
  }

  return (
    <li className={`stg__row is-${st}`}>
      {mark}
      <span className="stg__body">
        <span className="stg__n">
          {name}
          <span className="sr-only"> · {STAGE_WORDS[st]}</span>
        </span>
        {detail && <span className="stg__d">{detail}</span>}
      </span>
      <span className="stg__t">{stageDuration(stages, stageKey)}</span>
    </li>
  );
}

/** The four stages, filling in every two seconds while it runs (the drawing's
 *  `testRun`). */
function Stages({ test }) {
  return (
    <ol className="stg" aria-label="Stages">
      {STAGE_ORDER.map((key) => (
        <StageRow
          key={key}
          status={test.status}
          failedStage={test.failed_stage}
          stageKey={key}
          stages={test.stages}
          live={test.live}
        />
      ))}
    </ol>
  );
}

/** Per-speaker transcript lines and the summary — the result's own body. */
function TestOutcome({ test, isAdmin }) {
  const over = FINISHED_STATUSES.has(test.status);
  if (!over) return null;
  const adminLink = isAdmin ? failureAdminLink(test.failed_stage) : null;
  return (
    <>
      {test.status === "failed" && (
        <Banner
          kind="warn"
          title={failureTitle(test.failed_stage)}
          actions={
            adminLink ? (
              <Button href={adminLink.href} variant="ghost" size="sm">
                {adminLink.label}
              </Button>
            ) : undefined
          }
        >
          {failureSentence(test.failed_stage, test.error, isAdmin)}
        </Banner>
      )}
      {test.status === "stopped" && (
        <Banner kind="warn" title="Nothing to transcribe">
          Nobody was heard before it was stopped. Check that people in the voice channel are
          talking and not muted, then run it again.
        </Banner>
      )}
      {test.status === "done" && test.transcript && (
        <div className="tbx__part">
          <span className="label">What it heard</span>
          <p className="tbx__sum">{test.transcript}</p>
        </div>
      )}
      {test.status === "done" && test.summary && (
        <div className="tbx__part">
          <span className="label">The summary</span>
          <p className="tbx__sum">{test.summary}</p>
        </div>
      )}
    </>
  );
}

/** A run that is already gone, deleted from another tab, is deleted. */
async function removeTest(campaignId, testId) {
  try {
    await deleteRecordingTest(campaignId, testId);
  } catch (e) {
    if (e?.status !== 404) throw e;
  }
}

/** One running or finished test — the drawing's `testRun`, as one box the
 *  stages fill in and then keep as the result. */
function TestRun({ campaignId, test, onClosed, isAdmin }) {
  const stop = useAsync(() => stopRecordingTest(campaignId, test.id));
  const [confirmDelete, setConfirmDelete] = useState(false);
  const del = useAsync(async () => {
    await removeTest(campaignId, test.id);
    setConfirmDelete(false);
    onClosed();
  });
  const over = FINISHED_STATUSES.has(test.status);
  // The bot's verdict on whether the audio decoded (#1492): live while it
  // records, kept on `heard` once handed over. Only an explicit true counts.
  const garbled = over
    ? test.status === "done" && test.heard?.audio_damaged === true
    : test.live?.audio_damaged === true;
  // The test runs in another worker than a session's recording does (#1877).
  const recordingsOff = over && test.heard?.recordings_off === true;

  return (
    <Panel className="tbx">
      <div className="spread tbx__head">
        <h3 id={HEADING} tabIndex={-1}>
          <Icon name="record" />{" "}
          {over
            ? test.status !== "done"
              ? "The test stopped"
              : garbled
                ? "The test ran, but the audio was garbled"
                : recordingsOff
                  ? "The test worked, but a real recording would wait"
                  : "The test worked"
            : "Testing the bot"}
        </h3>
        <Chip kind={test.keep ? "on" : "default"}>{test.keep ? "Kept" : "Deleted when closed"}</Chip>
      </div>
      <p className="tbx__by">
        Started by {test.started_by_name || "someone"}
        {!over && <> · <span className="faint">You can leave this page; it carries on.</span></>}
      </p>

      {!over && test.announced_in === null && (
        <Banner kind="warn" title="Testing — but I couldn’t post the announcement.">
          Tell the people in the voice channel it’s being recorded.
        </Banner>
      )}

      <Stages test={test} />

      {garbled && (
        <Banner kind="warn" title="The audio isn’t coming through clearly">
          {over
            ? "Much of what the bot received couldn’t be decoded, so a real session’s transcript would be poor. Try restarting the bot, then test again."
            : "Most of the last minute couldn’t be decoded. Let the test finish; the result will say how bad it was."}
        </Banner>
      )}

      {recordingsOff && (
        <Banner kind="warn" title="The server isn’t processing recordings">
          A session can still be recorded, but it gets no transcript or summary until the server’s
          recordings service is running.{" "}
          {isAdmin ? (
            <>To start it: <code>docker compose up -d recordings</code></>
          ) : (
            "Ask the server’s administrator to start it."
          )}
        </Banner>
      )}

      {!over && test.status === "recording" && (
        <div className="row-wrap">
          <Button size="sm" busy={stop.busy} onClick={() => stop.run()}>
            Stop early
          </Button>
        </div>
      )}
      {stop.failed && <InlineError onRetry={stop.retry}>The bot didn’t answer. It may already have stopped.</InlineError>}

      <TestOutcome test={test} isAdmin={isAdmin} />

      {over && (
        <div className="row-wrap tbx__foot">
          {test.keep ? (
            <>
              <span className="form__hint">
                <Icon name="good" /> Kept in Test runs below.
              </span>
              <span className="grow" />
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  del.reset();
                  setConfirmDelete(true);
                }}
              >
                Delete it
              </Button>
              <Button onClick={() => onClosed()}>Close</Button>
            </>
          ) : (
            <>
              <span className="form__hint">Deleted when you close this.</span>
              <span className="grow" />
              <Button busy={del.busy} onClick={() => del.run()}>
                {del.busy ? "Deleting…" : "Close"}
              </Button>
            </>
          )}
        </div>
      )}

      <Modal
        open={confirmDelete}
        onClose={() => {
          del.reset();
          setConfirmDelete(false);
        }}
        title="Delete this test run?"
        tier="confirm"
        confirmLabel="Delete it"
        confirmVariant="danger"
        busy={del.busy}
        onConfirm={() => del.run()}
      >
        <p style={{ margin: 0 }}>Its transcript and summary go for good. The audio went when it was transcribed.</p>
        {del.failed && confirmDelete && <InlineError>{whyNot(del.error, "delete the test")}</InlineError>}
      </Modal>
      {/* Closing a run that isn't kept deletes it, and that has no dialog. */}
      {del.failed && !confirmDelete && (
        <InlineError onRetry={del.retry}>{whyNot(del.error, "delete the test")}</InlineError>
      )}
    </Panel>
  );
}

/** The keep-or-delete choice (D150), delete first (the default). */
function KeepChoice({ keep, onChange }) {
  return (
    <Choices
      legend="Afterwards"
      name="qb-test-keep"
      value={keep ? "keep" : "delete"}
      onChange={(v) => onChange(v === "keep")}
      options={[
        { value: "delete", title: "Delete the results when I close them" },
        {
          value: "keep",
          title: "Keep them as a test run",
          description:
            "The transcript and summary stay under Test runs until you delete them. They belong to no session.",
        },
      ]}
    />
  );
}

/** The launch: what it does, the keep choice, and the button — or, once
 *  pressed, why it was refused. */
function Launch({ campaignId, noDiscord, onStarted, isAdmin }) {
  const [keep, setKeep] = useState(false);
  const start = useAsync(async () => {
    const test = await startRecordingTest(campaignId, keep);
    onStarted(test);
    return test;
  });

  return (
    <Panel className="tbx">
      <h3 id={HEADING} tabIndex={-1}>
        <Icon name="record" /> Test the bot
      </h3>
      <p className="tbx__lead">
        Records 30 seconds in your voice channel, then transcribes and summarizes it the way a
        session would be, so you know it all works before the evening. The channel is told it’s a
        test, and nothing from it reaches the table. <b>The audio is deleted as soon as it’s
        transcribed.</b>
      </p>
      <KeepChoice keep={keep} onChange={setKeep} />
      <div className="row-wrap">
        <Button
          busy={start.busy}
          disabled={noDiscord}
          why={
            noDiscord
              ? "No Discord server is set up for this campaign, so there is nowhere to record. Add one in Settings → Discord, then test."
              : undefined
          }
          onClick={() => start.run()}
        >
          <Icon name="record" /> Test the bot
        </Button>
      </div>
      {start.failed && <StartFailure error={start.error} isAdmin={isAdmin} />}
    </Panel>
  );
}

/** The kept runs (D150, #824): rows, not sessions — no number, and Open reads
 *  the result again. Delete is final, so it asks (D12, IS-447). */
function TestRuns({ tests, onOpen, campaignId, onChanged }) {
  const [toDelete, setToDelete] = useState(null);
  const del = useAsync(async (id) => {
    await removeTest(campaignId, id);
    setToDelete(null);
    onChanged();
    focusSoon(RUNS);
  });

  if (tests.length === 0) {
    return (
      <div className="tbx__runs">
        <h3 id={RUNS} tabIndex={-1}>Test runs</h3>
        <p className="muted" style={{ margin: 0 }}>
          None kept.
        </p>
      </div>
    );
  }

  return (
    <div className="tbx__runs">
      <h3 id={RUNS} tabIndex={-1}>Test runs</h3>
      <List>
        {tests.map((t) => (
          <ListRow
            key={t.id}
            title={new Date(t.created_at).toLocaleString(undefined, {
              weekday: "long",
              hour: "numeric",
              minute: "2-digit",
            })}
            sub={`${t.started_by_name || "Someone"} · ${outcomeDetail(t)}`}
            end={
              <>
                <Chip kind={outcomeChip(t)}>{outcomeWord(t)}</Chip>
                <Button variant="ghost" size="sm" onClick={() => onOpen(t.id)}>
                  Open
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    del.reset();
                    setToDelete(t);
                  }}
                >
                  Delete
                </Button>
              </>
            }
          />
        ))}
      </List>
      <Modal
        open={Boolean(toDelete)}
        onClose={() => setToDelete(null)}
        title="Delete this test run?"
        tier="confirm"
        confirmLabel="Delete it"
        confirmVariant="danger"
        busy={del.busy}
        onConfirm={() => del.run(toDelete.id)}
      >
        <p style={{ margin: 0 }}>Its transcript and summary go for good. The audio went when it was transcribed.</p>
        {del.failed && <InlineError>{whyNot(del.error, "delete the test")}</InlineError>}
      </Modal>
    </div>
  );
}

/** Polls one test's row every two seconds while it is still running.
 *
 * Keeps the id it last fetched *with* the row, rather than in a ref written
 * during render: a stale reply arriving after `testId` has already moved on
 * is told apart by comparing against that stored id, and — since nothing here
 * ever sets state synchronously inside an effect's own body, only inside the
 * async reply that follows — a fetch for the previous id is simply dropped by
 * `snap.id === testId` below rather than raced out with a ref (`useTheme`'s
 * `os`/`mode` split is the same rule, applied here to a fetch rather than a
 * media query). */
function useActiveTest(campaignId, testId) {
  const [snap, setSnap] = useState({ id: null, test: null });
  // The run whose first read failed. A later read that fails is asked again by
  // the poll, with the last answer still on screen.
  const [unread, setUnread] = useState(null);

  const load = useCallback(() => {
    if (!testId) return Promise.resolve();
    return fetchRecordingTest(campaignId, testId).then((test) => setSnap({ id: testId, test }));
  }, [campaignId, testId]);

  useEffect(() => {
    if (!testId) return undefined;
    let gone = false;
    fetchRecordingTest(campaignId, testId).then(
      (test) => {
        if (!gone) setSnap({ id: testId, test });
      },
      () => {
        if (!gone) setUnread(testId);
      },
    );
    return () => {
      gone = true;
    };
  }, [campaignId, testId]);

  const test = snap.id === testId ? snap.test : null;
  const running = Boolean(test) && !FINISHED_STATUSES.has(test.status);
  usePoll(running, load, 2000);

  const retry = () => load().then(() => setUnread(null), () => {});
  return { test, failed: !test && testId !== null && unread === testId, retry };
}

export default function TestTheBot({ campaignId, campaign }) {
  const { user } = useAuth();
  const isAdmin = Boolean(user?.is_admin);
  const list = useAsync(() => fetchRecordingTests(campaignId), { immediate: true, keep: true });
  // `undefined` defers to whatever is already running (below); `null` is an
  // explicit "show the launch", which a Close must win even for the split
  // second before the list catches up with it having finished.
  const [override, setOverride] = useState(undefined);
  const noDiscord = Boolean(campaign) && !campaign.guild_id;

  // A run already in progress is what the GM sees on a page reload, before
  // they have chosen anything here — derived from the list on every render
  // rather than copied into state by an effect, so there is nothing here to
  // keep in sync by hand.
  const alreadyRunning =
    (list.result || []).find((t) => !FINISHED_STATUSES.has(t.status)) ?? null;
  const viewId = override !== undefined ? override : (alreadyRunning?.id ?? null);

  const { test: active, failed: unread, retry: readAgain } = useActiveTest(campaignId, viewId);

  const refreshList = list.run;
  // Starting or opening a run takes the pressed button away, and the run itself
  // comes a request later: focus its title once it is drawn. A run that was
  // already going when the page opened takes no focus.
  const land = useRef(null);
  const openRun = useCallback((id) => {
    land.current = id;
    setOverride(id);
  }, []);
  const shownId = active?.id ?? null;
  useEffect(() => {
    if (shownId === null || land.current !== shownId) return;
    land.current = null;
    focusSoon(HEADING);
  }, [shownId]);

  const closeActive = useCallback(() => {
    setOverride(null);
    refreshList();
    focusSoon(HEADING);
  }, [refreshList]);

  const kept = (list.result || []).filter(
    (t) => t.keep && t.id !== viewId,
  );

  return (
    <>
      {active ? (
        <TestRun campaignId={campaignId} test={active} onClosed={closeActive} isAdmin={isAdmin} />
      ) : unread ? (
        <InlineError onRetry={readAgain}>Wayside Table couldn’t load this test run.</InlineError>
      ) : (
        <Launch
          campaignId={campaignId}
          noDiscord={noDiscord}
          isAdmin={isAdmin}
          onStarted={(test) => {
            openRun(test.id);
            refreshList();
          }}
        />
      )}
      {list.failed && (
        <InlineError onRetry={list.retry}>The test runs kept here could not be read just now.</InlineError>
      )}
      <TestRuns tests={kept} campaignId={campaignId} onOpen={openRun} onChanged={refreshList} />
    </>
  );
}
