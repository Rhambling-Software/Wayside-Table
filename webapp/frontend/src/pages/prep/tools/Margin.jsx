/**
 * The margin (PREP-2, PR-010): seven drawers beside the sheet, each a
 * disclosure button with a count line and, when it is open, its drawer under
 * it. One drawer is open at a time; pressing an open one closes it.
 *
 * The same margin is the phone's Tools sheet (D42, `ToolsSheet.jsx`): one
 * markup, placed differently.
 */

import { useEffect, useId, useState } from "react";
import { Icon } from "../../../ui/index.js";
import { fetchLoreEntriesPage } from "../../../api/campaigns.js";
import AiNeeds from "../../../components/AiNeeds.jsx";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { ArcsDrawer, QuestsDrawer, useOpen } from "./ArcsQuests.jsx";
import { ImprovDrawer } from "./Improv.jsx";
import { RulesDrawer, WikiDrawer } from "./Lookups.jsx";
import { NAME_KINDS, NamesDrawer } from "./Names.jsx";
import { NpcsDrawer } from "./Npcs.jsx";
import { usePrepTools } from "./PrepTools.jsx";

/** Each of these has a tool that needs no AI, so none goes with the campaign's switch (#1857, #1858). */
export const DRAWERS = [
  { id: "arcs", label: "Story arcs", icon: "storyline" },
  { id: "quests", label: "Quests", icon: "quests" },
  { id: "npcs", label: "NPCs", icon: "people" },
  { id: "names", label: "Names", icon: "edit" },
  { id: "improv", label: "Improv", icon: "highlights" },
  { id: "rules", label: "Rules & bestiary", icon: "rules" },
  { id: "wiki", label: "Wiki", icon: "wiki" },
];

/** The tools that need no AI, and so are there without it (#1858). */
const NO_AI = new Set(["names", "instant_npc", "npc_voice", "random_table"]);

/** Whether a run can be opened again: its tool has to be there (#1857). */
export const canReopen = (toolId, ai) =>
  Boolean(TOOL_HOME[toolId]) &&
  toolId !== "next_beat" &&
  (NO_AI.has(toolId) || (ai.on && (!ai.writing || TOOL_HOME[toolId].drawer !== "improv")));

/** Which drawer, and which tool in it, a tool id lives in (Re-open, `?tool=`). */
export const TOOL_HOME = {
  arc_suggester: { drawer: "arcs" },
  arcs: { drawer: "arcs" },
  next_beat: { drawer: "arcs" },
  threads: { drawer: "quests" },
  instant_npc: { drawer: "npcs", npc: "instant_npc" },
  npc_voice: { drawer: "npcs", npc: "npc_voice" },
  names: { drawer: "names" },
  description: { drawer: "improv", improv: "description" },
  random_table: { drawer: "improv", improv: "random_table" },
  loot_parcel: { drawer: "improv", improv: "loot_parcel" },
  rumor: { drawer: "improv", improv: "rumor" },
};

function useArticleCount(campaignId) {
  const [n, setN] = useState(null);
  useEffect(() => {
    fetchLoreEntriesPage(campaignId, { limit: 1 })
      .then((d) => setN(typeof d?.total === "number" ? d.total : null))
      .catch(() => setN(null));
  }, [campaignId]);
  return n;
}

const openCount = ({ rows, failed }) => (rows ? `${rows.length} open` : failed ? "Not loaded" : "…");

export function Margin({ tools, onTools, onBeat, inSheet = false }) {
  const { campaignId } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const arcs = useOpen(campaignId, "arcs");
  const quests = useOpen(campaignId, "quests");
  const articles = useArticleCount(campaignId);
  const base = useId();

  const counts = {
    arcs: openCount(arcs),
    quests: openCount(quests),
    npcs: "NPCs and voices",
    names: `${NAME_KINDS} kinds`,
    improv: ai.on ? "Read-aloud, tables, loot, rumors" : "Random tables",
    rules: "Search the packs",
    wiki: articles == null ? "Search the wiki" : `${articles} ${articles === 1 ? "article" : "articles"}`,
  };

  const drawer = (id) => {
    switch (id) {
      case "arcs":
        return <ArcsDrawer open={arcs} reopen={tools.reopen} onBeat={onBeat} />;
      case "quests":
        return <QuestsDrawer open={quests} />;
      case "npcs":
        return <NpcsDrawer tool={tools.npc} onTool={(npc) => onTools({ npc, reopen: null })} reopen={tools.reopen} />;
      case "names":
        return <NamesDrawer key={tools.reopen?.id ?? "new"} reopen={tools.reopen} />;
      case "improv":
        return (
          <ImprovDrawer tool={tools.improv} onTool={(improv) => onTools({ improv, reopen: null })} reopen={tools.reopen} />
        );
      case "rules":
        return <RulesDrawer />;
      case "wiki":
        return <WikiDrawer />;
      default:
        return null;
    }
  };

  const Tag = inSheet ? "div" : "aside";
  return (
    <Tag className={inSheet ? "margin margin--sheet" : "margin"} aria-label={inSheet ? undefined : "Tools"}>
      {!inSheet && <span className="label">Tools</span>}
      {inSheet && <AiNeeds reason={ai.writing} />}
      {DRAWERS.map((d) => {
        const open = tools.drawer === d.id;
        const panel = `${base}-${d.id}`;
        return (
          <div key={d.id} className="margin__item">
            <button
              type="button"
              className="btn tool"
              aria-expanded={open}
              aria-controls={open ? panel : undefined}
              onClick={() => onTools({ drawer: open ? null : d.id, reopen: open ? null : tools.reopen })}
            >
              <Icon name={d.icon} />
              <span className="tool__words">
                {d.label}
                <small>{counts[d.id]}</small>
              </span>
            </button>
            {open && (
              <div className="drawer" id={panel} role="region" aria-label={d.label}>
                {drawer(d.id)}
              </div>
            )}
          </div>
        );
      })}
    </Tag>
  );
}
