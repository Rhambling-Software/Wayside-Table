/**
 * ADMIN-11b · Browsing one pack (#1241, lane6f.html `packbrowse`; D307).
 *
 * Admin → Content packs → a pack → Browse: that pack's records only, by kind,
 * to check an import ("did the feats come through?"). A pack that is switched
 * off can still be browsed, and says plainly that nothing from it shows
 * anywhere else. GM-only records are in it. A record opens as the library's
 * does, with no actions: nothing here is used, only looked at.
 *
 * The pack's own details are `GET /admin/content-packs/{id}`; the kinds, a
 * kind's pages and a record are the `browse` routes beside it. Import
 * warnings are not kept on a pack (the import answers with them once), so
 * there is nothing to link to beyond the list.
 */

import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { Banner, Busy, Button, Chip, InlineError } from "../../ui/index.js";
import { fetchAdminUsers } from "../../api/auth.js";
import { fetchGameSystems } from "../../api/gameSystems.js";
import { enablePack, fetchPackEntry, fetchPackFilters, fetchPackKinds, fetchPackPage, getPack } from "../../api/contentPacks.js";
import { KindOpen, KindsGrid, fmt, useRulesBrowse } from "../wiki/rulesBrowse.jsx";
import { STATUS, onDay } from "../contentPacksShared.jsx";
import { AdminDoc } from "./AdminDoc.jsx";
import "../wiki/Rules.css";

const BACK = { label: "Content packs", to: "/admin/packs" };

export default function AdminPackBrowse() {
  const { packId } = useParams();
  const [pack, setPack] = useState({ status: "busy", data: null });
  const [attempt, setAttempt] = useState(0);
  const [systems, setSystems] = useState([]);
  const [names, setNames] = useState({});
  const [turningOn, setTurningOn] = useState(false);
  const [onError, setOnError] = useState(null);

  useEffect(() => {
    let gone = false;
    getPack(packId)
      .then((data) => !gone && setPack({ status: "done", data }))
      .catch(() => !gone && setPack({ status: "failed", data: null }));
    return () => {
      gone = true;
    };
  }, [packId, attempt]);

  useEffect(() => {
    let gone = false;
    fetchGameSystems()
      .then((list) => !gone && setSystems(list ?? []))
      .catch(() => {});
    fetchAdminUsers()
      .then((users) => !gone && setNames(Object.fromEntries(users.map((u) => [u.id, u.effective_display_name]))))
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, []);

  const browse = useRulesBrowse({
    enabled: pack.status === "done",
    scope: packId,
    fetchKinds: (signal) => fetchPackKinds(packId, { signal }),
    fetchPage: ({ signal, ...args }) => fetchPackPage(packId, { ...args, signal }),
    fetchFilters: ({ signal, ...args }) => fetchPackFilters(packId, { ...args, signal }),
  });
  const entry = { scope: packId, load: (id, signal) => fetchPackEntry(packId, id, { signal }) };

  const switchOn = async () => {
    setTurningOn(true);
    setOnError(null);
    try {
      await enablePack(packId);
      setAttempt((n) => n + 1);
    } catch (err) {
      setOnError(err?.message || "Wayside Table couldn’t switch it on. Try again.");
    } finally {
      setTurningOn(false);
    }
  };

  const p = pack.data;
  const off = p?.status === "disabled";
  const status = p ? (off ? { label: "Switched off", kind: "warn" } : (STATUS[p.status] ?? { label: p.status, kind: "default" })) : null;
  const system = p?.system_key ? systems.find((s) => s.key === p.system_key) : null;
  const details = p
    ? [
        system ? system.short_name || system.name : p.system_key,
        p.licence?.name || p.licence?.id || null,
        typeof p.counts?.records === "number" ? `${fmt(p.counts.records)} ${p.counts.records === 1 ? "record" : "records"}` : null,
        p.imported_at
          ? `loaded ${onDay(p.imported_at)}${names[p.imported_by] ? ` by ${names[p.imported_by]}` : ""}`
          : null,
      ]
        .filter(Boolean)
        .join(" · ")
    : null;

  let body;
  if (pack.status === "busy") body = <Busy>Loading the pack…</Busy>;
  else if (pack.status === "failed")
    body = <InlineError onRetry={() => setAttempt((n) => n + 1)}>The pack didn’t load.</InlineError>;
  else
    body = (
      <>
        {off && (
          <Banner
            kind="warn"
            title="This pack is switched off"
            actions={
              <Button busy={turningOn} onClick={switchOn}>
                Switch it on
              </Button>
            }
          >
            Nothing from it shows in campaigns or the library. Browsing it here is only for checking what it holds.
          </Banner>
        )}
        {onError && <InlineError>{onError}</InlineError>}
        {browse.kind ? (
          <KindOpen {...browse.kindOpen} entry={entry} />
        ) : (
          <KindsGrid
            kinds={browse.kinds}
            gm
            heading="What it holds"
            onRetry={browse.retryKinds}
            onOpen={browse.openKind}
          />
        )}
      </>
    );

  return (
    <AdminDoc
      section="Content packs"
      title={p?.name ?? "Content pack"}
      back={BACK}
      lead={
        p ? (
          <>
            <Chip kind={status.kind}>{status.label}</Chip> {details}
          </>
        ) : undefined
      }
    >
      {body}
    </AdminDoc>
  );
}
