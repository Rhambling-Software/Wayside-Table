"""Who is at the table, what their audio sounds like, and what the DB must say.

The roster is the part of the fixture that decides which *code paths* run, so
each entry exists to reach something specific rather than to fill a chair:

======  =========================  ======================================
Track   ``resolve_speakers`` path  Why it is in the scene
======  =========================  ======================================
Nix     GM member -> ``"GM"``      The reserved label; narration and NPCs
Astrid  linked -> character name   Overlap partner; the repeated line
Bryn    linked -> character name   Late joiner, first audio at 360 s
Corvin  unlinked -> display name   Third path, role ``unknown`` (#344)
Wren    linked -> character name   Quiet player, mostly out-of-game (#348)
Sol     linked -> character name   Silent track: full-length zeros (#432)
Kesh    no track at all            Presence-only, ``presence.json`` (#114)
======  =========================  ======================================

Discord ids are in the 9000... range, which is not a reachable snowflake, so a
copy-paste into a real system fails loudly instead of touching a real account.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from evals.synthetic_session.audio_chain import VoiceProfile

GM_ID = "900000000000000001"
ASTRID_ID = "900000000000000002"
BRYN_ID = "900000000000000003"
CORVIN_ID = "900000000000000004"
WREN_ID = "900000000000000005"
SOL_ID = "900000000000000006"
KESH_ID = "900000000000000007"


@dataclass(frozen=True)
class Speaker:
    key: str
    """Short name used in the authored script and as the clip filename prefix."""

    discord_user_id: str
    display_name: str
    """What the bot would have written into ``speakers.json``."""

    expected_label: str
    """What ``resolve_speakers`` must produce. Asserted exactly."""

    role: str
    """``gm`` | ``player`` | ``unknown`` -- the expected ``SpeakerIdentity.role``."""

    linked: bool
    """Whether a ``PlatformLink`` + ``CampaignMember`` row exists for them."""

    characters: tuple[str, ...] = ()
    profile: VoiceProfile | None = None
    has_track: bool = True
    silent: bool = False
    markers: tuple[str, ...] = field(default_factory=tuple)
    """Screened marker lexicon, filled in from ``screening.json`` by the builder."""


# -- Voice and channel profiles -----------------------------------------------
#
# Five distinct piper voices, five distinct signal paths. The levels and filters
# are what make the fixture stress the VAD floor and the bitrate ladder instead
# of presenting five identical clean channels.
PROFILES: dict[str, VoiceProfile] = {
    # The GM talks the most and is on a decent headset. Baseline everything.
    "nix": VoiceProfile(
        voice="en_GB-alan-medium",
        length_scale=0.88,
        noise_scale=0.667,
        noise_w_scale=0.8,
        level_db=0.0,
        mic_filter="highpass=f=80",
        bitrate_k=64,
    ),
    # A good client on a good connection: the top of the bitrate ladder.
    "astrid": VoiceProfile(
        voice="en_US-amy-medium",
        length_scale=0.98,
        noise_scale=0.667,
        noise_w_scale=0.8,
        level_db=-3.0,
        mic_filter="highpass=f=60",
        bitrate_k=96,
    ),
    # A poor connection: 32 kbps and a narrow, phone-shaped passband.
    "bryn": VoiceProfile(
        voice="en_US-joe-medium",
        length_scale=0.86,
        noise_scale=0.667,
        noise_w_scale=0.8,
        level_db=-6.0,
        mic_filter="highpass=f=200,lowpass=f=3400",
        bitrate_k=32,
    ),
    # The ~20 dB-down speaker (see SCENE README): a laptop mic across a room,
    # with the early reflection that comes with it. This is the entry that puts
    # the -45 dB VAD floor under load instead of leaving it unexercised. The
    # figure is measured, not assumed -- ``screen_markers.py --measure-vad``
    # reports the kept seconds this level actually yields.
    "corvin": VoiceProfile(
        voice="en_GB-northern_english_male-medium",
        length_scale=0.90,
        noise_scale=0.667,
        noise_w_scale=0.8,
        level_db=-20.0,
        mic_filter="highpass=f=120,aecho=0.8:0.85:18:0.12",
        bitrate_k=64,
    ),
    # The quiet player. Ordinary level on purpose: making the person who barely
    # speaks *also* the person 20 dB down would confound the two failure modes
    # the fixture wants to tell apart.
    "wren": VoiceProfile(
        voice="en_GB-jenny_dioco-medium",
        length_scale=1.00,
        noise_scale=0.667,
        noise_w_scale=0.8,
        level_db=-5.0,
        mic_filter="highpass=f=150",
        bitrate_k=32,
    ),
}


# -- Marker candidates, before screening --------------------------------------
#
# Invented proper nouns from the scene's own setting, one private lexicon per
# speaker. They are *candidates*: the spike found only three of eight invented
# names survived ASR on a word boundary, and the survivors did not follow any
# rule anyone could state in advance -- ``Copperkettle``, a compound of two very
# common words, came back *copperkittle*, while ``Thistledown`` was perfect. So
# these get rendered, encoded, transcribed and filtered before any of them is
# committed. See ``screen_markers.py`` and the screening table in README.md.
#
# The pool is deliberately over-provisioned (~9 per speaker for a target of 4-6
# survivors) because a ~40% loss rate is what the spike measured.
MARKER_CANDIDATES: dict[str, tuple[str, ...]] = {
    "nix": (
        "Halloway",
        "Tidewrack",
        "Saltmarrow",
        "Greyfallow",
        "Fenwarden",
        "Thornhallow",
        "Marlgate",
        "Oxenmere",
        "Stillbrook",
        # Carried over from the spike, where they survived on this same server.
        "Thistledown",
        "Quillfeather",
    ),
    "astrid": (
        "Ashenmoor",
        "Wildergarth",
        "Silverbeck",
        "Hollowmere",
        "Thistlewaite",
        "Farrowgate",
        "Larkspur",
        "Cobbleforth",
        "Pennywhistle",
        "Willowbank",
        "Highmarsh",
    ),
    "bryn": (
        "Duskwater",
        "Ravenstoke",
        "Hartsmere",
        "Nettleford",
        "Brindlestone",
        "Redhollow",
        "Emberly",
        "Cobblewick",
        "Fallowdene",
        "Longmarsh",
        "Aldenwick",
        "Kingsmere",
        "Weatherby",
    ),
    "corvin": (
        "Ironwold",
        "Mossbank",
        "Bracklewood",
        "Rushmeade",
        "Tallowfield",
        "Grimswater",
        "Hookline",
        "Barrowfen",
        "Whitmarch",
        "Netherby",
        "Stonecross",
        "Marshgate",
        "Farrindon",
        # Corvin's channel is the hard one -- 20 dB down, with a room
        # reflection -- and his first screening pass kept one marker of
        # thirteen where the clean channels kept four or five. His pool is
        # deliberately the largest for that reason, which is itself a finding:
        # marker survival is a property of the channel, not only of the word.
        "Coldbeck",
        "Draymoor",
        "Winterbourne",
        "Gorsemead",
        "Hobcross",
        "Tarnwater",
        "Ludworth",
        "Ormesby",
        "Peatling",
        "Whinmoor",
        "Cragside",
        "Bellhouse",
    ),
    "wren": (
        "Blackwillow",
        "Pinfold",
        "Sedgewick",
        "Marchbank",
        "Applewood",
        "Quillmoor",
    ),
}

# A carrier for screening. The marker sits mid-sentence with ordinary words on
# both sides, because that is where it will sit in the scene -- a name read out
# alone is an easier problem than the one the fixture actually poses.
SCREENING_CARRIERS: tuple[str, ...] = (
    "We should head back toward {marker} before the tide turns.",
    "Nobody has been to {marker} since the mill stopped.",
)

# How many independent renders each candidate must survive. piper has no seed,
# so two renders are two genuinely different pieces of audio; requiring both
# buys evidence that the marker survives the *voice*, not that one render was
# lucky.
SCREENING_TRIALS = len(SCREENING_CARRIERS)


SPEAKERS: tuple[Speaker, ...] = (
    Speaker(
        key="nix",
        discord_user_id=GM_ID,
        display_name="Nix",
        expected_label="GM",
        role="gm",
        linked=True,
        characters=(),
        profile=PROFILES["nix"],
    ),
    Speaker(
        key="astrid",
        discord_user_id=ASTRID_ID,
        display_name="Astrid",
        expected_label="Ilsa",
        role="player",
        linked=True,
        characters=("Ilsa",),
        profile=PROFILES["astrid"],
    ),
    Speaker(
        key="bryn",
        discord_user_id=BRYN_ID,
        display_name="Bryn",
        expected_label="Rook",
        role="player",
        linked=True,
        characters=("Rook",),
        profile=PROFILES["bryn"],
    ),
    Speaker(
        key="corvin",
        discord_user_id=CORVIN_ID,
        display_name="Corvin",
        expected_label="Corvin",
        role="unknown",
        linked=False,
        characters=(),
        profile=PROFILES["corvin"],
    ),
    Speaker(
        key="wren",
        discord_user_id=WREN_ID,
        display_name="Wren",
        expected_label="Petra",
        role="player",
        linked=True,
        characters=("Petra",),
        profile=PROFILES["wren"],
    ),
    Speaker(
        key="sol",
        discord_user_id=SOL_ID,
        display_name="Sol",
        expected_label="Dunmar",
        role="player",
        linked=True,
        characters=("Dunmar",),
        profile=None,
        silent=True,
    ),
    Speaker(
        key="kesh",
        discord_user_id=KESH_ID,
        display_name="Kesh",
        expected_label="Marn",
        role="player",
        linked=True,
        characters=("Marn",),
        profile=None,
        has_track=False,
    ),
)

BY_KEY: dict[str, Speaker] = {s.key: s for s in SPEAKERS}
BY_ID: dict[str, Speaker] = {s.discord_user_id: s for s in SPEAKERS}

#: Speakers whose audio is rendered. Sol has a track but no clips (it is zeros);
#: Kesh has no track at all.
VOICED = tuple(s for s in SPEAKERS if s.profile is not None)

#: Speakers whose WAV appears in the assembled session directory.
TRACKED = tuple(s for s in SPEAKERS if s.has_track)
