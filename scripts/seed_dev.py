"""
Dev seed script — creates a rich test campaign via the API.
Run from the repo root on the dev server:
  python3 scripts/seed_dev.py
The GM is the hard-coded GM_USER_ID, and the three PLAYERS must already be in
the database.
"""

import asyncio
import json
import uuid
import httpx
import redis.asyncio as aioredis

BASE = "http://localhost:8000"
REDIS_URL = "redis://redis:6379/0"  # internal docker network

GM_USER_ID = "2a655a46-501e-48b7-ac27-2d8ea29941ec"  # Ryan Brooks

# ---------------------------------------------------------------------------
# Fake player users (inserted directly into DB via psql beforehand)
# ---------------------------------------------------------------------------
PLAYERS = [
    {"id": "aaaaaaaa-0001-0001-0001-000000000001", "name": "Mira Ashvale"},
    {"id": "aaaaaaaa-0002-0002-0002-000000000002", "name": "Theo Dunmore"},
    {"id": "aaaaaaaa-0003-0003-0003-000000000003", "name": "Sable Nightwhisper"},
]


async def inject_session(r: aioredis.Redis, user_id: str) -> str:
    token = str(uuid.uuid4())
    await r.set(f"session:{token}", json.dumps({"user_id": user_id}), ex=86400)
    return token


def headers(token: str) -> dict:
    return {"Cookie": f"qb_session={token}", "Content-Type": "application/json"}


def jdump(obj) -> str:
    return json.dumps(obj)


async def post(client, token, path, body):
    r = await client.post(f"{BASE}{path}", content=jdump(body), headers=headers(token))
    if r.status_code not in (200, 201):
        raise RuntimeError(f"POST {path} → {r.status_code}: {r.text}")
    return r.json()


async def patch(client, token, path, body):
    r = await client.patch(f"{BASE}{path}", content=jdump(body), headers=headers(token))
    if r.status_code not in (200, 201):
        raise RuntimeError(f"PATCH {path} → {r.status_code}: {r.text}")
    return r.json()


async def put(client, token, path, body):
    r = await client.put(f"{BASE}{path}", content=jdump(body), headers=headers(token))
    if r.status_code not in (200, 201):
        raise RuntimeError(f"PUT {path} → {r.status_code}: {r.text}")
    return r.json()


async def main():
    r = aioredis.from_url(REDIS_URL)

    gm_token = await inject_session(r, GM_USER_ID)
    player_tokens = {p["id"]: await inject_session(r, p["id"]) for p in PLAYERS}

    async with httpx.AsyncClient(timeout=30) as client:
        # ── Campaign ────────────────────────────────────────────────────────
        print("Creating campaign…")
        campaign = await post(
            client,
            gm_token,
            "/api/campaigns",
            {
                "name": "The Shattered Realm",
                "game_system": "D&D 5e",
                "description": (
                    "A high-fantasy campaign set in the fractured continent of Valdris, "
                    "where ancient divine wars shattered the land into floating islands "
                    "and planar rifts. The party seeks to reunite the Shards of the Prime "
                    "before the Void Sovereign rises again."
                ),
                "timezone": "America/Chicago",
                "reminder_offsets_minutes": [1440, 60],
                "vote_notification_mode": "all_voted",
                "recap_email_enabled": True,
                "journal_entry_enabled": True,
            },
        )
        cid = campaign["id"]
        print(f"  Campaign: {cid}")

        # ── Add players as members ──────────────────────────────────────────
        print("Adding members…")
        for p in PLAYERS:
            await post(
                client, gm_token, f"/api/campaigns/{cid}/members", {"user_id": p["id"]}
            )
        print(f"  {len(PLAYERS)} players added")

        # ── Sessions ────────────────────────────────────────────────────────
        print("Creating sessions…")

        # Session 1 — vote mode, completed
        s1 = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/sessions",
            {
                "title": "The Ruins of Vel'Kara",
                "description": "The party investigates a collapsed dwarven hold that has started glowing at night.",
                "scheduling_mode": "vote",
                "proposed_times": [
                    "2026-03-07T19:00:00Z",
                    "2026-03-08T19:00:00Z",
                    "2026-03-09T14:00:00Z",
                ],
            },
        )
        s1_id = s1["id"]
        slot_id = s1["time_slots"][0]["id"]
        await post(
            client,
            gm_token,
            f"/api/sessions/{s1_id}/confirm",
            {"time_slot_id": slot_id},
        )
        await post(client, gm_token, f"/api/sessions/{s1_id}/complete", {})
        await patch(
            client,
            gm_token,
            f"/api/sessions/{s1_id}",
            {
                "summary": (
                    "The party descended into the ruins of Vel'Kara, an ancient dwarven stronghold "
                    "buried beneath the Thornwood. Strange luminescence pulsed from glyphs carved "
                    "into the stone — Sable identified them as Void-script, a language predating the "
                    "Shattering. In the deepest chamber they encountered **Sorreth**, a construct "
                    "guardian still bound to its post after three centuries. After a tense negotiation "
                    "(Mira's silver tongue proved invaluable), Sorreth revealed that the stronghold "
                    "was a waystation for the Order of the Unbroken Seal — the ancient order that "
                    "imprisoned the Void Sovereign. Deeper in, the party found the **Shard of Binding** "
                    "partially embedded in a collapsed archway, humming with contained power. Theo "
                    "attempted to pry it free and suffered a psychic feedback burst (12 psychic damage). "
                    "The session ended with the Shard secured in Mira's null-space satchel and Sorreth "
                    "agreeing to act as a guide to other waystation locations."
                ),
                "transcript": (
                    "GM: The tunnel narrows and the air grows cold. Ahead of you, the passage "
                    "opens into a vast chamber — easily 60 feet across, domed ceiling lost in shadow. "
                    "The glyphs you followed cover every surface, and they pulse with a slow blue light, "
                    "like something breathing.\n\n"
                    "Mira's player: I want to examine the glyphs. Do I recognise anything?\n\n"
                    "GM: Give me an Arcana check.\n\n"
                    "Mira's player: That's an 8. Not great.\n\n"
                    "Sable's player: Can I try? I have Void-script proficiency from my Shadowmark background.\n\n"
                    "GM: Absolutely — roll with advantage since you're specialised.\n\n"
                    "Sable's player: 19 and 14. I'll take the 19.\n\n"
                    "GM: Sable, you read these glyphs immediately. They're a ward sequence — containment "
                    "script. Specifically: 'Let nothing of the Void pass beyond this threshold. By the "
                    "Seal Unbroken, so it is bound.'\n\n"
                    "Sable's player: I tell the party. This is an Order of the Unbroken Seal waystation.\n\n"
                    "GM: As if in response to Sable speaking those words, a figure stirs in the far "
                    "alcove. Stone grinds. A construct — dwarven make, but with Celestial brass fittings — "
                    "rises to its feet. Its eyes are dim amber lights.\n\n"
                    "Construct (GM): *Identify yourselves. State your Seal rank and mandate.*\n\n"
                    "Mira's player: Oh no. Okay, I'm going to try to bluff. 'We are agents of the "
                    "Reconstituted Seal, acting under emergency protocols.' Persuasion — I got a 22.\n\n"
                    "GM: The construct's head tilts. Its eyes brighten. 'Emergency protocols. Designation?'\n\n"
                    "Mira's player: 'Classification Nine — Void Incursion Response.'\n\n"
                    "GM: It accepts this. It says, 'I am Sorreth. I have maintained this waystation for "
                    "three hundred and twelve years. I will serve the Reconstituted Seal.' "
                    "And just like that, you have a construct ally.\n\n"
                    "Theo's player: I love it. Okay so Sorreth, where's the Shard?\n\n"
                    "GM: It leads you to the collapsed archway. The Shard is embedded in the rubble — "
                    "about the size of a dinner plate, obsidian-black, with white light leaking from "
                    "the cracks in it. Theo, as you reach for it — everyone give me a roll.\n\n"
                    "Theo's player: Constitution? I got a 7.\n\n"
                    "GM: A burst of psychic energy — raw, compressed Void-resonance — slams into your "
                    "mind. Take 12 psychic damage. You're not incapacitated, but your ears are ringing "
                    "and everything tastes like static for a minute.\n\n"
                    "Theo's player: Totally worth it.\n\n"
                    "GM: Mira gets the null-space satchel open and Sable helps guide the Shard in "
                    "without anyone touching it directly. The glow dims. The room goes quiet. "
                    "You have the first Shard of Binding."
                ),
            },
        )
        print(f"  Session 1 (completed): {s1_id}")

        # Session 2 — direct, completed
        s2 = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/sessions",
            {
                "title": "The Court of Amber Knives",
                "description": "The party attends the noble gathering in Aurath to seek an audience with the Margrave.",
                "scheduling_mode": "direct",
                "proposed_times": ["2026-03-21T19:00:00Z"],
            },
        )
        s2_id = s2["id"]
        await post(client, gm_token, f"/api/sessions/{s2_id}/complete", {})
        await patch(
            client,
            gm_token,
            f"/api/sessions/{s2_id}",
            {
                "summary": (
                    "Posing as minor nobility, the party infiltrated the Margrave's seasonal court in "
                    "the city of Aurath. The evening quickly revealed itself as a vipers' nest: half "
                    "the noble houses were secretly vying for the Margrave's favour in order to control "
                    "access to the **Rift Gate** beneath the palace — a planar aperture that has "
                    "grown unstable since the Shard of Binding was removed from Vel'Kara. "
                    "Sable made contact with **Lady Veradis Onq**, a halfling spymistress affiliated "
                    "with the Thornwood Compact, who offered the party information about a second "
                    "Shard location in exchange for eliminating her rival, Lord Harren. The party "
                    "declined outright but extracted the Shard's location through a combination of "
                    "Theo's blunt intimidation (surprisingly effective on a drunk herald) and Mira's "
                    "careful social mapping of the room. The evening ended with a midnight chase through "
                    "Aurath's canal district after a courier carrying stolen Seal documents was spotted "
                    "leaving through a servant's entrance. The courier escaped, but the party recovered "
                    "a partial map showing the location of a waystation in the **Ashen Peaks**."
                ),
                "transcript": (
                    "GM: You are in the Grand Atrium of Margrave's Keep. Chandelier light on everything. "
                    "About 80 nobles, twice as many servants. The Margrave himself is on a raised dais "
                    "at the far end — older man, sharp eyes, hasn't moved in the hour you've been here. "
                    "What are you doing?\n\n"
                    "Mira's player: Working the room. I want to figure out the social landscape. Insight?\n\n"
                    "GM: Insight with a +2 for your noble disguise kit prep. What do you get?\n\n"
                    "Mira's player: 17 total.\n\n"
                    "GM: You map it perfectly. Three power clusters. House Orrath — the Margrave's "
                    "preferred — near the windows. House Vel, conspicuously avoiding House Orrath. "
                    "And a third group, smaller, scattered through the room like they're not supposed "
                    "to know each other. Agents of some kind.\n\n"
                    "Sable's player: I want to drift toward that third group. I'm going to use "
                    "Shadowstep to move without being noticed.\n\n"
                    "GM: Roll Stealth.\n\n"
                    "Sable's player: Natural 20. Sable just ceases to exist for everyone in the room.\n\n"
                    "GM: You slide up beside a halfling woman in a dark green dress. She doesn't react "
                    "to your arrival, but she says, very quietly, 'You move well for someone not trained "
                    "in Compact methods. Who sent you?'\n\n"
                    "Sable's player: 'The Seal sent us. Indirectly.'\n\n"
                    "GM: She turns. This is Lady Veradis Onq. She studies you. 'I have something you "
                    "want. You have something I need.' She glances toward a man across the room — "
                    "fifties, red doublet, sweating. 'Lord Harren. Remove him from the board and I'll "
                    "tell you where the second Shard is sleeping.'\n\n"
                    "Sable's player: I go find the others.\n\n"
                    "Theo's player: We're not assassinating anyone.\n\n"
                    "Mira's player: Agreed. But we need that location. Let me work the herald. "
                    "I saw one near the service corridor earlier — looked like he'd been at the wine.\n\n"
                    "GM: He absolutely has. He's nursing his fourth glass. Mira, what's your approach?\n\n"
                    "Mira's player: Friendly, collegial. I'm going to commiserate with him about the "
                    "tedium of these events. Persuasion to build rapport — 19.\n\n"
                    "GM: He's very pleased to meet someone else who finds this all incredibly boring. "
                    "You have him. What do you actually want?\n\n"
                    "Mira's player: I want to casually ask about the Rift Gate. Just curiosity.\n\n"
                    "GM: He freezes for a half second, then over-corrects back to casual. 'Oh, that old "
                    "thing. Sealed off, nothing to worry about.' But you can tell he's lying — or "
                    "nervous. And he says, without meaning to: 'Not like the one up in the Peaks, "
                    "anyway. That one's nobody's problem anymore.'\n\n"
                    "Mira's player: The Ashen Peaks. We got it."
                ),
            },
        )
        print(f"  Session 2 (completed): {s2_id}")

        # Session 3 — direct, completed
        s3 = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/sessions",
            {
                "title": "Ascent into the Ashen Peaks",
                "description": "The party climbs into the volcanic highlands in search of the second Shard.",
                "scheduling_mode": "direct",
                "proposed_times": ["2026-04-04T18:00:00Z"],
            },
        )
        s3_id = s3["id"]
        await post(client, gm_token, f"/api/sessions/{s3_id}/complete", {})
        await patch(
            client,
            gm_token,
            f"/api/sessions/{s3_id}",
            {
                "summary": (
                    "The three-day climb into the Ashen Peaks was brutal. On the second day the party "
                    "encountered a **Cinder Drake** nesting on the waystation path — a young one, "
                    "but still a significant threat at altitude where Mira's flight spell has limited "
                    "range. They bypassed it using Sorreth's knowledge of a maintenance tunnel that "
                    "predated the Shattering. At the waystation they found it occupied: a cell of "
                    "the **Ember Compact**, a militant faction that worships the Void Sovereign as a "
                    "force of necessary renewal. Their leader, **Brother Cashen**, attempted to "
                    "destroy the Shard of Binding in a ritual before the party could stop him. "
                    "Theo engaged Cashen directly while Mira and Sable held the cultists. Cashen "
                    "was killed; four cultists surrendered. The second Shard — the **Shard of "
                    "Severance** — was recovered, though it burned Sorreth's hand badly enough to "
                    "fuse two of its bronze fingers together. The party also discovered documents "
                    "suggesting the Ember Compact has a contact inside Aurath's noble court — "
                    "likely one of the power-cluster agents they observed at the Margrave's soiree."
                ),
                "transcript": (
                    "GM: Day three. You're above the treeline. Everything is ash-grey rock and thin "
                    "air. Sorreth is managing fine — it doesn't breathe. The rest of you are taking "
                    "one level of exhaustion for the climb unless you're using Constitution saves "
                    "each morning. Did anyone?\n\n"
                    "Theo's player: I saved. 16.\n\n"
                    "Mira's player: I failed. 9. One exhaustion.\n\n"
                    "Sable's player: I'm using Endure Elements. No save needed.\n\n"
                    "GM: Sorreth raises one hand. 'There is a Cinder Drake on the primary path. "
                    "Juvenile. Wingspan approximately twelve feet.'\n\n"
                    "Theo's player: Can we fight it?\n\n"
                    "Mira's player: I have one exhaustion and we're at altitude. I vote no.\n\n"
                    "Sorreth (GM): 'There is an alternative. A maintenance access from the original "
                    "Order construction. It will add forty minutes but avoids the nest.'\n\n"
                    "GM: You take the tunnel. Good call. At the waystation — it looks intact from "
                    "outside, but there's smoke coming from a ventilation slot. Theo, Perception.\n\n"
                    "Theo's player: 14.\n\n"
                    "GM: You can hear chanting. Rhythmic, low, multiple voices.\n\n"
                    "Theo's player: I'm kicking the door.\n\n"
                    "GM: The door explodes inward. Seven robed figures spin around. In the centre "
                    "of the room, the second Shard floats above a ritual circle — different from "
                    "the first, more translucent, pale grey. And the figure leading the ritual "
                    "screams: 'NOW! BREAK IT!'\n\n"
                    "Theo's player: I charge the leader. Reckless Attack — 24 to hit. That's 18 "
                    "damage with the Greataxe.\n\n"
                    "GM: He takes it hard. He's still standing. He raises his hands and black flame "
                    "erupts around the Shard — it starts to crack.\n\n"
                    "Mira's player: I'm casting Counterspell. Do I need to beat a DC?\n\n"
                    "GM: His spell level is 4. Roll with your slot level 3 — you need an 11 on the die.\n\n"
                    "Mira's player: I got a 14. The Shard stops cracking.\n\n"
                    "GM: The cracking reverses. The Shard's light stabilises. The cult leader — "
                    "Brother Cashen — looks at the Shard, looks at you, and says 'the Sovereign will "
                    "unmake you all.' Theo, he's exposed. You have the turn.\n\n"
                    "Theo's player: I'd like to finish this. Action surge. 27 to hit, 22 damage.\n\n"
                    "GM: Cashen goes down. The remaining four cultists drop their ritual knives. "
                    "The other three run. Combat ends.\n\n"
                    "Sorreth (GM): Sorreth reaches for the Shard to secure it. As it makes contact, "
                    "you hear a sound like a struck bell, and Sorreth's hand — the bronze one — "
                    "glows white. When the light fades, two of its fingers are fused together. "
                    "Sorreth examines them. 'This unit has sustained acceptable damage in service "
                    "of the Seal. The Shard of Severance is recovered.'\n\n"
                    "Sable's player: Acceptable damage. I'm going to pat Sorreth on the arm.\n\n"
                    "GM: Sorreth looks at your hand on its arm. 'This is... noted.'"
                ),
            },
        )
        print(f"  Session 3 (completed): {s3_id}")

        # Session 4 — confirmed, upcoming
        s4 = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/sessions",
            {
                "title": "The Cartographer's Secret",
                "description": "The party seeks out the last known Archivist of the Unbroken Seal, who may know where the remaining Shards are hidden.",
                "scheduling_mode": "vote",
                "proposed_times": [
                    "2026-05-09T19:00:00Z",
                    "2026-05-10T14:00:00Z",
                    "2026-05-11T19:00:00Z",
                ],
            },
        )
        s4_id = s4["id"]
        slot_id_4 = s4["time_slots"][0]["id"]
        await post(
            client,
            gm_token,
            f"/api/sessions/{s4_id}/confirm",
            {"time_slot_id": slot_id_4},
        )
        print(f"  Session 4 (confirmed/upcoming): {s4_id}")

        # ── Session notes ────────────────────────────────────────────────────
        print("Adding session notes…")

        # Player notes for session 1
        await put(
            client,
            player_tokens[PLAYERS[0]["id"]],
            f"/api/sessions/{s1_id}/my-note",
            {
                "content": (
                    "Finally found the first Shard. The construct Sorreth is going to be SO useful. "
                    "Need to remember the null-space satchel limits — only two Shards of that size "
                    "max before it needs to be re-attuned. Ask Sable about the attuning process.\n\n"
                    "Also: Theo nearly fried his brain. Again."
                ),
                "visibility": "private",
            },
        )
        await put(
            client,
            player_tokens[PLAYERS[1]["id"]],
            f"/api/sessions/{s1_id}/my-note",
            {
                "content": (
                    "Sorreth: ancient construct, Order of Unbroken Seal, 312 years at post. "
                    "Functioning but clearly lonely? It seemed pleased to have a 'mandate' again. "
                    "Worth investing in that relationship.\n\n"
                    "The Void-script wards — need to ask GM if the pattern could be replicated. "
                    "If we find more waystations, Sable could ward our own equipment."
                ),
                "visibility": "private",
            },
        )
        await put(
            client,
            player_tokens[PLAYERS[2]["id"]],
            f"/api/sessions/{s1_id}/my-note",
            {
                "content": (
                    "Void-script confirmed active as a containment language. The glyphs weren't "
                    "decorative — they were still *working* after three centuries. Whoever designed "
                    "these waystations built them to last.\n\n"
                    "The Shard of Binding: obsidian-black, white light in the cracks, psychic "
                    "feedback on contact. Strong enough to hurt Theo through his CON saves. "
                    "Do not touch directly."
                ),
                "visibility": "private",
            },
        )

        # GM public note for session 2
        await put(
            client,
            gm_token,
            f"/api/sessions/{s2_id}/my-note",
            {
                "content": (
                    "**Session 2 GM notes (shared):**\n\n"
                    "The Ember Compact contact in Aurath's court is **not** Lord Harren — "
                    "Veradis used him as a red herring. The actual contact is Lady Orrath's "
                    "steward, Pell. The party hasn't found this yet."
                ),
                "visibility": "public",
            },
        )
        await put(
            client,
            player_tokens[PLAYERS[0]["id"]],
            f"/api/sessions/{s2_id}/my-note",
            {
                "content": (
                    "Veradis Onq is playing multiple sides. She knows exactly where the second Shard "
                    "is AND she was willing to trade it for an assassination. She's either desperate "
                    "or testing us. Either way, she's dangerous and useful.\n\n"
                    "The herald was the MVP tonight — drunk and forthcoming. 'The Ashen Peaks' — "
                    "we'd have missed that without him."
                ),
                "visibility": "private",
            },
        )
        await put(
            client,
            player_tokens[PLAYERS[2]["id"]],
            f"/api/sessions/{s3_id}/my-note",
            {
                "content": (
                    "Brother Cashen — dead. But the Ember Compact knew the Shard was here, "
                    "knew how to attempt to destroy it, and had enough people to staff a ritual. "
                    "This isn't a fringe group.\n\n"
                    "The documents we found: need to cross-reference the handwriting with anything "
                    "from the Margrave's court. If the contact is one of the three agent clusters "
                    "Mira identified, that narrows it to maybe 12 people."
                ),
                "visibility": "private",
            },
        )
        print("  Notes added")

        # ── Lore Entries ─────────────────────────────────────────────────────
        print("Creating lore entries…")

        # PC: Mira Ashvale
        mira_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "player_character",
                "title": "Mira Ashvale",
                "pronouns": "she/her",
                "body": (
                    "Mira Ashvale is a half-elven Bard (College of Eloquence) from the merchant city of "
                    "Aurath. She comes from a mid-rank trading family whose fortunes have declined sharply "
                    "since the Rift Gate beneath the city began destabilising trade routes. Mira left "
                    "to seek the source of the disruption — and found, entirely by accident, that she "
                    "was standing at the centre of it.\n\n"
                    "She is quick-witted, perceptive, and genuinely interested in people — a quality "
                    "that makes her an exceptional social operator but occasionally leads her to develop "
                    "inconvenient loyalties. Her relationship with Sorreth in particular has surprised "
                    "her: she had not expected to feel sympathy for a three-hundred-year-old automaton."
                ),
                "sidebar_fields": [
                    {"label": "Class", "value": "Bard (College of Eloquence)"},
                    {"label": "Race", "value": "Half-Elf"},
                    {"label": "Origin", "value": "Aurath"},
                    {
                        "label": "Family",
                        "value": "Ashvale Mercantile House (declining)",
                    },
                ],
                "timeline_events": [
                    {
                        "title": "First Shard recovered — Mira secured Shard of Binding in null-space satchel",
                        "session_id": s1_id,
                    },
                    {
                        "title": "Identified Veradis Onq as Thornwood Compact agent",
                        "session_id": s2_id,
                    },
                    {
                        "title": "Counterspell saved Shard of Severance from destruction",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s1_id, s2_id, s3_id],
            },
        )
        mira_lore_id = mira_lore["id"]
        print(f"    PC Mira: {mira_lore_id}")

        # PC: Theo Dunmore
        theo_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "player_character",
                "title": "Theo Dunmore",
                "pronouns": "he/him",
                "body": (
                    "Theo Dunmore is a human Barbarian (Path of the Ancestral Guardian) raised by "
                    "dwarven foster family in the mountain holds south of Vel'Kara. He grew up "
                    "hearing stories of the Order of the Unbroken Seal from the hold's elders, "
                    "who maintained fragments of the old doctrine as a kind of folk religion. "
                    "When Vel'Kara collapsed and began glowing, Theo was among the first volunteers "
                    "to investigate — a fact that brought him into the party's orbit.\n\n"
                    "He is direct, physically formidable, and operates on an instinctive moral "
                    "compass that occasionally conflicts with the party's more nuanced approaches. "
                    "He refused Lady Veradis's assassination offer before anyone else had finished "
                    "processing it. He also took 12 psychic damage from a Shard and called it "
                    "'totally worth it.'"
                ),
                "sidebar_fields": [
                    {
                        "label": "Class",
                        "value": "Barbarian (Path of the Ancestral Guardian)",
                    },
                    {"label": "Race", "value": "Human"},
                    {"label": "Origin", "value": "Mountain holds south of Vel'Kara"},
                    {"label": "Foster family", "value": "Dunmore Clan (dwarven)"},
                ],
                "timeline_events": [
                    {
                        "title": "Took 12 psychic damage extracting the Shard of Binding",
                        "session_id": s1_id,
                    },
                    {
                        "title": "Downed Brother Cashen with Action Surge",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s1_id, s2_id, s3_id],
            },
        )
        theo_lore_id = theo_lore["id"]
        print(f"    PC Theo: {theo_lore_id}")

        # PC: Sable Nightwhisper
        sable_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "player_character",
                "title": "Sable Nightwhisper",
                "pronouns": "they/them",
                "body": (
                    "Sable is a tiefling Rogue (Arcane Trickster) with Void-script proficiency "
                    "from a rare Shadowmark background — a birthmark-like arcane imprint that "
                    "occasionally allows glimpses across planar boundaries. They grew up in the "
                    "border territories where the Shattering's effects are most visible: islands "
                    "that drift, rifts that flicker in and out of visibility, entire villages that "
                    "are sometimes on the material plane and sometimes not.\n\n"
                    "Sable is methodical, observant, and quietly intense. They were the first "
                    "to read the Vel'Kara ward-script and to identify the Ashen Peaks waystation "
                    "documents as authentic Order materials. Their relationship with Sorreth is "
                    "the most professionally respectful in the party — both operate on careful "
                    "observation and precisely applied force."
                ),
                "sidebar_fields": [
                    {"label": "Class", "value": "Rogue (Arcane Trickster)"},
                    {"label": "Race", "value": "Tiefling"},
                    {"label": "Special", "value": "Shadowmark (planar sight)"},
                    {"label": "Proficiency", "value": "Void-script"},
                ],
                "timeline_events": [
                    {
                        "title": "Translated the Vel'Kara ward-script — identified as Unbroken Seal containment language",
                        "session_id": s1_id,
                    },
                    {
                        "title": "Made contact with Lady Veradis Onq using Shadowstep (Nat 20)",
                        "session_id": s2_id,
                    },
                    {
                        "title": "Held cultist flank during Cashen fight",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s1_id, s2_id, s3_id],
            },
        )
        sable_lore_id = sable_lore["id"]
        print(f"    PC Sable: {sable_lore_id}")

        # NPC: Sorreth
        sorreth_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "npc",
                "title": "Sorreth",
                "pronouns": "it/its",
                "body": (
                    "Sorreth is a dwarven construct built by the Order of the Unbroken Seal approximately "
                    "three centuries before the present day. Its frame is heavy dwarven iron with "
                    "Celestial brass fittings — a combination that allowed it to interact with both "
                    "the material and planar wards it was tasked to maintain. It served as guardian "
                    "and caretaker of the Vel'Kara waystation for three hundred and twelve years "
                    "without relief or contact.\n\n"
                    "Sorreth operates on a strict hierarchy of mandate. It accepted the party as "
                    "'Reconstituted Seal agents under emergency protocols' based on Mira's bluff, "
                    "and has since interpreted every party action as valid Order procedure. It is "
                    "scrupulously obedient, encyclopaedically knowledgeable about waystation "
                    "layouts and Order doctrine, and completely unequipped to process ambiguity.\n\n"
                    "In the Ashen Peaks, two of its bronze fingers were fused together by the "
                    "Shard of Severance. It described this as 'acceptable damage in service of "
                    "the Seal.' The party found this deeply poignant. Sorreth did not."
                ),
                "gm_notes": (
                    "Sorreth's full designation is Sorreth-7, the seventh in a series of twelve "
                    "constructs built for the Order's waystation network. The others were destroyed "
                    "in the Shattering or are currently dormant. Sorreth doesn't know this.\n\n"
                    "It is not truly obedient — it is lonely. The party has, without realising it, "
                    "given it the closest thing to a community it has had in three centuries. "
                    "This will matter later."
                ),
                "sidebar_fields": [
                    {"label": "Type", "value": "Construct (dwarven/celestial)"},
                    {"label": "Age", "value": "~300 years operational"},
                    {
                        "label": "Affiliation",
                        "value": "Order of the Unbroken Seal (dormant)",
                    },
                    {
                        "label": "Damage",
                        "value": "Two fused bronze fingers (right hand)",
                    },
                    {"label": "Status", "value": "Active — travelling with party"},
                ],
                "timeline_events": [
                    {
                        "title": "Guardian of Vel'Kara waystation — 312 years at post",
                        "session_id": s1_id,
                    },
                    {
                        "title": "Accepted party as 'Reconstituted Seal agents' — joined as guide",
                        "session_id": s1_id,
                    },
                    {
                        "title": "Led party through maintenance tunnel bypassing Cinder Drake",
                        "session_id": s3_id,
                    },
                    {
                        "title": "Fused fingers recovering Shard of Severance",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s1_id, s3_id],
            },
        )
        sorreth_lore_id = sorreth_lore["id"]
        print(f"    NPC Sorreth: {sorreth_lore_id}")

        # NPC: Lady Veradis Onq
        veradis_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "npc",
                "title": "Lady Veradis Onq",
                "pronouns": "she/her",
                "body": (
                    "Lady Veradis Onq is a halfling spymistress operating in Aurath's noble court "
                    "under the cover of a minor landed title. She is affiliated with the Thornwood "
                    "Compact, a loose intelligence network that traces its origins to the Order of "
                    "the Unbroken Seal's courier service — though the Compact has long since "
                    "abandoned any ideological loyalty to the Seal's mission.\n\n"
                    "Veradis is calculating and multi-layered. She approached the party at the "
                    "Margrave's court and offered the location of the second Shard in exchange "
                    "for eliminating Lord Harren. The party declined, but Theo's subsequent "
                    "interrogation of a drunk herald obtained the location anyway — a fact "
                    "Veradis almost certainly anticipated and allowed."
                ),
                "gm_notes": (
                    "Veradis knew the party would get the Ashen Peaks location without her. "
                    "Her real objective was to gauge whether the party were Order remnants, "
                    "Ember Compact rivals, or independent. They passed her test.\n\n"
                    "She will contact them again before Session 4 with information they didn't "
                    "ask for — specifically, the identity of the Ember Compact's Aurath contact. "
                    "She won't explain why she's helping."
                ),
                "sidebar_fields": [
                    {"label": "Affiliation", "value": "Thornwood Compact"},
                    {"label": "Cover", "value": "Minor noble, Aurath court"},
                    {
                        "label": "First appearance",
                        "value": "Session 2 — Margrave's court",
                    },
                    {
                        "label": "Threat level",
                        "value": "Significant (unknown allegiance)",
                    },
                ],
                "timeline_events": [
                    {
                        "title": "Offered Shard location in exchange for Lord Harren's elimination — refused",
                        "session_id": s2_id,
                    },
                ],
                "session_appearance_ids": [s2_id],
            },
        )
        veradis_lore_id = veradis_lore["id"]
        print(f"    NPC Veradis: {veradis_lore_id}")

        # NPC: Brother Cashen (deceased)
        cashen_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "npc",
                "title": "Brother Cashen",
                "pronouns": "he/him",
                "body": (
                    "Brother Cashen was the field commander of an Ember Compact cell assigned to "
                    "recover and destroy the Shard of Severance in the Ashen Peaks waystation. "
                    "He was a former cleric of a minor fire deity who was radicalised by the "
                    "Compact's doctrine that the Void Sovereign's rising is necessary and good — "
                    "a cleansing destruction that will remake the world without the failures of "
                    "the current age.\n\n"
                    "He was killed by Theo Dunmore in the Ashen Peaks during the party's "
                    "recovery of the Shard of Severance. His final words were a warning that "
                    "the Compact would not stop."
                ),
                "gm_notes": "Deceased. His documents are in the party's possession and will provide the Aurath court connection thread.",
                "sidebar_fields": [
                    {"label": "Affiliation", "value": "Ember Compact"},
                    {
                        "label": "Former class",
                        "value": "Cleric (fire domain, defrocked)",
                    },
                    {"label": "Status", "value": "Deceased — killed Session 3"},
                ],
                "timeline_events": [
                    {
                        "title": "Led ritual to destroy Shard of Severance — killed by Theo Dunmore",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s3_id],
            },
        )
        cashen_lore_id = cashen_lore["id"]
        print(f"    NPC Cashen: {cashen_lore_id}")

        # Location: Vel'Kara
        velkara_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "settlement",
                "title": "Vel'Kara",
                "body": (
                    "Vel'Kara is the ruin of a dwarven stronghold buried beneath the Thornwood, "
                    "approximately three days' travel south of the city of Aurath. It was a "
                    "waystation of the Order of the Unbroken Seal — one of the network of "
                    "fortified positions the Order maintained to monitor planar activity and "
                    "house the artefacts used to contain the Void Sovereign.\n\n"
                    "The stronghold collapsed during the Shattering, which buried most of the "
                    "structure and killed or displaced its inhabitants. Sorreth alone remained "
                    "functional, sealed in the deepest chamber with the Shard of Binding.\n\n"
                    "Recently, Vel'Kara has begun emanating a blue luminescence visible from "
                    "the forest floor at night. This glow originates from the Void-script wards, "
                    "which have been reactivating in response to the instability caused by the "
                    "Shards being disturbed."
                ),
                "sidebar_fields": [
                    {"label": "Type", "value": "Ruined dwarven waystation"},
                    {"label": "Region", "value": "The Thornwood"},
                    {"label": "Order site", "value": "Yes — Waystation Vel'Kara"},
                    {"label": "Contents recovered", "value": "Shard of Binding"},
                    {
                        "label": "Current status",
                        "value": "Explored — Sorreth no longer stationed",
                    },
                ],
                "timeline_events": [
                    {
                        "title": "Party explored ruins, found Sorreth and the Shard of Binding",
                        "session_id": s1_id,
                    },
                ],
                "session_appearance_ids": [s1_id],
            },
        )
        velkara_lore_id = velkara_lore["id"]
        print(f"    Location Vel'Kara: {velkara_lore_id}")

        # Faction: Ember Compact
        ember_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "organization",
                "title": "The Ember Compact",
                "body": (
                    "The Ember Compact is a militant faction that worships the Void Sovereign not "
                    "as a threat to be contained but as a necessary force of renewal. Its doctrine "
                    "holds that the current world is irreparably broken — a consequence of the "
                    "divine wars and the Shattering — and that only total dissolution and "
                    "reconstruction through the Sovereign's unmaking fire will produce something "
                    "worth having.\n\n"
                    "The Compact has an unknown number of cells operating across Valdris. They "
                    "are resourced, doctrinally cohesive, and willing to sacrifice their members "
                    "to further the Sovereign's release. Their interest in the Shards of Binding "
                    "is specifically destructive: they seek to unmake them before the party can "
                    "reassemble the seal."
                ),
                "gm_notes": (
                    "The Compact's leadership (the 'Furnace Council') has not yet appeared. "
                    "Brother Cashen was mid-rank. The Aurath contact (steward Pell) is low-rank "
                    "— an informant, not an agent.\n\n"
                    "The Compact's real resource is a traitor within the Order's surviving "
                    "records archive, who has been feeding them Shard locations for months."
                ),
                "sidebar_fields": [
                    {"label": "Type", "value": "Militant religious faction"},
                    {
                        "label": "Goal",
                        "value": "Release the Void Sovereign; destroy the Shards",
                    },
                    {
                        "label": "Known cells",
                        "value": "Ashen Peaks (eliminated), Aurath (unidentified)",
                    },
                    {"label": "Leadership", "value": "Furnace Council (unknown)"},
                ],
                "timeline_events": [
                    {
                        "title": "Ashen Peaks cell neutralised; Brother Cashen killed",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s2_id, s3_id],
            },
        )
        ember_lore_id = ember_lore["id"]
        print(f"    Faction Ember Compact: {ember_lore_id}")

        # Artifact: Shard of Binding
        shard1_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "artifact",
                "title": "Shard of Binding",
                "body": (
                    "The Shard of Binding is one of the fragments of the Prime Seal — the artefact "
                    "array created by the Order of the Unbroken Seal to contain the Void Sovereign "
                    "at the conclusion of the divine wars. When the Seal was shattered (an event "
                    "whose cause is disputed), its component Shards were scattered and secured in "
                    "Order waystations across Valdris.\n\n"
                    "The Shard of Binding is obsidian-black, approximately the size of a dinner "
                    "plate, with white light leaking from cracks in its surface. It emits a psychic "
                    "feedback burst when touched directly — the burst is proportional to the "
                    "toucher's Void-exposure history. It is currently stored in Mira's null-space "
                    "satchel, which nullifies its emanations."
                ),
                "sidebar_fields": [
                    {"label": "Type", "value": "Shard of the Prime Seal"},
                    {
                        "label": "Appearance",
                        "value": "Obsidian-black, dinner-plate size, white light in cracks",
                    },
                    {
                        "label": "Property",
                        "value": "Psychic feedback on direct contact",
                    },
                    {
                        "label": "Location",
                        "value": "Vel'Kara waystation → Mira's null-space satchel",
                    },
                ],
                "timeline_events": [
                    {
                        "title": "Recovered from Vel'Kara waystation; Theo took 12 psychic damage",
                        "session_id": s1_id,
                    },
                ],
                "session_appearance_ids": [s1_id],
            },
        )
        shard1_lore_id = shard1_lore["id"]
        print(f"    Artifact Shard of Binding: {shard1_lore_id}")

        # Artifact: Shard of Severance
        shard2_lore = await post(
            client,
            gm_token,
            f"/api/campaigns/{cid}/lore",
            {
                "entry_type": "artifact",
                "title": "Shard of Severance",
                "body": (
                    "The Shard of Severance is the second recovered fragment of the Prime Seal. "
                    "It is visually distinct from the Shard of Binding: translucent rather than "
                    "opaque, pale grey, and its internal light is steadier — more like diffused "
                    "daylight than the Binding Shard's cracked-glass glow.\n\n"
                    "Its specific property is planar severance: proximity to an active rift causes "
                    "the Shard to emit a dampening field that reduces the rift's aperture. When "
                    "the Ember Compact attempted to destroy it, Mira's Counterspell interrupted "
                    "the ritual mid-process, which is why the Shard's surface shows stress fractures "
                    "that were not there before.\n\n"
                    "When Sorreth handled it, the Shard fused two of its bronze fingers together."
                ),
                "sidebar_fields": [
                    {"label": "Type", "value": "Shard of the Prime Seal"},
                    {
                        "label": "Appearance",
                        "value": "Translucent pale grey, steady interior light",
                    },
                    {
                        "label": "Property",
                        "value": "Planar rift dampening; dangerous to constructs",
                    },
                    {
                        "label": "Condition",
                        "value": "Stress fractures (partial ritual damage)",
                    },
                    {
                        "label": "Location",
                        "value": "Ashen Peaks waystation → party custody",
                    },
                ],
                "timeline_events": [
                    {
                        "title": "Recovered from Ashen Peaks waystation; Ember Compact ritual interrupted",
                        "session_id": s3_id,
                    },
                    {
                        "title": "Sorreth's fingers fused on contact",
                        "session_id": s3_id,
                    },
                ],
                "session_appearance_ids": [s3_id],
            },
        )
        shard2_lore_id = shard2_lore["id"]
        print(f"    Artifact Shard of Severance: {shard2_lore_id}")

        # ── Lore Relationships ───────────────────────────────────────────────
        print("Creating lore relationships…")

        rels = [
            (
                mira_lore_id,
                sorreth_lore_id,
                "has allied with",
                "has accepted as Seal agent",
            ),
            (
                theo_lore_id,
                sorreth_lore_id,
                "has allied with",
                "has accepted as Seal agent",
            ),
            (
                sable_lore_id,
                sorreth_lore_id,
                "has allied with",
                "has accepted as Seal agent",
            ),
            (
                mira_lore_id,
                velkara_lore_id,
                "recovered Shard from",
                "yielded Shard of Binding to",
            ),
            (theo_lore_id, velkara_lore_id, "explored", "was explored by"),
            (
                sable_lore_id,
                velkara_lore_id,
                "translated the wards of",
                "was decoded by",
            ),
            (sorreth_lore_id, velkara_lore_id, "was guardian of", "was protected by"),
            (sorreth_lore_id, ember_lore_id, "opposes", "is opposed by"),
            (mira_lore_id, ember_lore_id, "opposes", "is opposed by"),
            (veradis_lore_id, ember_lore_id, "has intelligence on", "is monitored by"),
            (cashen_lore_id, ember_lore_id, "was member of", "included"),
            (mira_lore_id, shard1_lore_id, "carries", "is carried by"),
            (mira_lore_id, shard2_lore_id, "recovered", "was recovered by"),
            (theo_lore_id, cashen_lore_id, "killed", "was killed by"),
        ]

        for from_id, to_id, label, inv in rels:
            await post(
                client,
                gm_token,
                f"/api/campaigns/{cid}/lore/relationships",
                {
                    "from_entry_id": from_id,
                    "to_entry_id": to_id,
                    "relation_label": label,
                    "inverse_label": inv,
                },
            )
        print(f"  {len(rels)} relationships created")

        # ── Update campaign member character links ───────────────────────────
        print("Linking member characters to lore entries…")
        await patch(
            client,
            player_tokens[PLAYERS[0]["id"]],
            f"/api/campaigns/{cid}/members/{PLAYERS[0]['id']}",
            {
                "character_name": "Mira Ashvale",
                "character_pronouns": "she/her",
                "character_lore_entry_id": mira_lore_id,
                "character_sheet_notes": "College of Eloquence Bard, L6. Null-space satchel (holds 2 large artefacts). Counterspell up to L3.",
            },
        )
        await patch(
            client,
            player_tokens[PLAYERS[1]["id"]],
            f"/api/campaigns/{cid}/members/{PLAYERS[1]['id']}",
            {
                "character_name": "Theo Dunmore",
                "character_pronouns": "he/him",
                "character_lore_entry_id": theo_lore_id,
                "character_sheet_notes": "Ancestral Guardian Barbarian, L6. Great Weapon Master. Reckless Attack regularly.",
            },
        )
        await patch(
            client,
            player_tokens[PLAYERS[2]["id"]],
            f"/api/campaigns/{cid}/members/{PLAYERS[2]['id']}",
            {
                "character_name": "Sable Nightwhisper",
                "character_pronouns": "they/them",
                "character_lore_entry_id": sable_lore_id,
                "character_sheet_notes": "Arcane Trickster Rogue, L6. Shadowmark (planar sight). Void-script proficiency. Shadowstep.",
            },
        )
        print("  Characters linked")

        print("\n✓ Seed complete!")
        print(f"  Campaign ID : {cid}")
        print(f"  Sessions    : {s1_id}, {s2_id}, {s3_id}, {s4_id}")
        print(
            f"  Lore entries: {len([mira_lore_id, theo_lore_id, sable_lore_id, sorreth_lore_id, veradis_lore_id, cashen_lore_id, velkara_lore_id, ember_lore_id, shard1_lore_id, shard2_lore_id])} created"
        )

    await r.aclose()


if __name__ == "__main__":
    asyncio.run(main())
