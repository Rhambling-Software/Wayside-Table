/**
 * Settings → Content packs (CAMP-15): the rules and bestiary content loaded
 * for this campaign alone, and the form that loads one.
 *
 * **Built fresh, not on top of `components/ContentPacks.jsx`.** That component
 * served the legacy `/campaigns/:id/manage` (`CampaignDetail.jsx`, deleted by
 * lane 8 PR P5, #734 — `/manage` now redirects to the wiki's Party page), with
 * its own tests, and giving it a design-system skin here would have changed
 * that page mid-lane; leaving it alone and building this section in the kit
 * kept both honest at the time. What the two share is the API
 * module (`api/contentPacks.js`) and the rules that make this screen careful —
 * the affirmation's words are the server's, it re-arms on a 422 instead of
 * asking for a reload, and it is unticked after every import — so neither can
 * drift on the part that matters.
 *
 * **Shared with ADMIN-11 (lane 9 page 4d).** The list, a row, turning a pack
 * off (already admin-gated regardless of scope) and the load form live in
 * `contentPacksShared.jsx` now, taken by `pages/admin/AdminPacks.jsx` rather
 * than copied — see that module's own header for what differs by scope and
 * why it is never behaviour.
 *
 * **What a GM can do, and what is an administrator's.** Load, export and
 * remove are any GM's (`require_gm`). Turning a pack off and on is the answer
 * to a rightsholder's notice, so it is an administrator's even here (`CA-110`);
 * a GM who is not one sees no such control at all, rather than a greyed one.
 *
 * **What a pack's row offers depends on its state.** A pack still loading can
 * only be stopped, and one that would not load can only be removed: turning
 * off a pack that never loaded means nothing, and exporting one that is half
 * read is exporting nothing. A pack with no licence has no Export either — its
 * licence line already says why (`IS-188`).
 *
 * **Not built: giving a pack a licence (`IS-315`).** No endpoint sets one, so
 * the drawing's "Say what its licence is" would be a control that does nothing
 * (D36). The row still says plainly that nothing in the pack can be exported.
 */

import { useParams } from "react-router";
import { Icon, Section, SectionBoundary, useAsync } from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { CAMPAIGN_WHO, Loaded, LoadOne } from "./contentPacksShared.jsx";
import { listPacks } from "../api/contentPacks.js";
import { fetchCampaign, fetchMembers } from "../api/campaigns.js";
import { fetchGameSystems } from "../api/gameSystems.js";

const SECTION = settingsSection("packs");
const LEAD = "Rules and bestiary content for this campaign alone. Only its GMs can look things up in it, unless you say otherwise.";

function Packs({ campaignId }) {
  const { user } = useAuth();
  const admin = Boolean(user?.is_admin);

  const list = useAsync(() => listPacks({ scope: "campaign", campaignId }), { immediate: true });
  const systems = useAsync(fetchGameSystems, { immediate: true });
  const members = useAsync(() => fetchMembers(campaignId), { immediate: true });
  // D371: a 5e campaign's rules, so a pack of the other edition is labelled.
  const campaign = useAsync(() => fetchCampaign(campaignId), { immediate: true });
  const game = campaign.status === "done" ? campaign.result : null;
  const rules = game?.game_system_ref?.key === "dnd5e" ? (game.dnd5e_rules ?? "2024") : null;

  const systemList = systems.status === "done" ? (systems.result ?? []) : [];
  const systemName = (key) => {
    if (!key) return null;
    const s = systemList.find((x) => x.key === key);
    return s ? s.short_name || s.name : key;
  };
  // Who loaded a pack, by name. The member list is the page's to ask for; if
  // it does not come, a row just says when.
  const names = Object.fromEntries(
    (members.status === "done" ? (members.result ?? []) : []).map((m) => [m.user_id, m.display_name]),
  );

  return (
    <>
      <SectionBoundary name="Loaded here">
        <Section
          first
          title={
            <>
              <Icon name="rules" /> Loaded here
            </>
          }
        >
          <Loaded
            campaignId={campaignId}
            admin={admin}
            systemName={systemName}
            names={names}
            list={list}
            reload={list.retry}
            rules={rules}
          />
        </Section>
      </SectionBoundary>
      <SectionBoundary name="Load one">
        <Section
          title={
            <>
              <Icon name="add" /> Load one
            </>
          }
        >
          <LoadOne campaignId={campaignId} systems={systemList} onLoaded={list.retry} whoOptions={CAMPAIGN_WHO} defaultWho="gm" />
        </Section>
      </SectionBoundary>
    </>
  );
}

export default function CampaignSettingsPacks() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);
  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <Packs key={campaignId} campaignId={campaignId} />
    </SettingsSection>
  );
}
