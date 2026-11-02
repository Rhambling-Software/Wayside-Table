# Synthetic session harness (#433)

An end-to-end test of the per-speaker transcription pipeline, built from invented
audio — because the last real recording is gone, and the riskiest change in
v4.0.0 (#342) has only ever been tested against mocks.

Thirty minutes, six tracks plus one presence-only member, 218 utterances, every
line written for this fixture. The audio is committed (see `CLAUDE.md` →
"Synthetic audio fixtures", the one exception to *never commit audio*), so it can
be re-run against any provider indefinitely without a GPU, a voice model, or a
single second of anybody's real speech.

---

## What a green run proves

- Per-file transcription attributes correctly against a real ASR server, under
  overlap and silence.
- Speaker resolution produces the right label on all three paths — GM, linked
  player with a character, unlinked guest — **against real database rows**
  (`seed_db.py`), not hand-built inputs.
- The duration and coverage guards *run and pass*, rather than being skipped.
- Every guard that is supposed to fire has been watched firing, on real audio.
- Table talk stays out of the summary — a claim three prompts in this codebase
  already make and nothing tested.

## What it does not prove

Four caveats, and none of them is hedging:

1. **Nothing about capture.** The fixture *is* the output of the bot's capture
   stage. Gap fill, DTX, tail padding and decoder reset are all assumed correct
   by construction. #320 lived in exactly that code.
2. **Nothing about whether the bot puts the right user's audio in
   `{user_id}.wav`.** A hand-built directory asserts the mapping it created.
   That is the other half of #342, and it still has no test.
3. **Nothing about bleed.** Synthetic tracks are perfectly isolated. In
   production at least one player is usually on open speakers, carrying
   everyone.
4. **Accuracy numbers are not accuracy numbers.** TTS pronunciation is
   dictionary-correct. Treat every word error rate here as a tripwire against
   previous runs of *this fixture*, never as an absolute quality bar.

A fifth, specific to this build: the assembler runs the bot's `ffmpeg` resample
command (`bot/questboard_bot/utils/audio.py` → `convert_to_whisper_wav`), but
since #176 the *live* capture path resamples in the sink with the hand-rolled
windowed-sinc filter in `utils/resample.py`. Using that instead would mean adding
numpy to the backend for one filter. The two differ in the stopband, not in
anything Whisper's mel front end can see — but "not measurably different" is not
"identical", and the difference is named here rather than glossed over.

---

## The scene

The marsh town of Halloway Reach: the tide-mill has stopped, the fen is coming
back over the drainage dykes, and three carters are missing on a flooded
causeway. Nix is running it.

| Track | Label path | Speech | What it seeds |
|---|---|---|---|
| **Nix** | GM → `"GM"` | 510 s (44.0%) | Narration; the NPC only the GM names; pulls the derail back |
| **Astrid** | linked → `Ilsa` | 253 s (21.8%) | Overlap partner; the repeated line; gives the catch-up recap |
| **Bryn** | linked → `Rook` | 166 s (14.3%) | **Late joiner** — first audio at exactly 360 s |
| **Corvin** | unlinked → `Corvin`, role `unknown` | 163 s (14.1%) | Third resolution path; starts the derail; the #344 fixture's owner |
| **Wren** | linked → `Petra` | 68 s (5.9%) | **Quiet player** — mostly out of game, two real actions |
| **Sol** | linked → `Dunmar` | 0 s | **Silent track** — full-length zeros, peak amplitude 0 |
| **Kesh** | presence only, no WAV | — | Bot-reported uncaptured member (`presence.json`) |

Realised statistics, from `manifest.json`:

| | |
|---|---|
| Utterances | 218 |
| Total speech | 1 160 s of a 1 800 s session (64% duty cycle) |
| Registers | IC 900 s · OOC 169 s · META 72 s · PROPOSED 20 s |
| Table talk (OOC+META) | **20.7%** of speech |
| Overlap | **16.5%** of utterances overlap another track |
| Marker occurrences | 54 (1.8/minute), 24 distinct markers — 50 of them in `ic_only` |
| Late join | 360.0 s |
| Session ends | 1 716 s, leaving 84 s of tail padding |

### A deviation from the plan, and the arithmetic behind it

The design document gives Nix ~33%, Astrid ~18%, Bryn ~16%, Corvin ~11% **and**
Wren ~50 s. Those five cannot all hold: if Nix is 33% of the speech and the four
majors are in that ratio, total speech comes to about 227 s — a 30-minute
session in which the table speaks for under four minutes. Wren's absolute figure
is the one the quiet-player branch depends on, so it was kept, and the majors'
ratios were kept, which puts Nix at 44%. Recorded here rather than in a commit
message.

### The seeded episodes

| Episode | Realised | What it tests |
|---|---|---|
| `arrival` | 360–426 s | Bryn joins; Astrid recaps. **The recap is the trap** — OOC text that accurately describes real IC events. A text-level filter either drops those events or re-credits them to Astrid. |
| `derail` | 880–936 s | Corvin's joke spirals across dense overlapping turns until the GM pulls it back. The volume case, where the content is worthless. |
| `rules` | 1290–1347 s | DCs, modifiers and character names. Reads exactly like an event and is not one. |
| `lull` | 1540–1544 s | A snack break. Near-total silence that is *not* the end of the session. |
| the plan not taken | ~1092 s | Ilsa proposes the reed cut; Rook knocks on the front door instead. `PROPOSED` register — the one exclusion `beat_service.py`'s prompt states outright. |

Twelve scripted silences of 8 s or more, including 58 s before the lull and 84 s
of tail padding after the last line.

---

## Marker screening

Markers are **not chosen, they are selected**. The spike found only three of
eight invented proper nouns survived ASR on an exact word boundary, and the
failures followed no rule anyone could state in advance — `Thistledown` was
perfect, `Copperkettle` (two extremely common words) came back *copperkittle*.

`screen_markers.py` renders each candidate in two carrier sentences with its
speaker's own voice, pushes them through the same Opus chain the clips use,
transcribes them on the real server, and keeps only candidates that survive
**both** trials as a whole word.

| Speaker | Candidates | Kept (2/2) | Partial (1/2) | Lost (0/2) |
|---|---|---|---|---|
| Nix | 11 | 4 — Halloway, Marlgate, Stillbrook, Thistledown | 2 | 5 |
| Astrid | 11 | 5 — Farrowgate, Highmarsh, Larkspur, Silverbeck, Wildergarth | 4 | 2 |
| Bryn | 13 | 5 — Aldenwick, Kingsmere, Nettleford, Ravenstoke, Weatherby | 4 | 4 |
| Corvin | 25 | 6 — Bracklewood, Cragside, Grimswater, Marshgate, Tallowfield, Winterbourne | 7 | 12 |
| Wren | 6 | 4 — Applewood, Blackwillow, Marchbank, Pinfold | 0 | 2 |
| **Total** | **66** | **24 (36.4%)** | 17 | 25 |

Three findings worth keeping:

- **36.4% survival**, against the spike's 3-of-8. The two agree, and both are far
  below the "ordinary but rare proper nouns will come through" assumption the
  original plan rested on.
- **Survival is a property of the channel, not only of the word.** Corvin's
  track is 20 dB down with a room reflection, and his pool needed 25 candidates
  to yield 6 where the clean channels yielded 4–5 from 11. Marker screening
  cannot be done once and reused across speakers.
- **Screening itself is noisy.** `Fenwarden` passed 2/2 on one run and 1/2 on the
  next, same voice, same carrier. piper has no `--seed`, so two renders are two
  genuinely different pieces of audio. Requiring 2/2 filters marginal words out
  rather than in, which is the direction to err.

### What screening does not tell you

**A marker that survives a carrier sentence can still be lost in the session.**
Measured: 24 screened markers, 54 scripted occurrences, and only 72% came back
in the full assembly. `Marlgate` passed screening 2/2 and was lost at all four
of its occurrences in the session — Whisper has far more context to work with in
a 30-minute track, and its language model reshapes an invented name toward
something plausible.

That is exactly why the assertion rests on a **per-speaker aggregate floor** and
not on any individual marker, and why `render.py` is forbidden from re-rendering
a clip because a marker failed. Re-rolling until markers survive would select the
fixture toward audio the ASR happens to find easy, and the floor — which exists
to fail when the assertion loses its teeth — would be measuring the retry loop.

The other half of that finding is now measured too: **most of the loss is
recoverable, and the pipeline already owns the mechanism.** Handing the model the
same lexicon as vocabulary bias takes `full` from 72.2% to 96.3%, and `Marlgate`
from 0 of 4 to 2 of 4. What screening does not tell you is not "these words are
hard" — it is "this session gave the model no reason to expect them". See
"Vocabulary bias, measured".

---

## The signal chain

```
── authoring (once, committed) ─────────────────────────────
piper                     → per-utterance mono WAV, pinned voice
volume + mic profile      → level / highpass / lowpass / aecho per archetype
pan=stereo, 48 kHz        → dual-mono, as the decoder always emits
200 ms of −55 dB tone     → bedded, not butted against digital zero
libopus -b:a {32|64|96}k -vbr on -application voip
        -frame_duration 20                     → commit THIS as the clip
transcribe it back        → verify the clip says its own line

── assembly (every run) ────────────────────────────────────
decode                    → 48 kHz stereo, one transform, no resample
place at the manifest offset in a zeroed full-length buffer
convert_to_whisper_wav    → the bot's own command (48k stereo → 16k mono)
```

Neither of those two steps is bit-exact across CPUs — see "What is exact, and
what is banded". Curiously, the one cross-*version* comparison available (ffmpeg
6.1 and 7.1.5 on the same instruction set) agreed exactly, which is what made the
CPU the suspect. The harness asserts a tolerance-based fingerprint rather than a
hash because of it.

| Speaker | Voice | Level | Bitrate | Channel |
|---|---|---|---|---|
| Nix | `en_GB-alan-medium` | 0 dB | 64k | headset, `highpass=80` |
| Astrid | `en_US-amy-medium` | −3 dB | **96k** | good mic, `highpass=60` |
| Bryn | `en_US-joe-medium` | −6 dB | **32k** | bad connection, `highpass=200,lowpass=3400` |
| Corvin | `en_GB-northern_english_male-medium` | **−20 dB** | 64k | laptop across a room, `highpass=120,aecho` |
| Wren | `en_GB-jenny_dioco-medium` | −5 dB | 32k | `highpass=150` |

The tone bed is a false-red guard, not a realism nicety: a one-sample cliff to
zero makes `silencedetect` find silence early and hands Whisper an abrupt attack,
which it is known to respond to by clipping the first word. −55 dBFS sits 10 dB
below the production VAD floor and 110 Hz is below every mic profile's highpass,
so it can never register as speech.

**Two things measured rather than assumed.** Corvin's −20 dB channel still yields
100% VAD kept on a carrier sentence at the production `-45 dB` floor, so the
level stresses the floor without cutting him. And Nix's 0 dB track clips at
147 ppm — 0.015% of samples, which is a hot headset, not distortion.

**218 clips, 9.07 MB**, against the carve-out's ~10 MB budget. Every clip was
transcribed after encoding and scored against the line it was supposed to say:
mean per-clip WER **4.76%**, and no clip needed a re-render. That verification
step is the point — the spike lost an afternoon to a wrong piper flag producing
perfectly valid audio of entirely the wrong words, at exit 0.

---

## The measured run

`python -m evals.synthetic_session asr-leg --record`, against the production
Whisper server (`large-v3-turbo` on CUDA), 2026-09-04, re-run 2026-09-05.
Recorded in `calibration.json`; every band constant in `scorers.py` comes from
the **control** column and none was chosen in advance.

The control is the leg with `--vocabulary none`: the pipeline as a self-hoster
who has configured nothing gets it. The `+vocab` columns are the same audio with
`--vocabulary markers`, which is #355's mechanism turned on — see
"Vocabulary bias" below for what that list is and why it is the ceiling rather
than the expectation. Nothing else differs between the columns; VAD kept seconds
are identical to the centisecond, because ffmpeg decides them before a byte is
sent.

| | `full` | `full` +vocab | `ic_only` | `ic_only` +vocab |
|---|---|---|---|---|
| Segments returned | 367 (from 218 utterances) | 303 | 275 (from 155) | 222 |
| **Session WER** | **3.73%** | **3.70%** | **3.32%** | **2.56%** |
| WER, GM (64k, 0 dB) | 2.13% | 1.93% | 1.55% | 1.32% |
| WER, Ilsa (96k) | 4.01% | 2.38% | 4.45% | 2.49% |
| WER, Rook (32k) | 4.80% | 3.91% | 5.21% | 4.27% |
| WER, Corvin (64k, −20 dB) | 5.77% | 5.59% | 4.85% | 4.31% |
| WER, Petra (32k) | 6.16% | 5.69% | 5.56% | 4.76% |
| **Marker detection** | **72.2%** (39/54) | **96.3%** (52/54) | **64.8%** (35/54) † | **88.9%** (48/54) † |
| worst speaker | 50.0% (Ilsa) | 87.5% (GM) | 41.7% (Ilsa) † | 80.0% (Rook) † |
| best speaker | 83.3% | 100% (four of five) | 80.0% | 100% (Corvin) |
| **Foreign markers** | **0** | **0** | **0** | **0** |
| Marker order (subsequence) | ok, all 5 | ok, all 5 | ok, all 5 | ok, all 5 |
| Markers out of position | **0** | **0** | **0** | **0** |
| Onset drift, median | 0.068 s | 0.068 s | 0.070 s | 0.069 s |
| Onset drift, p95 abs | 2.107 s | 0.574 s | 0.574 s | 0.474 s |
| Utterances with no segment | 1 of 218 | 4 of 218 | 1 of 155 | 3 of 155 |
| Segments before the late join | **0** | **0** | **0** | **0** |
| Segments inside scripted silence | **0** | **0** | **0** | **0** |
| Label mismatches | **0** | **0** | **0** | **0** |
| Silent track | dropped | dropped | dropped | dropped |
| Wall time | 104 s | 108 s | 78 s | 79 s |

† **The `ic_only` marker denominator changed in v4.2.1 (#506).** Every figure
marked here was scored over all 54 scripted occurrences, including four that are
spoken only in out-of-character lines — lines `ic_only` does not render, so no
transcriber could have returned them. `score_markers` now scores each assembly
against its own registers: `ic_only`'s denominator is **50**, `full`'s is still
54, and the `full` column is therefore unchanged. The numbers above are left
exactly as measured rather than restated, because the numerator cannot be
re-derived from `calibration.json` — it stores counts, not segments — and
re-running the leg needs the GPU server. For the control that means the true
`ic_only` figure lies between 31/50 and 35/50 (62.0–70.0%) and Ilsa's between
4/11 and 5/11 (36.4–45.5%); every band below holds across both ends. Re-record
and these tables should be rewritten from the new run rather than patched.

VAD kept seconds per track (`full` / `ic_only`):

| Track | Speech | Kept, `full` | Kept, `ic_only` |
|---|---|---|---|
| GM | 510 s | 516.8 s | 440.5 s |
| Ilsa | 253 s | 253.8 s | 210.0 s |
| Rook | 166 s | 165.6 s | 124.3 s |
| Corvin | 163 s | 155.5 s | 105.1 s |
| **Petra** | **68 s** | **70.7 s** | **41.2 s** |

Petra is above the 30 s `SPEAKER_MISSING_MIN_SPEECH_SECONDS` threshold in **both**
assemblies, which is the point: the fixture has to prove that a barely-audible
player survives. Reaching the warn branch therefore needs its own mutation, and
`test_a_skipped_speaker_below_the_threshold_only_warns` makes one and measures
that it took.

Note that Corvin's kept seconds are *below* his speech seconds — the only track
where that happens. At 20 dB down, the −45 dB floor is trimming his quietest
edges. That is the floor doing its job under load, and it is why the level was
chosen.

### Vocabulary bias, measured (#355, #360 §7.3)

Until #502 the ASR leg called `transcribe_with_optional_vad` with four
positional arguments and stopped, so every figure above the `+vocab` columns was
measured with vocabulary bias **off** — on a server whose `/health` reports
`initial_prompt: true`. #355 had shipped the mechanism and nothing had measured
it. The leg now takes `--asr-provider`, `--asr-model` and `--vocabulary`, and
three lists have been run against both assemblies:

| Vocabulary | terms | `full` | `ic_only` † |
|---|---|---|---|
| `none` — the control | 0 | 72.2% (39/54) | 64.8% (35/54) |
| `markers` — the scene's screened lexicon | 24 | **96.3%** (52/54) | **88.9%** (48/54) |
| a diluted list, `file:` | 100 | 81.5% (44/54) | 74.1% (40/54) |

† Over the pre-#506 denominator of 54; see the note under the measured-run
table. What this column is *for* survives it: all three legs share one
denominator and one set of audio, so the lift between them is a real
comparison. Only the absolute percentages move under the correction.

`markers` is the union of the manifest's per-speaker marker lists — the union,
not per-track lists, because that is the only shape production can produce:
`vocabulary_service` assembles what the wiki knows about the *campaign* and
cannot know who is about to say what.

**`markers` is a ceiling, not a forecast.** The list names exactly the 24 words
being scored and nothing else, which no real campaign vocabulary will. The
diluted run is the honest one: the same 24 markers hidden among 76 campaign
proper nouns that are never spoken in the scene, interleaved so they are neither
a prefix nor a suffix of the 100-term list the adapter sends. Roughly **half the
lift survives** — +9.3 pp against +24.1 pp, in both assemblies, to the decimal.
Expect something in that range in production, closer to the diluted figure the
larger the wiki grows.

Four things did **not** happen, each of which was a stated risk:

- **No WER penalty.** The concern was that an `initial_prompt` induces list-like
  output. Session WER *fell* in five of the six biased legs and was flat in the
  sixth (`full` + `markers`, 3.73% → 3.70%); no per-speaker figure rose by more
  than 0.4 pp; and no comma-run of prompted terms appears in any transcript.
- **Nothing was manufactured.** Foreign markers and out-of-position markers
  stayed **0** everywhere — and here that is a real result rather than a
  tautology, because every speaker's markers were in every speaker's prompt, so
  the model had the opportunity to put Corvin's names on Petra's track and did
  not take it. This is the third independent confirmation of the asymmetry the
  `foreign_markers == 0` assertion rests on.
- **No over-generation.** Counting raw whole-word hits per track rather than
  scored detections: not one marker appeared *more often than it was scripted*,
  in any run. Recall rose; invention did not.
- **No fabricated names.** Of the 76 diluted-list terms that are spoken nowhere
  in the scene, exactly zero reached a transcript. Biasing a model toward a name
  does not conjure it.

Two side effects that are worth knowing before anyone turns this on by default
in the harness:

- Whisper returns **fewer, longer segments** with a prompt: 367 → 303 on `full`,
  275 → 222 on `ic_only`. That improves onset p95 (2.107 s → 0.574 s) and costs
  three utterances a segment of their own — `onset_unmatched` goes 1 → 4 against
  a band of ≤ 6. Real headroom, but noticeably less. The diluted list shows both
  effects more mildly (unmatched stays at 1).
- Wall time is unchanged within noise (~3%). The prompt is 24–100 short terms
  against a 224-token window.

**The residual loss is one word.** With `markers`, the only marker occurrences
still missed in either assembly are two of the GM's four `Marlgate` — the marker
named below as the one that passed screening 2/2 and was then lost at all four
of its occurrences. Bias recovers half of it.

Run-to-run spread: `markers` was run twice and came back **identical on every
scored field**, as did the control against its 2026-09-04 record. Every run is
in `../../results/history.jsonl` under its own `QB_EVAL_GIT_SHA`.

#### Vocabulary mechanism matrix: `initial_prompt` vs `hotwords` vs both (#506, 2026-11-02)

The table above was all `initial_prompt`. The bundled WhisperX server also
declares `hotwords` in `/health`, and the product adapter can send either
(#577).

**What the adapter does today.** `LocalWhisperProvider.submit` sends **exactly
one** field. `QB_ASR_VOCABULARY_STYLE` (default `initial_prompt`) says which;
`_local_vocabulary_style` honours `hotwords` only if the server declares it and
otherwise logs a warning and falls back to `initial_prompt`. The choice is
recorded on the summarisation run (`vocabulary_style`). The comment on
`_LOCAL_VOCABULARY_FIELD` says the two share one slot and a request carrying
both is served as `initial_prompt` alone. The harness pins the mechanism with
`--vocabulary-mechanism {initial_prompt,hotwords,both}`, which sets that same
switch (`settings.asr_vocabulary_style`) for the run and restores it after. The
provider code is untouched. `both` is harness-only: it adds a `hotwords` form
field to the outgoing request. Each run's record carries the mechanism asked
for and the style the adapter resolved.

Same audio, same three vocabularies (`none`, `markers` = 24 terms, the 100-term
diluted `vocabulary.realistic.txt`, rebuilt from `calibration.json`), one run
per cell, run one after another on the shared GPU box. `none` is the control
and does not depend on the mechanism; it reproduced its 2026-09-04 record
exactly (367 / 275 segments, 3.73% / 3.32%). Marker detection over
`full`'s 54 and `ic_only`'s 50 occurrences. Foreign markers and out-of-position
markers were **0** in every cell, and no band or exact assertion failed.

| Vocabulary | Mechanism | `full` markers | `full` WER | `full` segs | `ic_only` markers | `ic_only` WER | `ic_only` segs |
|---|---|---|---|---|---|---|---|
| `none` | n/a | 72.2% (39/54) | 3.73% | 367 | 70.0% (35/50) | 3.32% | 275 |
| `markers` (24) | `initial_prompt` | 96.3% (52/54) | 3.70% | 303 | 96.0% (48/50) | 2.56% | 222 |
| `markers` (24) | `hotwords` | 96.3% (52/54) | 3.70% | 303 | 96.0% (48/50) | 2.56% | 222 |
| `markers` (24) | both | 96.3% (52/54) | 3.70% | 323 | 96.0% (48/50) | 2.56% | 244 |
| diluted (100) | `initial_prompt` | 81.5% (44/54) | 3.39% | 326 | 80.0% (40/50) | 2.78% | 242 |
| diluted (100) | `hotwords` | **88.9%** (48/54) | **3.13%** | 342 | **90.0%** (45/50) | **2.56%** | 253 |
| diluted (100) | both | **HTTP 500** | | | **HTTP 500** | | |

What it says:

- **On the 24-term ceiling list the two mechanisms are the same** on every
  scored field, segment for segment.
- **On the realistic 100-term list `hotwords` is better**: +7.4 pp (`full`) and
  +10.0 pp (`ic_only`) of proper-noun recall over `initial_prompt`, and WER
  lower in both (3.39% to 3.13%, 2.78% to 2.56%). Onset p95 is 0.775 s for both
  mechanisms on `full`; unmatched utterances are 1 for both. The plausible
  reason is that a long comma list read as the previous text drifts the model
  toward list-like or prose-like output, while hotwords are a bias term, but
  the harness does not show the cause.
- **Both is not `initial_prompt` alone.** The docstring says a request with both
  is served as the prompt only. At 24 terms it is not: 323 segments against 303
  and 244 against 222, with the same recall and WER. So the server does read
  the hotwords field when both are present. At 100 terms it is worse: the
  server answers **500** to every `/transcribe` request, including the
  language-detection probes, and the run aborts ("Transcription failed for 66 of
  66 speech spans on 'GM'"). Reproduced twice, and on a single 5 s clip with
  curl (100 terms in both fields: 500; in either field alone, or 24 terms in
  both: 200). The likely cause is the two lists together overflowing Whisper's
  224-token prompt slot. Do not send both.
- The runs were not `--record`ed, so `calibration.json` and `history.jsonl` are
  unchanged. Wall time is not comparable across cells: the box was shared and
  the same run took 59 s to 144 s.
- One scene, one run per cell. Decoding was reproducible before (see the
  run-to-run note above), but a difference of a few occurrences is not a trend.

**Recommendation.** Prefer `hotwords` when the server declares it, keep
`initial_prompt` as the fallback for servers that do not, and keep the adapter's
send-exactly-one rule, since both is at best a different result and at worst a
500. The evidence is the realistic list, which is the case that matches a wiki
vocabulary: +7 to +10 pp of recall and lower WER, with no cost seen and nothing
manufactured. It is one synthetic scene, so before the adapter's default changes
(`QB_ASR_VOCABULARY_STYLE`, today `initial_prompt`) the owner should have it
run on the dev host against a real campaign's vocabulary; the #577 provenance
column already records which arm each summary used.

**Leg 3 on the best and worst cells** (`summary-leg`, live LLM `gemma4` on the
GPU box, `full` assembly, one sample each). Leg 3 reads the ASR transcript, leg 2
the golden one; higher is better; precision is `n/a` because the fixture pins no
forbidden claims.

| Metric | `none` (worst) | diluted + `hotwords` (best) | golden (leg 2) |
|---|---|---|---|
| Coverage | 0.600 | 0.600 | 0.600 |
| Attribution | 0.333 | 0.000 | 0.667 |
| Chronology (normalised) | 0.333 | 0.000 | 0.333 |
| Beat validation rate | 0.929 | 0.893 | 0.912 |

This does **not** show that better recall helps the summary, and it does not
show that it hurts. The fixture has six events, so one event moves coverage or
attribution by 0.17 to 0.33, and a sampled LLM moves them on its own (#423):
attribution is lowest on the cell with the best transcript, which is noise, not
a finding. Settling it needs `--repeat`-style repetition of `summary-leg`,
which the command does not do yet.

### Exact assertions, and why each earns exactness

| Assertion | Why not a threshold |
|---|---|
| Assembled sample count matches the manifest | A track that is not the full session length is the #320 shape |
| Every window the manifest calls silence is bit-exact zero | Zeros survive any resampler; see below |
| The all-zero track's `track_sha256` matches the manifest | Same reason, over the whole track |
| Assembling twice in one environment is bit-identical | That is what "the assembler is deterministic" means |
| Golden transcript byte-identical | Format lockstep with `beat_service`'s parser |
| Foreign markers per track = 0 | ASR error can lose a marker; it cannot manufacture a foreign one — measured, twice |
| Marker order is a subsequence of the script | ASR can drop, not reorder |
| Markers out of position = 0 | Right owner, wrong time is the #320 shape; an owner check is blind to it |
| Label set = the manifest's `expected_label` map | Pure code path; tolerance here would be a shield |
| Zero segments before the late joiner's entry | Leading-silence handling |
| Zero segments inside a scripted silence | Hallucination alarm |
| The silent track is dropped and reported uncaptured | #425 + #432, and the pairing is where the defect was |

### Bands, and the headroom on each

Every `Measured` figure below is from the **control** — `--vocabulary none`. That
is deliberate and load-bearing: these floors exist to fail when the pipeline
breaks, so they have to describe the pipeline as shipped rather than the pipeline
with a mitigation switched on. Re-recording a `--vocabulary markers` run into
`calibration.json`'s `legs` would move `session_marker_detection`'s measured
figure from 64.8% to 88.9% and quietly re-derive the floor from the best case —
which is why `--record` writes a biased run into `vocabulary_legs`, keyed by
mode, and never over `legs`.

| Band | Limit | Measured | Rationale |
|---|---|---|---|
| `session_wer` | ≤ 0.08 | 0.0373 | ~2× headroom; a model swap on the ASR server legitimately moves it |
| `speaker_wer` | ≤ 0.12 | 0.0616 | Worst track; bitrate and channel dominate the spread |
| `speaker_marker_detection` | ≥ 0.30 | 0.4167 † | Worst speaker, `ic_only`. Must fail rather than skip |
| `session_marker_detection` | ≥ 0.55 | 0.6481 † | |
| `onset_drift_median` | ≤ 0.50 s | 0.070 s | #320 drifts by minutes, not tenths |
| `onset_drift_p95` | ≤ 5.0 s | 2.107 s | The tail is Whisper merging utterances into one segment |
| `onset_unmatched` | ≤ 6 | 1 | Re-segmentation legitimately leaves some utterances without a segment of their own |
| `vad_kept_ratio` | ≤ 0.15 | 0.0 | Kept seconds are deterministic; any movement means ffmpeg or the audio changed |
| `track_fingerprint` per-window RMS | ≤ max(4 LSB, 0.5%) | 1 LSB / 0.0438% | Cross-CPU rounding, measured. See below |
| `track_fingerprint` peak | ≤ max(4 LSB, 0.05%) | **0** | Independent check on gain and clipping that per-window RMS averages away |

† Both marker figures are `ic_only` over the pre-#506 denominator of 54 — see
the note under the measured-run table. Neither floor moves: re-scored against
the assembly's own 50 occurrences the control lands between 0.62 and 0.70, and
Ilsa between 0.364 and 0.455, so both bands still have headroom at the
pessimistic end. They are left at the measured values rather than restated from
arithmetic nobody ran.

---

## What is exact, and what is banded

The assembled audio used to be pinned by an exact PCM hash per track, on the
reasoning that "toolchain drift is an error, not noise". The reasoning was right
and the instrument was wrong: **the hash is a property of the CPU, not of the
audio.**

The evidence, all on this fixture:

- CI failed on all five speech tracks and passed on the all-zero one. An Ubuntu
  24.04 runner (ffmpeg 6.1) and the Debian 13 backend image (ffmpeg 7.1.5,
  libopus 1.5.2) produced hashes identical *to each other* and different from
  the manifest's. Two toolchains agreeing with each other and disagreeing with a
  third machine is not a toolchain difference.
- The variable is the instruction set. The manifest is recorded on a Ryzen
  9800X3D (AVX-512); CI and the dev box are Proxmox guests exposing a QEMU CPU
  with SSE4.2 and no AVX2 or FMA. The dev box, running the same backend image
  with byte-identical codec packages, produces a third set of hashes again —
  three environments, three answers, which is the clearest possible statement
  that the value being asserted was never a property of the audio.
- Both halves of the chain are implicated, not just the resampler. sha256 over
  every clip's *decoded 48 kHz PCM* differs between the two CPUs, and so does the
  16 kHz resample of a synthetic 997 Hz tone that never went near the decoder.
  RFC 6716 only makes the **fixed-point reference** decoder bit-exact; libopus's
  float decoder must stay close to it, not reproduce it, and both it and
  swresample/soxr pick kernels from the CPU's SIMD features at run time.

So the committed reference is a **fingerprint**: sample count, peak, and one
`uint16` RMS per 250 ms window (7 200 windows per track), hex-packed into
`manifest.json`. `0` in that vector means the window is bit-exact digital
silence — a window with any nonzero sample stores at least 1 — which is what
lets silence stay an exact assertion.

Measured between the two CPUs — same image, identical `ffmpeg 7:7.1.5-0+deb13u1`,
`libopus0 1.5.2-2` and `libsoxr0 0.1.3-4+b2`, so the CPU is the only variable —
over both assemblies (12 tracks, 86 400 windows):

| | |
|---|---|
| Windows that are silence in the reference | 77 727 — **none** acquired signal |
| Non-silent windows compared | 8 673 |
| Windows whose RMS moved at all | **2** (0.023%), both by exactly 1 LSB |
| Worst relative deviation | **0.0438%** (2 281 → 2 280, Bryn's `full` track at 664.75 s) |
| Peak deviation | **0** on all ten speech tracks |
| All-zero track `track_sha256` | identical |
| Speech track `track_sha256` | different on all ten |

And at the sample level, on the two tracks compared frame by frame:

| | GM (`…001`) | Rook (`…003`) |
|---|---|---|
| Samples that differ at all | 3 645 of 28 800 000 (0.013%) | 189 (0.0007%) |
| Largest difference | **±1 LSB** | **±1 LSB** |
| Zero samples that became nonzero | **0** | **0** |

That last table is why the band generalises past the two machines that produced
it. The difference is ±1 LSB per sample and never ±2, which is what "a float
value landed either side of an int16 rounding boundary" looks like, and two
signals that differ by at most *k* LSB per sample differ in window RMS by at most
*k* — reverse triangle inequality on the L2 norm. Rounding the RMS itself adds
one more. So the band is `max(4 LSB, 0.5%)` per window: it tolerates any renderer
whose samples land within 3 LSB of the reference, three times what two CPUs at
opposite ends of the SIMD range actually do. The relative term is a safety valve
for loud windows and nothing more; the absolute term is the calibration.

Nothing about this widens what the harness detects. A clip placed at the wrong
offset, a resampler that changed its filter, a missing utterance or a gain change
moves a window's RMS by orders of magnitude more than 4 LSB. What it stops is a
red build that means "your CPU has AVX-512".

Two things keep the exact hash honest rather than discarded:

- It is still asserted for **the all-zero track**, where it is genuinely
  portable: an FIR filter over an all-zero support emits zeros on every code
  path. That track matching while the other five do not is the control that says
  "the CPU rounds differently", not "the audio changed".
- It is still asserted **against a second assembly in the same environment**
  (`test_assembling_the_same_session_twice_is_bit_identical`). If the assembler
  ever picks up a dependence on a temporary path, a dict ordering or a clock,
  every downstream number becomes unreproducible even on the machine that
  produced it, and no tolerance-based check would notice.

The exact hash is also still *recorded* in the manifest and printed by
`assemble`, labelled as informational. On a re-authoring run it is the fastest
way to see that nothing moved at all.

`python -m evals.synthetic_session fingerprint` prints the measured deviation
per track whether it passes or not — the number, not just the verdict, because a
band nobody measures against is a band that has quietly widened to fit whatever
is happening. `test_the_measured_deviation_from_the_manifest_is_a_last_bit_deviation`
fails at 2 LSB, well inside the band, for the same reason.

---

## Running it

```sh
cd webapp/backend

# Structural checks: no network, no GPU, no ffmpeg beyond decoding.
python -m evals.synthetic_session verify

# Assemble a session directory in the bot's own contract.
python -m evals.synthetic_session assemble full --out /tmp/session
python -m evals.synthetic_session assemble ic_only --out /tmp/session-ic

# How far this machine is from the manifest's reference, per track. The
# diagnostic for a red assembly test, and the way to compare two CPUs.
python -m evals.synthetic_session fingerprint --out /tmp/fingerprint.json

# The stub eval leg — deterministic, what CI runs.
python -m evals --fixtures evals/fixtures/synthetic_session/eval --provider stub

# The live ASR leg. Needs the Whisper server; ~80-110 s per assembly.
QB_SYNTH_ASR_ENDPOINT=http://10.3.0.28:8091 \
  python -m evals.synthetic_session asr-leg --assembly full

# The same leg with #355's vocabulary bias on, and the A/B it exists for.
# `--record` writes calibration.json (biased runs into `vocabulary_legs`, keyed
# by mode; the control into `legs`) and appends a line per assembly to
# ../../results/history.jsonl.
python -m evals.synthetic_session asr-leg --vocabulary none    --record
python -m evals.synthetic_session asr-leg --vocabulary markers --record
python -m evals.synthetic_session asr-leg --vocabulary file:/tmp/terms.txt

# Which adapter and model to resolve. Blank sniffs from the endpoint URL, which
# is what the pipeline does with nothing configured; QB_SYNTH_ASR_PROVIDER and
# QB_SYNTH_ASR_MODEL set the defaults so a container run is a matter of -e.
python -m evals.synthetic_session asr-leg \
  --asr-provider local_whisper --asr-model large-v3-turbo

# Which request field carries the vocabulary (#506). Unset leaves the product's
# own QB_ASR_VOCABULARY_STYLE alone; `hotwords` and `initial_prompt` set that
# same switch for the run, and `both` (harness-only) sends the two fields.
python -m evals.synthetic_session asr-leg --vocabulary markers \
  --vocabulary-mechanism hotwords

# Leg 3 (#506): audio -> ASR -> merged transcript -> LLM summary -> scores, in
# one command. It runs the ASR leg, then hands the transcript to the same
# `evals.runner.run_fixture` that scores leg 2, on the committed
# `eval/halloway_reach.json` events (`full` assembly only). `--baseline` also
# runs leg 2 and prints leg 3 minus leg 2. Writes <out>/<stem>.summary-leg.json
# (the history-record shape plus the ASR record and its provenance) and prints
# a short table; `--record` appends a line to ../../results/history.jsonl.
python -m evals.synthetic_session summary-leg --provider stub        # offline
QB_EVAL_ENDPOINT=http://10.3.0.28:8090 QB_EVAL_PROVIDER=llamacpp QB_EVAL_MODEL=gemma4 \
  python -m evals.synthetic_session summary-leg --provider live --baseline \
  --vocabulary markers --vocabulary-mechanism hotwords --record
# Re-score a saved transcript without the Whisper server:
python -m evals.synthetic_session summary-leg --provider stub --baseline \
  --transcript evals/results/synthetic_session/full.asr.transcript.txt

# Seed a dev database with the campaign, members, links and characters.
python -m evals.synthetic_session.seed_db --print-sql
DATABASE_URL=... python -m evals.synthetic_session.seed_db \
  --i-know-this-writes --verify
```

The tests:

```sh
pytest tests/test_synthetic_session_manifest.py   # fast, no audio
pytest tests/test_synthetic_session_scorers.py    # fast, no audio
pytest tests/test_synthetic_session_assembly.py   # ~80 s, needs ffmpeg
pytest tests/test_synthetic_session_guards.py     # ~1½ min, needs ffmpeg
```

The assembly file builds three 30-minute six-track sessions, not two: both
assemblies for the fingerprint check, and `full` a second time for the
determinism check. That third build is ~20 s of the ~80 s and it is the only
thing asserting the exact hash at all.

`make synthetic-session` runs all four in the backend image.

### The full live run, end to end

Not automated, and deliberately so: it writes to a database and calls an LLM.

```sh
# 1. Seed, and check the three label paths resolve as the manifest says and
#    that every seeded Discord link is verified.
DATABASE_URL=$DEV_DB python -m evals.synthetic_session.seed_db \
  --i-know-this-writes --verify

# 2. Assemble into the dev host's audio_temp volume, under the seeded session id.
python -m evals.synthetic_session assemble full \
  --out /var/lib/questboard/audio_temp/<session_id>

# 3. Push it through the real intake endpoint. force=true because the endpoint
#    409s on a session that already has a transcript, and admin retry does too
#    unless the session is already `failed`.
curl -sS -X POST "$BACKEND/api/bot/sessions/<session_id>/audio" \
  -H "X-Bot-Key: $BOT_API_KEY" -H 'Content-Type: application/json' \
  -d '{"session_dir": "/var/lib/questboard/audio_temp/<session_id>",
       "guild_id": "900000000000000900", "channel_id": "900000000000000901",
       "duration_seconds": 1800,
       "uncaptured_member_ids": ["900000000000000007"],
       "force": true}'
```

Then read the transcript, the summary, the beats and the attendance proposals
back, and score the summary with `scorers.score_table_talk`.

**What the attendance proposals must say.** This is the #114 half of the
fixture, and until v4.2.1 it could not be reached at all: `seed_db` wrote the
Discord links with a null `verified_at`, `attendance_service` resolves through
verified links only, and the whole roster came back as
`{'spoke': 0, 'in_channel_silent': 0, 'unmatched': 5}` — five players the
database plainly knows, reported as strangers, with nothing raised (#506). The
run is only meaningful if it now produces:

| Count | Expected | Who, and why |
|---|---|---|
| `spoke` | **4** | GM, Ilsa, Rook, Petra — every speaker with a verified link and a member row |
| `in_channel_silent` | **2** | **Dunmar**, whose all-zero track the backend drops (`drop_silent_tracks` → `merge_uncaptured_members`), and **Marn**, who has no track at all and arrives in `uncaptured_member_ids` |
| `unmatched` | **1** | Corvin, deliberately unlinked — the third label path. His display name is listed; he is not proposed |
| `auto_applied` | **0** | The campaign is seeded on the default `propose` mode |

Dunmar is the one worth checking by hand: he reaches `in_channel_silent` by a
different route from Marn — dropped here rather than declined by the bot — and
the pairing of `merge_uncaptured_members` with `narrow_speakers_to_captured` is
where the #425/#432 defect lived. A run that reports him as `spoke` has that bug
back.

---

## Re-authoring

The order matters, and every step after the first invalidates the ones below it.

1. **Edit `scene.py`.** Content only — text, register, episode, gaps, overlap
   flags, `{m}` slots, probes. Registers are scored, not stylistic.
2. **Re-screen markers** if the lexicons need widening
   (`screen_markers.py --merge --speaker <key>`). Needs piper and the server.
3. **Re-render** the changed clips (`render.py`). Only clips whose text changed
   are re-rendered; `--force` re-renders everything, which changes every hash
   because **piper has no `--seed`**.
4. **Rebuild the manifest** (`build_manifest.py`). Re-lays the timeline from the
   fixed seed and the measured clip durations, re-assembles both variants,
   records `track_sha256` and `track_fingerprint`, and re-derives both golden
   transcripts.
5. **Rebuild the eval fixture** (`build_fixture.py`).
6. **Re-run the ASR leg** with `--record` and update the bands and the tables
   above from the new `calibration.json`.

Re-recording only the track measurements — after a deliberate ffmpeg or libopus
move, say — does not need any of that:

```sh
python -m evals.synthetic_session.build_manifest --measurements-only
```

It rewrites `track_sha256`, `track_fingerprint` and the `tracks` block in the
existing manifest and nothing else. It cannot re-lay the timeline or change what
anybody says. Run it on the machine you want to be the reference, then check the
result on a second CPU with `fingerprint` before committing — the numbers in
"What is exact, and what is banded" came from exactly that.

The authoring container (steps 2–3 need it):

```sh
docker build -t qb-piper - <<'EOF'
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates
RUN pip install --no-cache-dir piper-tts
EOF

# Voices, ~63 MB each, from rhasspy/piper-voices. Authoring-time only —
# never committed, never a test dependency.
B=https://huggingface.co/rhasspy/piper-voices/resolve/main
curl -sfLO $B/en/en_GB/alan/medium/en_GB-alan-medium.onnx      # + .onnx.json
```

---

## Files

| | |
|---|---|
| `scene.py` | The authored script. The only file that needs judgement. |
| `roster.py` | Who is at the table, their voice profiles, marker candidates. |
| `script.py` | Fills marker slots from the screened lexicons; structural checks. |
| `audio_chain.py` | piper → Opus → decode → the bot's resample, plus the track fingerprint and its tolerances. Stdlib + ffmpeg. |
| `screen_markers.py` | Authoring: the marker screening rig. Needs piper. |
| `render.py` | Authoring: renders clips **and verifies what they say**. Needs piper. |
| `build_manifest.py` | Authoring: timings, hashes, golden transcripts. Needs ffmpeg. |
| `build_fixture.py` | Authoring: the eval-harness fixture, derived from the probes. |
| `assemble.py` | Manifest + clips → the bot's directory contract. Runs on every test. |
| `golden.py` | The true transcript, through the production renderer. |
| `scorers.py` | Markers, WER, drift, structure, and the table-talk precision metric. |
| `asr_leg.py` | The live transcription leg, through production functions. |
| `shim.py` | An in-process fake of the Whisper wire format, with fault injection. |
| `seed_db.py` | The campaign, members, links and characters, via the app's models. |
| `text_norm.py` | Word-boundary matching, the numeral table, WER. |

Data lives in `../fixtures/synthetic_session/`: `manifest.json` (the ground
truth), `clips/` (218 `.opus`), `golden/` (two transcripts), `screening.json`,
`clip_verification.json`, `calibration.json`, and `eval/halloway_reach.json`.

## Known gaps

- **Leg 3 is one command now (#506), but only for `full`, and nothing runs it
  in CI.** `summary-leg` chains the ASR leg into the leg-2 summariser and
  scorers. `--provider stub` is offline and is what the tests cover; the stub
  returns the fixture's canned beats whatever the transcript says, so it proves
  the plumbing and the beat-validation effect of a damaged transcript, not what
  a model makes of it. A live run needs both GPU-box services, so it stays a
  manual command. `ic_only` has no events fixture, so it is refused.
- **The `full` vs `ic_only` summary comparison is not scored end to end.**
  `score_table_talk` computes leakage and IC coverage from a summary string, but
  nothing yet runs both assemblies through an LLM and differences them. The
  leg-3 command is the rig it needs, but it would want an `ic_only` events
  fixture first.
- **`#432` is not pinned as a failing test.** `narrow_speakers_to_captured` is
  exercised directly in `test_synthetic_session_guards.py`, but the end-to-end
  attendance path it feeds is not, so the fixture does not yet fail on the
  defect the way the plan intended. It is at least *reachable* now: until
  v4.2.1 the seeded links were unverified, so a live run resolved nobody and
  the whole path returned zeros whatever the code did (#506). The expected
  counts are tabulated under "The full live run"; automating them needs a leg
  that processes a session and reads the proposals back.
- **Marker screening is per-carrier, not per-session.** See "What screening does
  not tell you". An in-session screening pass would raise the detection floor
  materially. It is no longer the highest-value follow-on: vocabulary bias
  recovers most of the same loss without re-authoring anything, and is measured.
- **The diluted vocabulary list is not committed as a fixture.** The 100-term
  list used for the honest half of the #355 comparison was generated once into
  the gitignored results directory; the terms themselves survive in
  `calibration.json` under `vocabulary_legs["file:..."].run.vocabulary`, so the
  run is reproducible, but re-running it means rebuilding the file by hand. If a
  second dilution ratio is ever wanted, that list should become a fixture.
- **Nothing yet measures, with confidence, what vocabulary bias buys the
  *summary*.** Leg 3 is a command now (#506) and has been run once on the best
  and worst vocabulary cells (see the mechanism matrix), but with one sample each
  on a six-event fixture the LLM's own variance swamps the difference.
  `summary-leg` has no `--repeat`; add it before drawing a conclusion.
