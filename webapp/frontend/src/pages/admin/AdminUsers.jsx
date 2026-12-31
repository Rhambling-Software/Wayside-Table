/**
 * ADMIN-1 · Users (AD-004 to AD-017, IS-382, IS-397, D68, D56).
 *
 * Every account, a row opening to that person's campaigns (one open at a
 * time), and D68's owner: one account owns the server, cannot be removed as
 * an administrator or deleted while it does, and hands the server on only by
 * an offer another administrator accepts.
 */

import { Fragment, useRef, useState } from "react";
import { Link } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Choices,
  Icon,
  InlineError,
  Field,
  Form,
  FormActions,
  Modal,
  Section,
  Select,
  Toggle,
  useAsync,
} from "../../ui/index.js";
import { adminDeleteUser, fetchAdministrators, fetchAdminUsers, fetchWays, setAdminStatus } from "../../api/auth.js";
import { setSignInAddress } from "../../api/signIn.js";
import { fetchAdminUserDetail } from "../../api/sessions.js";
import {
  cancelServerOwnershipOffer,
  fetchMemberSearchScope,
  fetchServerOwner,
  fetchSignUps,
  offerServerOwnership,
  pauseSignUps,
  saveMemberSearchScope,
} from "../../api/admin.js";
import ShowMore from "../../components/ShowMore.jsx";
import { useShowMore } from "../../hooks/useShowMore.js";
import { focusSoon } from "../../utils/focusSoon.js";
import { whyNot } from "../../utils/plainError.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { AdminDoc } from "./AdminDoc.jsx";

function fmt(iso) {
  if (!iso) return "Never";
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/* ── A row's expanded detail: their campaigns ────────────────────────────── */

function UserCampaigns({ userId }) {
  const load = useAsync(() => fetchAdminUserDetail(userId), { immediate: true });
  if (load.status === "busy" || load.status === "idle") return <Busy>Loading their campaigns…</Busy>;
  if (load.failed) return <InlineError onRetry={load.retry}>Wayside Table couldn’t load their campaigns.</InlineError>;
  const { campaigns } = load.result;
  if (campaigns.length === 0) return <p className="muted" style={{ margin: 0 }}>Not in any campaign yet.</p>;
  return (
    <div className="tscroll" role="region" aria-label="Their campaigns" tabIndex={0}>
      <table className="atbl atbl--inner">
        <thead>
          <tr>
            <th>Campaign</th>
            <th>Role</th>
            <th>Joined</th>
            <th>Came to</th>
          </tr>
        </thead>
        <tbody>
          {campaigns.map((c) => (
            <tr key={c.campaign_id}>
              <td>{c.campaign_name}</td>
              <td style={{ textTransform: "capitalize" }}>{c.role}</td>
              <td>{fmt(c.joined_at)}</td>
              <td>
                {c.attended_count} of {c.session_count}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ── Making somebody an administrator (D12: asked; taking it away is not) ── */

function MakeAdminModal({ target, open, onClose, onDone }) {
  const make = useAsync(async () => {
    await setAdminStatus(target.id, true);
    onDone();
  });
  if (!target) return null;
  return (
    <Modal
      open={open}
      onClose={() => !make.busy && onClose()}
      tier="confirm"
      title={`Make ${target.effective_display_name} an administrator?`}
      confirmLabel={make.busy ? "Making administrator…" : "Make administrator"}
      confirmVariant="primary"
      busy={make.busy}
      onConfirm={() => make.run()}
    >
      <p style={{ margin: 0 }}>
        {target.effective_display_name} will see everything in Admin and change any of it: every account, every
        campaign’s owner, the AI keys, the backups. They won’t see inside anyone’s campaign that they aren’t in.
      </p>
      {make.failed && <InlineError>{whyNot(make.error, "make them an administrator")}</InlineError>}
    </Modal>
  );
}

/* ── Deleting an account (D12: typed) ────────────────────────────────────── */

function DeleteUserModal({ target, open, onClose, onDone }) {
  const del = useAsync(async () => {
    await adminDeleteUser(target.id);
    onDone();
  });
  // Derived, not stored: a 409 names the campaigns blocking it
  // (`err.body.campaigns`, same contract as self-deletion, #117), fully
  // determined by `del.error` — no state or effect needed to track it. The
  // parent remounts this component (a fresh `del`) each time it opens on a
  // different target, per its own `key`.
  const blocking =
    del.failed && del.error?.status === 409 && del.error?.body?.campaigns ? del.error.body.campaigns : null;

  if (!target) return null;

  return (
    <Modal
      open={open}
      onClose={() => !del.busy && onClose()}
      tier={blocking ? "ask" : "typed"}
      typedName={target.effective_display_name}
      title={
        blocking
          ? `${target.effective_display_name} owns ${blocking.length === 1 ? "a campaign" : `${blocking.length} campaigns`}`
          : `Delete ${target.effective_display_name}'s account?`
      }
      confirmLabel={del.busy ? "Deleting…" : "Delete the account"}
      confirmVariant="danger"
      busy={del.busy}
      onConfirm={() => del.run()}
      actions={
        blocking ? (
          <Button onClick={onClose}>Close</Button>
        ) : undefined
      }
    >
      {blocking ? (
        <>
          <p style={{ margin: 0 }}>
            An account that owns a campaign can’t be deleted: the campaign would have nobody who can archive,
            export or end it. Hand each one on first.
          </p>
          <ul className="ownlist">
            {blocking.map((c) => (
              <li key={c.id}>
                <b>{c.name}</b>
                <Link to="/admin/campaigns">Hand it on…</Link>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <>
          <p style={{ margin: 0 }}>
            <b className="modal__danger">This cannot be undone.</b> {target.effective_display_name} is signed out
            everywhere and can’t sign in again. Anything they wrote stays, credited to “Deleted user”.
          </p>
          {del.failed && !(del.error?.status === 409 && del.error?.body?.campaigns) && (
            <InlineError>{whyNot(del.error, "delete the account")}</InlineError>
          )}
        </>
      )}
    </Modal>
  );
}

/* ── A new address for someone locked out (#1148, D421) ──────────────────── */

function AddressModal({ target, open, onClose, onDone }) {
  const [address, setAddress] = useState("");
  const save = useAsync(async () => onDone(await setSignInAddress(target.id, address)));
  if (!target) return null;
  const name = target.effective_display_name;
  const told = target.sign_in_email ?? target.email;
  const onField = save.failed && [400, 409].includes(save.error.status);
  return (
    <Modal
      open={open}
      onClose={() => !save.busy && onClose()}
      tier="confirm"
      title={`Set a new address for ${name}`}
      confirmLabel={save.busy ? "Saving…" : "Set a new address"}
      busy={save.busy}
      onConfirm={() => save.run()}
    >
      <Form noValidate onSubmit={() => save.run()}>
        <p>
          Check that {name} is the one asking: whoever has the new address can open the account. Wayside Table
          signs {name} out everywhere, removes their passkeys{told ? `, and emails ${told}` : ""}.
        </p>
        <Field
          label="New email address"
          type="email"
          autoComplete="off"
          value={address}
          error={onField ? save.error.message : undefined}
          onChange={(e) => setAddress(e.target.value)}
        />
        {save.failed && !onField && <InlineError>{whyNot(save.error, "set the address")}</InlineError>}
      </Form>
    </Modal>
  );
}

/* ── Handing the server on (D68, IS-397) ─────────────────────────────────── */

/** `admins` is undefined until they are read; `onRetry` is for when that failed. */
function HandServerModal({ open, onClose, admins = [], loading, failed, onRetry, onDone }) {
  // Not reset by an effect: the parent remounts this component (a fresh `to`)
  // each time it opens, per its own `key`. Until it is touched, `value` below
  // falls back to the first administrator, which is what a fresh open shows.
  const [to, setTo] = useState("");
  const offer = useAsync(async () => {
    await offerServerOwnership(to || admins[0]?.id);
    onDone();
  });

  return (
    <Modal
      open={open}
      onClose={() => !offer.busy && onClose()}
      tier="confirm"
      title="Hand this server on"
      confirmLabel={offer.busy ? "Offering…" : "Offer it"}
      confirmVariant="primary"
      busy={offer.busy}
      confirmWhy={
        admins.length > 0
          ? undefined
          : failed
            ? "Wayside Table couldn’t load the administrators."
            : loading
              ? "The list of administrators is loading."
              : "There’s no other administrator to offer it to yet."
      }
      onConfirm={() => offer.run()}
    >
      <p style={{ margin: 0 }}>
        Only another administrator can take it. They get an offer and have 7 days to accept; until they do
        nothing changes, and you stay its owner. Afterwards you stay an administrator.
      </p>
      {admins.length === 0 && failed ? (
        <InlineError onRetry={onRetry}>Wayside Table couldn’t load the administrators.</InlineError>
      ) : admins.length === 0 && loading ? (
        <Busy>Loading the administrators…</Busy>
      ) : admins.length === 0 ? (
        <p className="form__hint">There is no other administrator to offer it to yet.</p>
      ) : (
        <Select
          label="New owner"
          value={to || admins[0]?.id || ""}
          onChange={(e) => setTo(e.target.value)}
          options={admins.map((a) => ({ value: a.id, label: a.effective_display_name }))}
        />
      )}
      <p className="form__hint">
        Nobody can remove the owner as an administrator or delete the account, so this
        server always has someone who answers for it.
      </p>
      {offer.failed && <InlineError>{whyNot(offer.error, "make the offer")}</InlineError>}
    </Modal>
  );
}

/* ── Pausing new accounts (#1152) ────────────────────────────────────────── */

function SignUps() {
  const load = useAsync(fetchSignUps, { immediate: true });
  const save = useAsync((paused) => pauseSignUps(paused));
  if (load.status !== "done" && !load.failed) return null;
  const paused = (save.status === "done" ? save.result : load.result)?.paused;
  return (
    <Section title={<><Icon name="invite" /> New accounts</>}>
      {load.failed ? (
        <InlineError onRetry={load.retry}>Wayside Table couldn’t load this setting.</InlineError>
      ) : (
        <Toggle
          label="Pause new accounts"
          hint="Only someone who opens a campaign’s invite link can make an account. Everyone who has one can still sign in."
          checked={paused}
          disabled={save.busy}
          onChange={() => save.run(!paused)}
        />
      )}
      {save.failed && <InlineError>{whyNot(save.error, "save it")}</InlineError>}
    </Section>
  );
}

/* ── D56: who a GM can find by name (IS-382) ─────────────────────────────── */

function SearchScope() {
  const load = useAsync(fetchMemberSearchScope, { immediate: true });
  const save = useAsync((scope) => saveMemberSearchScope(scope));
  if (load.failed) {
    return (
      <Section title={<><Icon name="search" /> Who a GM can find by name</>}>
        <InlineError onRetry={load.retry}>Wayside Table couldn’t load this setting.</InlineError>
      </Section>
    );
  }
  if (load.status !== "done") return null;
  const scope = save.status === "done" ? save.result.scope : load.result.scope;
  return (
    <Section title={<><Icon name="search" /> Who a GM can find by name</>}>
      <p className="muted" style={{ maxWidth: "64ch", marginTop: 0 }}>
        When a GM adds someone to a campaign by name, the search reaches…
      </p>
      <Choices
        legend="Who a GM can find"
        name="member-search-scope"
        value={scope}
        onChange={(v) => save.run(v)}
        options={[
          {
            value: "anyone",
            title: "Anyone on this server",
            description: "Right for a private server where everyone knows everyone.",
          },
          {
            value: "played_with",
            title: "Only people they have played with",
            description: "In a campaign with them, now or before. Anyone else joins by an invite link.",
          },
        ]}
      />
      <p className="form__hint">
        The line under a GM’s search box says which is in force, because it changes what “no account found” means.
      </p>
      {save.failed && <InlineError>{whyNot(save.error, "save it")}</InlineError>}
    </Section>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

const detailsId = (userId) => `user-${userId}-details`;

/** How many accounts one read brings back (#1670). */
const USERS_SHOWN = 100;

export default function AdminUsers() {
  const { user: me } = useAuth();
  // `keep`: a change reads the list again, and the table must not go away
  // under the button that was just pressed (#1686).
  const list = useShowMore((limit) => fetchAdminUsers({ limit }), USERS_SHOWN);
  // Their own read: an administrator can be past the end of the rows shown.
  const adminList = useAsync(fetchAdministrators, { immediate: true, keep: true });
  const ownerInfo = useAsync(fetchServerOwner, { immediate: true, keep: true });
  const [working, setWorking] = useState(false); // Undo or Withdraw, on its way
  const [expanded, setExpanded] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [undo, setUndo] = useState(null); // { user } just demoted
  const [makeTarget, setMakeTarget] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [addressTarget, setAddressTarget] = useState(null);
  const [addressSet, setAddressSet] = useState(null); // the account just given one
  const ways = useAsync(fetchWays, { immediate: true });
  const [handingOn, setHandingOn] = useState(false);

  const [withdrawn, setWithdrawn] = useState(null); // the offer just taken back, until the server says so
  const table = useRef(null);
  const offered = ownerInfo.result?.open_offer ?? null;
  const openOffer = offered && offered.id !== withdrawn ? offered : null;

  const readPeople = () => {
    list.retry();
    adminList.retry();
  };

  const reload = () => {
    readPeople();
    ownerInfo.retry();
  };

  const removeAdmin = async (target) => {
    setActionError(null);
    try {
      await setAdminStatus(target.id, false);
      setUndo({ user: target });
      readPeople();
    } catch (e) {
      setActionError(
        `${target.effective_display_name} is still an administrator. ${whyNot(e, "make the change")}`,
      );
    }
  };

  const undoRemove = async () => {
    if (!undo || working) return;
    setActionError(null);
    setWorking(true);
    try {
      await setAdminStatus(undo.user.id, true);
      setUndo(null);
      readPeople();
      // The banner goes and takes its button with it: back to their row.
      focusSoon(() => document.getElementById(detailsId(undo.user.id)) ?? table.current);
    } catch (e) {
      setActionError(
        `${undo.user.effective_display_name} is still not an administrator. ${whyNot(e, "make the change")}`,
      );
    } finally {
      setWorking(false);
    }
  };

  const cancelOffer = async () => {
    if (!openOffer || working) return;
    setActionError(null);
    setWorking(true);
    try {
      await cancelServerOwnershipOffer(openOffer.id);
      setWithdrawn(openOffer.id);
      reload();
      focusSoon(() => table.current);
    } catch (e) {
      setActionError(`The offer still stands. ${whyNot(e, "withdraw it")}`);
    } finally {
      setWorking(false);
    }
  };

  const users = list.rows ?? [];
  const admins = adminList.result?.filter((u) => u.is_admin && u.id !== me?.id);

  return (
    <AdminDoc section="Users" lead="Everyone with an account on this server. Open a row to see their campaigns.">
      {actionError && (
        <Banner kind="warn" title="It didn’t change">
          {actionError}
        </Banner>
      )}
      {undo && (
        <Banner
          kind="quiet"
          title={`${undo.user.effective_display_name} is no longer an administrator`}
          actions={
            <Button size="sm" busy={working} onClick={undoRemove}>
              Undo
            </Button>
          }
        />
      )}
      {addressSet && (
        <Banner title={`${addressSet.effective_display_name} has a new address`}>
          They sign in with {addressSet.sign_in_email} from now on.
        </Banner>
      )}
      {me?.is_server_owner && ownerInfo.failed && (
        <InlineError onRetry={ownerInfo.retry}>
          Wayside Table couldn’t check whether you’ve offered this server to someone.
        </InlineError>
      )}
      {me?.is_server_owner && openOffer && (
        <Banner
          kind="quiet"
          title={`Offered to ${admins?.find((a) => a.id === openOffer.to_user_id)?.effective_display_name ?? "an administrator"}`}
          actions={
            <Button size="sm" busy={working} onClick={cancelOffer}>
              Withdraw the offer
            </Button>
          }
        >
          They have 7 days to accept. Nothing changes until then.
        </Banner>
      )}

      {list.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load the accounts" actions={<Button size="sm" onClick={reload}>Try again</Button>}>
          {list.result ? "What’s shown here may be out of date." : "Nothing has changed."}
        </Banner>
      )}
      {!list.rows ? (
        !list.failed && <Busy>Loading everyone…</Busy>
      ) : (
        <Section first>
          {/* A tab stop on the scrolling box is what lets a keyboard scroll it. */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div className="tscroll" role="region" aria-label="Everyone on this server" tabIndex={0} ref={table}>
            <table className="atbl atbl--wide">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th className="atbl__date">Last here</th>
                  <th className="atbl__date">Joined</th>
                  <th>
                    <span className="sr-only">Role</span>
                  </th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => {
                  const open = expanded === u.id;
                  const isMe = u.id === me?.id;
                  return (
                    <Fragment key={u.id}>
                      <tr onClick={() => setExpanded(open ? null : u.id)} style={{ cursor: "pointer" }}>
                        <td>
                          <span className="atbl__name">
                            <button
                              type="button"
                              className="atbl__exp"
                              id={detailsId(u.id)}
                              aria-label={`Details for ${u.effective_display_name}`}
                              aria-expanded={open}
                              onClick={(e) => {
                                e.stopPropagation();
                                setExpanded(open ? null : u.id);
                              }}
                            >
                              <span aria-hidden="true">{open ? "▾" : "▸"}</span>
                            </button>{" "}
                            <b>{u.display_name_override ? u.effective_display_name : u.display_name}</b>
                            {u.is_server_owner && <Chip kind="on">Owner</Chip>}
                          </span>
                          {u.display_name_override && <span className="atbl__sub2">account {u.display_name}</span>}
                        </td>
                        <td className="atbl__email">{u.email ?? "—"}</td>
                        <td className="atbl__date">{fmt(u.last_login_at)}</td>
                        <td className="atbl__date">{fmt(u.created_at)}</td>
                        <td className="atbl__nowrap">{u.is_admin && <Chip kind="on">Administrator</Chip>}</td>
                        <td className="rowacts" onClick={(e) => e.stopPropagation()}>
                          {isMe ? (
                            u.is_server_owner ? (
                              <Button size="sm" variant="ghost" onClick={() => setHandingOn(true)}>
                                Hand the server on…
                              </Button>
                            ) : (
                              <span className="faint">You</span>
                            )
                          ) : u.is_server_owner ? (
                            <span className="faint">Owns this server</span>
                          ) : (
                            <>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => (u.is_admin ? removeAdmin(u) : setMakeTarget(u))}
                              >
                                {u.is_admin ? "Remove administrator" : "Make administrator"}
                              </Button>{" "}
                              <Button size="sm" variant="ghost" onClick={() => setDeleteTarget(u)}>
                                Delete
                              </Button>
                            </>
                          )}
                        </td>
                      </tr>
                      {open && (
                        <tr className="atbl__sub">
                          <td colSpan={6}>
                            <UserCampaigns userId={u.id} />
                            {/* Rare, and only for someone locked out, so not on every row. */}
                            {ways.result?.email && !isMe && !u.is_server_owner && (me?.is_server_owner || !u.is_admin) && (
                              <FormActions>
                                <Button size="sm" onClick={() => setAddressTarget(u)}>
                                  Set a new address
                                </Button>
                              </FormActions>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
          <ShowMore list={list} focusList={() => table.current} />
        </Section>
      )}

      <SignUps />

      <SearchScope />

      <MakeAdminModal
        target={makeTarget}
        open={Boolean(makeTarget)}
        onClose={() => setMakeTarget(null)}
        onDone={() => {
          setMakeTarget(null);
          readPeople();
        }}
      />
      <DeleteUserModal
        // A fresh instance per target (and once more on close): its `del`
        // and derived `blocking` must not carry a previous account's error
        // into the next one, or into a re-open of the same row.
        key={`delete-${deleteTarget?.id ?? "closed"}`}
        target={deleteTarget}
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onDone={() => {
          setDeleteTarget(null);
          readPeople();
          // Their row is about to go, and the Delete button with it.
          focusSoon(() => table.current);
        }}
      />
      <AddressModal
        key={`address-${addressTarget?.id ?? "closed"}`}
        target={addressTarget}
        open={Boolean(addressTarget)}
        onClose={() => setAddressTarget(null)}
        onDone={(user) => {
          setAddressTarget(null);
          setAddressSet(user);
          readPeople();
        }}
      />
      <HandServerModal
        key={handingOn ? "hand-open" : "hand-closed"}
        open={handingOn}
        onClose={() => setHandingOn(false)}
        admins={admins}
        loading={!adminList.result && !adminList.failed}
        failed={adminList.failed}
        onRetry={adminList.retry}
        onDone={() => {
          setHandingOn(false);
          reload();
        }}
      />
    </AdminDoc>
  );
}
