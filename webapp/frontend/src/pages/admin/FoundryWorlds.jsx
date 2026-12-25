/**
 * Foundry worlds on your network (#1428): each paired world, with a button to
 * let Wayside Table fetch character portraits from it on a private address (a
 * Foundry on the home network). The decision is per world: trusting one world
 * lets no other, whatever host it claims. The server clears it when the world
 * is paired again.
 */

import { useState } from "react";
import { Banner, Busy, Button, Section, useAsync } from "../../ui/index.js";
import { fetchFoundryWorlds, setFoundryWorldTrust } from "../../api/admin.js";

/** Strings for the Wording Review. */
export const FOUNDRY_WORLDS_TITLE = "Foundry worlds on your network";
export const FOUNDRY_WORLDS_HINT =
  "Let Wayside Table fetch character portraits from this Foundry server on your own network.";

function WorldRow({ world, onChange, onStale }) {
  const toggle = useAsync(async () => {
    try {
      onChange(await setFoundryWorldTrust(world.id, !world.trusted, world.origin));
    } catch (e) {
      // Paired again since the list was read: show the list as it is now.
      if (e?.status === 409) onStale(e.message);
      else throw e;
    }
  });
  return (
    <li className="row-wrap">
      <span>
        {world.world_title} · {world.campaign_name} · {world.host ?? "no address recorded"}
      </span>
      <Button
        size="sm"
        busy={toggle.busy}
        onClick={() => toggle.run()}
        why={!world.trusted && !world.host ? "Pair this world again so it has an address." : undefined}
      >
        {world.trusted ? "Stop trusting" : "Trust"}
      </Button>
      {toggle.failed && <span role="alert">{toggle.error?.message || "Not saved."}</span>}
    </li>
  );
}

function WorldList({ initial, onStale }) {
  const [worlds, setWorlds] = useState(initial.worlds);
  const replace = (row) => setWorlds((all) => all.map((w) => (w.id === row.id ? row : w)));
  if (worlds.length === 0) return <p className="form__hint">No Foundry world is paired yet.</p>;
  return (
    <>
      <p className="form__hint">{FOUNDRY_WORLDS_HINT}</p>
      <ul className="plain">
        {worlds.map((w) => (
          <WorldRow
            key={w.id}
            world={w}
            onChange={replace}
            onStale={onStale}
          />
        ))}
      </ul>
    </>
  );
}

export default function FoundryWorlds() {
  const load = useAsync(fetchFoundryWorlds, { immediate: true });
  const [stale, setStale] = useState(null);
  const onStale = (message) => {
    setStale(message);
    load.run();
  };
  return (
    <Section title={FOUNDRY_WORLDS_TITLE}>
      {stale && (
        <Banner kind="warn" title="That world has changed">
          {stale}
        </Banner>
      )}
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load the worlds" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <WorldList key={JSON.stringify(load.result)} initial={load.result} onStale={onStale} />
      )}
    </Section>
  );
}
