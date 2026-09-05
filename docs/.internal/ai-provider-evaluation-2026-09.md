# ASR and LLM Providers — Evaluation Before Commitment

**Date:** 2026-09-05
**Issue:** #360
**Status:** Decision support. **No provider is chosen here, and nothing in this
document changes a default.**
**Question:** The August review recommended AssemblyAI Universal async for ASR and
Claude Sonnet 5 for the LLM at roughly $0.95 a session and $4.11 a
customer-month. Several of its figures were flagged unverified. Does the
recommendation survive being checked against list rates, published retention
terms, and the accuracy the corpus can actually measure?

> This file sits in `docs/.internal/`, which `.gitignore:82` excludes. It was
> committed with `git add -f` so the branch carries the artefact rather than
> leaving it in one worktree. Its three siblings are local-only; if the
> convention should hold, `git rm --cached` it and nothing else changes.

---

## 1. Purpose, and what is *not* being decided

The review that opened this milestone put a managed stack at "roughly $0.95 a
session, dominated by ASR, with a VAD pre-pass worth about 72% of the audio —
every one of those numbers is a guess, because nothing in the product had ever
recorded what a session cost" (`webapp/backend/app/models/session_usage.py:5`).
This document is the next step after that admission: the numbers that can be
checked, checked; the numbers that cannot, named as such.

**Not decided here:**

- which ASR provider Quest Board ships pointed at (it stays the bundled
  WhisperX server; `app/providers/registry.py:83`),
- which LLM a hosted tier would use,
- whether a hosted tier exists at all.

**Decided here:** what each candidate costs at **list**, what each one does with
your audio, what the corpus has actually measured, and which single measurement
would most change the answer.

Two constraints shape everything below.

**Only list rates are modelled.** Three of the seven ASR candidates price
promotionally right now: Deepgram's headline rate is a 50% discount that
requires enrolling in a programme that keeps your audio for training,
AssemblyAI's keyterm boosting is free only during beta, and Gemini Flash's
current rate is marked as expiring on 2026-12-31. A commitment made against a
promotional price is a commitment to renegotiate later from a weaker position.

**Retention terms are a first-class column, not a footnote.** A privacy-sensitive
self-hosting audience is part of this product's identity, and `docs/OPERATIONS.md`
already tells that audience, in its own voice, that "with a managed provider,
your session audio leaves your machine … if you self-host Quest Board *because*
your table's recordings should not go to a cloud service, this is the setting
that undoes that". A provider evaluation that priced accuracy and ignored
retention would be evaluating a different product.

---

## 2. Method

### 2.1 The corpus

Three fixtures, all of which already exist:

| Fixture | What it is | What it scores |
|---|---|---|
| `evals/fixtures/synthetic/` | Four adversarial, hand-written fixtures | The four summary metrics, deterministically, no network. What CI runs. |
| `evals/fixtures/synthetic_session/` (#433) | A 30-minute, 6-track invented session, audio committed | The ASR leg: WER, marker detection, onset drift, structural guards |
| `evals/fixtures/private/` | One real, hand-verified session | The four summary metrics against a real transcript. Git-ignored; never quoted. |

### 2.2 The metrics

Summary side, from `evals/README.md`: **coverage** (fraction of ground-truth
events whose mention groups all appear), **attribution** (of covered events, the
fraction where an actor appears in the same sentence), **chronology** (Kendall's
tau-b between fixture order and summary order), **beat validation rate** (valid
beats over emitted beats, through the real `beat_service.validate_beats`). Each
returns `None` rather than a flattering default when it is undefined.

ASR side, from `evals/synthetic_session/scorers.py`: session and per-speaker
**WER**, **marker detection** (invented proper nouns recovered), **foreign
markers** (invented nouns the model produced that were never said), **onset
drift**, and a set of exact structural assertions.

### 2.3 What could not be run here

**There are no API keys in this environment.** Every managed candidate's
accuracy column below reads *not run*, and each carries the exact command that
produces it once a key exists (§9.2). This is the same constraint the OpenAI-
compatible adapter was written under and said so about
(`app/providers/asr_openai.py:34`): "No live call was made against OpenAI or
Groq while writing this — there are no keys in this environment."

Two consequences worth stating before the tables rather than after:

1. **No managed provider's accuracy on this corpus is known.** Not worse, not
   better — unknown. Any sentence of the form "AssemblyAI is more accurate"
   in this document would be repeating marketing.
2. **The self-hosted numbers are not an absolute bar either.** The synthetic
   session is TTS; §3.3 quotes its README's own warning in full.

### 2.4 Where the rates come from

Gathered by web search on 2026-09-05. The source tier matters and is marked in
§10: **[V]** is the vendor's own page, **[3P]** is a third-party aggregator.

**Every LLM token rate in this document is [3P].** Not one came from a vendor
pricing page. That is enough on its own to bar a commitment: the arithmetic
below is exactly as good as cloudzero, benchlm, morphllm and pricepertoken were
on the day they were read, and one of them (Claude Sonnet 5) is annotated
"intro rate ended 2026-08-31 — verify current" in the research notes themselves.

---

## 3. ASR candidates

### 3.1 The table

Rates are per hour of audio **submitted**, which is not the same as per hour of
session — see §5.

| Provider / model | List rate | Word timestamps | Vocabulary bias | Per-request limits | Retention default | Measured on this corpus | Adapter today |
|---|---|---|---|---|---|---|---|
| AssemblyAI Universal-3.5 Pro (async) | $0.21/hr [V] | yes | keyterms prompting (free **in beta**) | per-second billing, no minimum | transcripts stored; sources disagree (§6.1) | not run — no key | **none**; submit/poll fits `AsrProvider` but is unwritten |
| AssemblyAI Universal-2 (async) | $0.15/hr [V] | yes | keyterms prompting | as above | as above | not run — no key | **none** |
| Deepgram Nova-3 monolingual (batch) | $0.258/hr [3P] ($0.0043/min) | yes | keyterm prompting | — | processing only *if* opted out of the MIP (§6.2) | not run — no key | **none** |
| OpenAI `whisper-1` | $0.36/hr [3P] ($0.006/min) | yes (`verbose_json` words) | `prompt`, 224 tokens | 25 MB/request | ≤30 days, abuse monitoring; no training | not run — no key | **yes** — `OpenAiCompatibleAsrProvider` |
| OpenAI `gpt-4o-transcribe` | $0.36/hr [3P] | **no** — `json` only, so words are interpolated | `prompt` | 25 MB/request | as above | not run — no key | yes, degraded (`asr_openai.py:52`) |
| OpenAI `gpt-4o-mini-transcribe` | $0.18/hr [3P] | no | `prompt` | 25 MB/request | as above | not run — no key | yes, degraded |
| Groq `whisper-large-v3-turbo` | $0.04/hr [3P] | yes | `prompt` | 25 MB **and a 10-second billing minimum per request** | **not researched** (§6.4) | not run — no key | **yes** — same adapter |
| Self-hosted WhisperX large-v3-turbo (RTX 3090) | $0 marginal; GPU time | **no** — segments only, words interpolated (`asr.py:488`) | `initial_prompt`, capped at 100 terms | none declared | never leaves the host | **measured** (§3.3) | yes — the default |

Two column notes that matter more than they look:

- **Word timestamps.** The bundled server declares `word_timestamps=False`
  (`app/providers/asr.py:488`), so every quote timing in Quest Board today is
  interpolated across a sentence. Any OpenAI-compatible endpoint returning
  `verbose_json` words is a genuine improvement on that, and it is the one
  capability where a managed provider beats the current default *by
  declaration* rather than by an unmeasured claim.
- **Vocabulary bias.** `VocabularyStyle` (`app/providers/asr.py:95`) already
  maps one campaign vocabulary list onto whichever field a provider spells it
  in, and #355 assembles that list from the campaign's characters, wiki and NPC
  cards. Keyterm-style biasing is the mechanism most likely to move the number
  that matters most for a TTRPG transcript (§3.3), and it is unmeasured on
  every provider including the bundled one — see §3.4.

### 3.2 What "adapter today" costs

Only two rows work without new code. AssemblyAI and Deepgram both need an
adapter written against `AsrProvider`; the contract anticipates them —
`AsrJob`/`poll`/`async_completion` exist precisely for a submit-then-poll API
(`app/providers/asr.py:177-180`) — but "the contract supports it" is not the
same as "it is written and conformance-tested". Any commitment to either is a
commitment to build and maintain that adapter, plus its conformance case.

### 3.3 Self-hosted ASR, measured

From PR #497 / issue #433: WhisperX `large-v3-turbo` on an RTX 3090, against the
committed synthetic session, 2026-09-04, three identical runs.

| | `full` | `ic_only` |
|---|---|---|
| Session WER | **3.73%** | **3.32%** |
| Per-speaker WER, best → worst | 2.13% (GM, 64k, 0 dB) → 6.16% (Petra, 32k) | 1.55% → 5.56% |
| **Marker detection** (invented proper nouns recovered) | **72.2%** (39/54) | **64.8%** (35/54) |
| Marker detection, worst speaker | 50.0% | 41.7% |
| **Foreign markers** (invented nouns never said) | **0** | **0** |
| Onset drift, median | 0.068 s | 0.070 s |
| Onset drift, p95 | 2.107 s | 0.574 s |
| Wall time | 95 s | 65 s |

**The README's own caveats, quoted rather than paraphrased**
(`evals/synthetic_session/README.md`, "What it does not prove"):

> **Accuracy numbers are not accuracy numbers.** TTS pronunciation is
> dictionary-correct. Treat every word error rate here as a tripwire against
> previous runs of *this fixture*, never as an absolute quality bar.

> **Nothing about bleed.** Synthetic tracks are perfectly isolated. In
> production at least one player is usually on open speakers, carrying
> everyone.

> **Nothing about capture** … **Nothing about whether the bot puts the right
> user's audio in `{user_id}.wav`.**

So: 3.73% WER is a regression tripwire, not evidence that the bundled server is
accurate enough. The numbers in this table that *are* transferable are the ones
about behaviour rather than degree — **0 foreign markers across both assemblies**
(a model that never invents a proper noun is a different class of tool from one
that does), zero segments inside scripted silence, zero segments before the late
joiner. Those are the properties a managed replacement would have to match.

### 3.4 The measured marker figure was taken **without** vocabulary bias

As of `origin/feat/433-synthetic-session`, `evals/synthetic_session/asr_leg.py`
calls `audio_service.transcribe_with_optional_vad(speaking, endpoint, api_key, cfg)`
(`asr_leg.py:135-139`) — four positional arguments, no `vocabulary=`. The
parameter exists and defaults to empty (`audio_service.py:1520`).

**72.2% marker detection is therefore the un-hinted floor**, on a provider that
declares `INITIAL_PROMPT` support and a 100-term cap. The single cheapest
experiment available anywhere in this document — no key, no new adapter, one
argument, the GPU that already exists — is to re-run that leg with the fixture's
24 screened markers passed as vocabulary and read the lift. Until that is done,
"managed providers have better keyterm boosting" is a comparison against a
number that was measured with the feature switched off.

### 3.5 The request shape the pipeline actually produces

This is the finding that changes the ASR arithmetic, and it is invisible from a
rate card.

With VAD enabled — the default since `settings_service.VAD_DEFAULT_ENABLED = True`
— `transcribe_session_vad` "trims each per-speaker track to its speech spans,
transcribes the spans **individually**" (`audio_service.py:1455`). One HTTP
request per span, on every provider.

Derived from the synthetic session's manifest (`manifest.json`, 218 utterances,
grouped where the gap is under `VAD_DEFAULT_MIN_SILENCE_MS = 2000` and padded by
`_VAD_PADDING_MS = 300`, which is the same construction `compute_speech_spans`
performs):

| | Derived | Cross-check |
|---|---|---|
| Spans, 5 speaking tracks, 30-minute session | **207** | — |
| Kept seconds | 1 208.9 s | 1 162.4 s measured (README) — within 4% |
| Median span length | **5.4 s** | mean 5.8 s, max 22.4 s |
| Spans under 10 s | **190 of 207 (92%)** | — |

Three consequences:

1. **Groq's 10-second minimum bills 1.77× the audio.** Billing
   `sum(max(span, 10 s))` instead of `sum(span)` over that distribution gives
   2 137 s against 1 209 s. Groq's effective rate on this shape is not $0.04/hr
   but **$0.071/hr**. It is still the cheapest candidate by a wide margin; the
   point is that a rate card cannot tell you this and a commitment made from
   one would be 77% wrong.
2. **A 3.5-hour session is roughly 1 450 requests**, scaling the span count by
   7. That is a rate-limit question, not a cost question, and it is why
   `OpenAiCompatibleAsrProvider` declares `concurrency_limit=None` with
   `enforces_own_rate_limit=True` (`asr_openai.py:331-336`) — the 429 is the
   real signal. For an async provider it is also ~1 450 submit-and-poll
   round trips per session unless an adapter batches spans back into tracks.
3. **VAD is worth more to a per-second provider than to a per-request one.**
   AssemblyAI bills per second with no minimum, so the whole reduction lands;
   Groq's minimum eats 44% of it.

---

## 4. LLM candidates

### 4.1 The table

Rates per 1M tokens. Window and schema enforcement are **as the adapter
declares them** (`app/providers/llm.py`), which is what the pipeline actually
uses when an operator declares nothing — not the vendor's documented maximum.

| Model | In | Out | Cached in | Batch | Window (adapter default) | Schema enforcement (declared) | Retention default | Measured on this corpus |
|---|---|---|---|---|---|---|---|---|
| Claude Sonnet 5 | $2.00 [3P] ⚠ | $10.00 [3P] ⚠ | ~$0.20 (0.1×) | −50% | 200 000 (`llm.py:261`) | ENFORCED — structured output | ≤30 days; no training under commercial terms | not run — no key |
| Claude Haiku 4.5 | $1.00 [3P] | $5.00 [3P] | $0.10 (in `ai_pricing.py`) | −50% | 200 000 | ENFORCED | as above | not run — no key |
| GPT-5 | $1.25 [3P] | $10.00 [3P] | $0.125 (in `ai_pricing.py`) | −50% | 128 000 (`llm.py:318`) | ENFORCED — strict JSON schema | ≤30 days abuse monitoring; no training | not run — no key |
| GPT-5-mini | $0.25 [3P] | $2.00 [3P] | $0.025 | −50% | 128 000 | ENFORCED | as above | not run — no key |
| Gemini 3.7 Flash **at the 2027 rate** | $1.50 [3P] ⚠ | $7.50 [3P] ⚠ | not researched | not researched | **no adapter** | **no adapter** | **not researched** | not run — no key, no adapter |
| Self-hosted GPU — llama.cpp qwen3.5, RTX 3090 | — | — | none (`llm.py:421`) | none | 32 768 default (`llm.py:78`) | ENFORCED — **GBNF grammar; the model cannot emit malformed JSON** | never leaves the host | **PENDING (#353/#354)** |
| Self-hosted CPU — llama.cpp small model, 8 vCPU | — | — | none | none | 32 768 default | ENFORCED — GBNF grammar | never leaves the host | **PENDING (#353/#354)** |

⚠ **Sonnet 5's $2/$10 is the intro rate, and the research notes record that it
ended 2026-08-31.** Modelled anyway because it is the figure the August review
used; §5.4 shows what happens if it has reverted to Sonnet 4.6's $3/$15.

⚠ **Gemini's rate is modelled at the 2027 figure**, as the issue requires,
because the current one is marked effective only through 2026-12-31. The
research notes are internally inconsistent about the step: $0.38 doubling is
$0.76, not $1.50 (which is 3.6 Flash's $0.75 doubled). The higher figure is used
here; either reading makes a promotional price the wrong basis for a
commitment, which is the point rather than a detail to resolve.

### 4.2 Two structural facts about the LLM column

**Gemini cannot be selected at all today.** `LLM_PROVIDERS` has four entries —
`anthropic`, `openai`, `ollama`, `llamacpp` (`app/providers/registry.py:60-65`)
— and an unknown name raises `UnknownProvider` rather than falling back. Using
Gemini means either a new adapter with its own schema spelling
(`responseSchema`, a third spelling alongside the two `llm.py` already juggles)
or an OpenAI-compatible gateway in front of it, which moves the retention
question to the gateway operator.

**Self-hosted's schema guarantee is stronger, not weaker.** On llama.cpp and
Ollama "the schema becomes a GBNF grammar, so the model *cannot* emit malformed
JSON; on Anthropic and OpenAI it is structured output" (`llm.py:128-131`). On
the accuracy-critical paths — beat extraction, quote highlights, lore candidates
— the local path has a hard guarantee where the managed path has a well-behaved
API. This is the opposite of the usual "local models are the compromise" story
and it should be weighed as such.

### 4.3 The PENDING cells

Every cell below is to be filled from a `python -m evals --provider live --record`
run over `evals/fixtures/private` (see §9.2). They are marked with the identical
string `PENDING (#353/#354)` so they can be found and replaced mechanically.

| Metric | Self-hosted GPU (qwen3.5, RTX 3090) | Self-hosted CPU (small model, 8 vCPU) | Claude Sonnet 5 | GPT-5 |
|---|---|---|---|---|
| coverage | PENDING (#353/#354) | PENDING (#353/#354) | not run — no key | not run — no key |
| attribution | PENDING (#353/#354) | PENDING (#353/#354) | not run — no key | not run — no key |
| chronology (normalised) | PENDING (#353/#354) | PENDING (#353/#354) | not run — no key | not run — no key |
| beat validation rate | PENDING (#353/#354) | PENDING (#353/#354) | not run — no key | not run — no key |
| tokens/s | PENDING (#353/#354) | PENDING (#353/#354) | not run — no key | not run — no key |
| wall time, one session | PENDING (#353/#354) | PENDING (#353/#354) | not run — no key | not run — no key |

---

## 5. The cost model

### 5.1 The session, and the three audio scenarios

The shape `docs/OPERATIONS.md` already uses: **3.5 hours, five speakers**. ASR
is billed on per-speaker track time, "not the length of the session: five
players for three hours is fifteen track-hours, and that is what a managed ASR
provider bills" (`docs/OPERATIONS.md`, "AI usage and cost").

Raw: 5 × 3.5 h = **17.5 track-hours**. What is actually submitted depends
entirely on the VAD pre-pass, and that is the single largest lever in the model:

| Scenario | Kept | Submitted | Basis |
|---|---|---|---|
| **A — VAD off** | 100% | 17.5 h | Only reachable on a provider declaring no per-request limit; on OpenAI/Groq the 25 MB cap forces the trimmed path regardless (`audio_service.py:1540-1552`) |
| **B — the review's assumption** | 28% | 4.9 h | The review's "VAD pre-pass worth about 72%" (`session_usage.py:5`) |
| **C — measured** | **12.9%** | **2.26 h** | 1 162.4 kept seconds of 9 000 raw on the synthetic session (§3.3); derived cross-check 13.4% (§3.5) |

Scenario C is one 30-minute synthetic session with a 64% table duty cycle and
one dropped silent track. A real 3.5-hour session may sit anywhere between B and
C, and nothing in production has measured it yet — which is exactly what the
`session_usage` VAD-reduction column exists to answer (§8.2).

### 5.2 ASR per session, at list

| Provider | A: 17.5 h | B: 4.9 h | C: 2.26 h |
|---|---|---|---|
| AssemblyAI Universal-3.5 Pro, $0.21/hr | $3.68 | **$1.03** | **$0.47** |
| AssemblyAI Universal-2, $0.15/hr | $2.63 | $0.74 | $0.34 |
| Deepgram Nova-3, $0.258/hr | $4.52 | $1.26 | $0.58 |
| OpenAI `whisper-1` / `gpt-4o-transcribe`, $0.36/hr | $6.30 | $1.76 | $0.81 |
| OpenAI `gpt-4o-mini-transcribe`, $0.18/hr | $3.15 | $0.88 | $0.41 |
| Groq turbo, $0.04/hr — rate card | $0.70 | $0.20 | $0.09 |
| Groq turbo, **with the 10 s minimum** (§3.5) | $0.70 | $0.35 | $0.16 |
| Self-hosted WhisperX | — | — | — (§5.6) |

The Groq minimum does not apply in scenario A because VAD-off submits whole
25 MB chunks, all far longer than 10 s.

### 5.3 LLM per session, at list

Assumption: **~60 000 prompt + ~8 000 completion tokens per run**, covering
beats, highlights, lore candidates and the composed prose. It is the research
notes' figure and it is **an assumption, not a measurement**: `session_usage`
ships in the unreleased v4.2.0 line (`CHANGELOG.md` → `[Unreleased]`;
`APP_VERSION = 4.1.2`), so no deployment has written a row and no real
prompt/completion/cached counts exist anywhere. This is the largest single
uncertainty in the LLM column, and it is resolved by one production session
rather than by more research.

| Model | Uncached | Half the input cached | Batch (−50%) |
|---|---|---|---|
| Claude Sonnet 5 | **$0.20** | $0.15 | $0.10 |
| Claude Haiku 4.5 | $0.10 | $0.07 | $0.05 |
| GPT-5 | $0.16 | $0.12 | $0.08 |
| GPT-5-mini | $0.03 | $0.02 | $0.02 |
| Gemini 3.7 Flash @ 2027 | $0.15 | not researched | not researched |
| Self-hosted | — | — | — |

Caching is real on this workload — "this pipeline sends the same campaign
context on every call of a run, so on a long session the cached share is most of
the input" (`ai_pricing.py` module docstring) — but the cached *share* has never
been measured, so the middle column is a sensitivity, not a forecast. Batch mode
is declared available on both hosted adapters (`batch_mode=True`, `llm.py`) and
trades up to 24 hours of latency for half the price; a session summary that
arrives with breakfast is arguably fine, and nothing in the pipeline uses it.

### 5.4 Reproducing $0.95, and where it moves

The review's figure decomposes as **$0.95 = ~$0.75 ASR + ~$0.20 LLM**, and
$0.95 × 4.33 sessions/month = **$4.11**, which pins the review's cadence at
weekly play (52/12 = 4.33).

The ASR term reproduces two ways: 4.9 h at **$0.15/hr** (Universal-2), or 3.6 h
at $0.21/hr. The review's own "72% VAD reduction" note selects the first. So
**the $0.95 was priced on AssemblyAI's older tier.** At Universal-3.5 Pro's
current $0.21/hr with the same assumptions the same session is **$1.23**, and
the customer-month is **$5.33** — 30% above the figure the recommendation was
made on, before anything else moves.

Sensitivities on the same session (scenario B, AssemblyAI Pro + Sonnet 5):

| Change | Per session | Per customer-month |
|---|---|---|
| Baseline as modelled | $1.23 | $5.33 |
| VAD as measured (scenario C) | $0.67 | $2.92 |
| VAD off (scenario A) | $3.88 | $16.79 |
| Sonnet 5 has reverted to $3/$15 | $1.33 | $5.76 |
| Batch mode on the LLM | $1.13 | $4.89 |
| Haiku 4.5 instead of Sonnet 5 | $1.13 | $4.89 |

**The LLM choice is not a cost decision at this token volume.** Sonnet 5 to
Haiku 4.5 is $0.10 a session against an ASR term of $1.03; the entire spread
between the most and least expensive credible LLM is smaller than the spread
between two ASR VAD assumptions. The LLM should therefore be chosen on the four
metrics alone, and the ASR provider is where cost discipline belongs.

### 5.5 Whole stacks, per customer-month at weekly play

| Stack | Scenario B (28% kept) | Scenario C (12.9% kept) |
|---|---|---|
| AssemblyAI Pro + Sonnet 5 | $5.33 | $2.92 |
| AssemblyAI Pro + Haiku 4.5 | $4.89 | $2.49 |
| OpenAI `whisper-1` + GPT-5 | $8.32 | $4.19 |
| Groq (with minimum) + GPT-5-mini | $1.64 | $0.83 |
| Self-hosted GPU | $0 marginal + energy (§5.6) | same |

### 5.6 What self-hosted actually costs

"$0" is the wrong answer, and `ai_pricing.py` already refuses to print it:
Ollama, llama.cpp and the bundled Whisper return `None`, not `0.00`, because
"free and unpriceable are different claims".

**Marginal energy per session, derived.** The synthetic run transcribed 1 162 s
of kept audio in 95 s of wall time — 12.2× real time. Scenario C's 8 127 kept
seconds therefore take ≈ **11 minutes of GPU**. At 350 W that is 0.065 kWh, or
about **$0.02 at $0.30/kWh**. The LLM leg is PENDING (#353/#354) and adds to it.
Assumptions named: 350 W under load, $0.30/kWh, and a linear scale from a
30-minute fixture. None is measured.

**The crossover, which is the number that matters.** Managed at $5.33 a
customer-month buys 17.8 kWh at $0.30/kWh — an average draw of **24.7 W across
the whole month**. A GPU that exists *only* to run Quest Board and idles the
other 719 hours will not beat that: a 3090 idling with a model resident sits
well above 25 W. For the actual audience this is close to irrelevant, because
their GPU exists anyway and the marginal draw is the 11 minutes; for a
would-be hosted tier buying hardware on purpose, it inverts the usual
intuition and deserves to be measured rather than assumed.

---

## 6. Privacy and retention

### 6.1 Retention defaults, per provider

| Provider | Default retention | Training on your data | Zero data retention |
|---|---|---|---|
| **AssemblyAI** | **Sources disagree, and both are cited.** The support article gives a **30-day default TTL** on stored transcripts; the docs FAQ describes transcripts as retained **until deleted**. A DELETE endpoint exists and prompt deletion is encouraged. | opt-out available | Streaming **only**, and only with training opt-out — i.e. **not** for the async product being evaluated |
| **Deepgram** | Opted-out requests retained only for processing | **Opt-in — and it is what the 50% discount buys** (§6.2) | Enterprise agreements |
| **OpenAI API** | Inputs and outputs up to **30 days** for abuse monitoring | Not by default on the API | By approval; `/v1/audio/transcriptions` is ZDR-eligible |
| **Anthropic API** | Inputs and outputs deleted within **30 days**; 30-day retention for "covered models" for safety work | Never, under commercial terms | Enterprise arrangements |
| **Groq** | **Not researched** (§6.4) | not researched | not researched |
| **Gemini** | **Not researched** (§6.4) | not researched | not researched |
| **Self-hosted** | Whatever `audio_temp` and the database hold — which the product already governs, keeps until GM approval, and cascades on deletion | none | by construction |

**The AssemblyAI disagreement is not a nitpick.** For a self-hoster who moved to
a managed provider on the strength of "30 days", "until you delete it" is a
different product, and the difference is one API call per session that nothing
in Quest Board makes today. If AssemblyAI is ever adopted, an explicit
post-transcription DELETE is part of the adapter, not a follow-up.

### 6.2 Promotional pricing that costs your audio

Deepgram's widely-quoted rate is 50% off **conditional on enrolment in the Model
Improvement Partnership Program**, under which your audio is retained and used
to improve their models. For this product that is not a discount, it is a sale:
the audience is people who self-host so that their table's recordings do not
become someone's training data. The **$0.258/hr list rate in §3.1 is the
opted-out rate** — the only one that can honestly be modelled here.

AssemblyAI's keyterm boosting is free **during beta**. Since keyterms are the
mechanism that would justify choosing them on accuracy (§3.4), a commitment made
now prices the feature at zero and may be repricing later.

### 6.3 What ZDR actually requires

Not a checkbox, and not the same shape twice:

- **OpenAI** — an approval process, per organisation. The transcription
  endpoint is eligible, which is the one that matters here.
- **Anthropic** — an enterprise arrangement; the 30-day default already
  excludes training under commercial terms.
- **AssemblyAI** — available for **Streaming only**, so it does not apply to
  the async product evaluated here at all.
- **Deepgram** — enterprise.

None of these is available to a self-hoster on a credit card, which is the
deployment shape this product is built for. **The honest summary for the
audience is: with any managed ASR provider, your table's audio is on someone
else's disk for up to 30 days, and on one candidate possibly indefinitely.**

### 6.4 Two gaps, named

**Groq's terms were not researched**, and Groq is the cheapest candidate by an
order of magnitude — so the gap is exactly where it hurts. Nothing about Groq
below the price line should be treated as evaluated.

**Gemini's terms were not researched either.** Note the shape of the risk rather
than guessing the answer: free and paid tiers of a consumer-facing model API
have historically had different training terms, so a trial run on a free key is
not evidence about the paid one.

---

## 7. Recommendation, and the counterargument

### 7.1 Recommendation

**Do not commit to a managed provider in this milestone. Keep the bundled
WhisperX server and a self-hosted LLM as the defaults, and make managed
providers a per-campaign opt-in — which is what #128's BYO-AI already builds
toward.** The evaluation does not support a switch, for three reasons that are
about evidence rather than preference. First, no managed candidate's accuracy on
this corpus is known, while the self-hosted path has measured numbers with zero
invented proper nouns, and swapping a measured unknown-quality path for an
unmeasured one is not an improvement. Second, the recommendation's own economics
have moved: $0.95 was priced on AssemblyAI's older $0.15/hr tier, and the same
session on the current Pro tier is $1.23 — while the VAD assumption underneath
it (28% kept) is over twice the only figure anyone has measured (12.9%), which
means the cost model's error bars are wider than the differences it is being
used to decide between. Third, every managed candidate puts the table's audio on
a third party's disk for up to 30 days — indefinitely, on one reading of
AssemblyAI's own docs — which is the exact thing this product's audience
self-hosts to avoid.

If a managed leg is nonetheless needed for a hosted tier, the defensible
starting pair is **AssemblyAI Universal-3.5 Pro for ASR** (per-second billing
with no minimum, keyterms, a real async contract the adapter interface already
anticipates) **and Claude Haiku 4.5 rather than Sonnet 5 for the LLM** — because
at 60k/8k tokens the LLM is under a tenth of the bill and the choice should
follow the four metrics, not the price list. Groq is the cost floor by a wide
margin and should be reconsidered the moment its retention terms are read.

### 7.2 The counterargument, made properly

**A GPU is the real barrier to adoption, and $5.33 a customer-month is not.**
Every managed stack in §5.5 lands between $0.83 and $8.32 per customer-month at
list, comfortably inside any plausible subscription, and it removes the single
hardest prerequisite this product has: owning, running and keeping alive a GPU
box. The self-hosted default is a default for people who already cleared that
bar, and evaluating providers only against them is evaluating for the audience
the product already has rather than the one it does not.

**The self-hosted accuracy evidence is thinner than it looks.** 3.73% WER is TTS
audio, dictionary-correct pronunciation, perfectly isolated tracks, and its own
README says to treat it as a tripwire rather than a quality bar. Meanwhile 72.2%
marker detection means **more than a quarter of the invented proper nouns in a
session are lost**, which for a fantasy campaign is the single most
product-damaging error mode there is; and no one has yet measured whether a
managed keyterm-boosting provider recovers them. It is entirely possible that
the honest answer after measurement is "the managed provider is materially
better at the thing this product is for".

**"Self-hosted is free" is false in the case that matters.** Managed at $5.33 a
customer-month equals a 25 W average draw; a box bought for this purpose loses
that comparison on electricity alone before any hardware amortisation. For a
hosted tier, self-hosting the models is a capital and operations decision
dressed up as a cost saving.

### 7.3 What measurement would change the answer

In descending order of how much they would move the decision per unit of effort:

1. **Marker detection with vocabulary bias on, self-hosted** (§3.4). No key, no
   adapter, one argument. If 72.2% becomes 90%, the accuracy case for managed
   ASR largely evaporates. If it barely moves, the case gets much stronger.
2. **The same fixture through one managed ASR provider with keyterms.** This is
   the only direct accuracy comparison in the whole evaluation, and for
   OpenAI/Groq it needs a key and nothing else.
3. **The four metrics on the private fixture, self-hosted vs managed** — the
   PENDING cells in §4.3 plus their managed counterparts. If a 3090-hosted
   qwen3.5 matches Sonnet 5 on coverage and attribution, the LLM question is
   closed in favour of self-hosting on privacy grounds alone.
4. **One production session's `session_usage` row.** It replaces both the 60k/8k
   token assumption and the VAD-reduction assumption with measurements, and it
   costs nothing but a deployment.
5. **Span-length distribution on a real session.** §3.5's 1.77× Groq multiplier
   and the ~1 450-requests-per-session figure are derived from a synthetic
   30-minute fixture and drive both the cheapest candidate's real price and
   every rate-limit question.
6. **Bleed.** One real session where a player is on open speakers, which the
   synthetic corpus explicitly cannot produce.

---

## 8. What this evaluation found in the code

By-products of doing the arithmetic against the real modules. None is fixed
here; each is a small, well-defined change and several are prerequisites for
ever measuring the thing this document could not.

### 8.1 Managed ASR cannot be priced at all today

`ASR_HOURLY_USD` in `app/services/ai_pricing.py` is **empty**, so
`estimate_asr_cost` returns `None` for every provider — including the
OpenAI-compatible adapter that #496 just shipped. A deployment transcribing on
Groq today records its audio seconds and no dollar figure.

Worse than the empty table is its **key**: it is keyed on the adapter name, and
the adapter is named for the wire shape, not the vendor — "OpenAI, Groq and any
server speaking `POST /v1/audio/transcriptions` all select this one"
(`registry.py:69-74`). A single `"openai": rate` entry would price OpenAI
($0.36/hr), Groq ($0.04/hr) and a self-hosted faster-whisper-server ($0)
identically. The rate has to key on host **and** model, or it will be
confidently wrong.

### 8.2 A managed run can be recorded as self-hosted

`app/tasks/reminder_tasks.py:2263` records `asr_provider=(whisper_cfg.provider
or None)` — the *configured* string, not the *resolved* adapter. An operator who
pasted a Groq URL and left the provider on "Detect from the URL" (which
`docs/OPERATIONS.md` explicitly tells them to do) stores `None`, and
`_is_self_hosted` treats `""` as self-hosted (`usage_service.py:186-188`,
`SELF_HOSTED_ASR = {"local_whisper", ""}`). Their managed spend is reported as
free compute time. Recording `provider.capabilities.name` instead fixes it.

### 8.3 The rate table does not know the models the docs recommend

`TOKEN_RATES` has no `claude-sonnet-5`, no `claude-opus-5`, no `gemini`, and
`PRICING_AS_OF = date(2026, 5, 1)`. `docs/OPERATIONS.md` offers
`claude-opus-5` as an example model id — which today produces **no cost
estimate at all**, by design ("a guessed price is worse than no price"). Any
adoption of Sonnet 5 is also a row in that table and a `PRICING_AS_OF` bump.

### 8.4 `--live` conformance cannot reach the managed ASR adapter

`LiveWhisperCase.provider()` hardwires `LocalWhisperProvider`
(`tests/conformance/cases.py:241-245`), so `make conformance-live` can only
exercise the bundled server's dialect. Driving an OpenAI or Groq endpoint
through the suite needs a `QB_CONFORMANCE_ASR_PROVIDER` variable routed through
`resolve_asr_provider`, mirroring what the LLM side already does with
`QB_CONFORMANCE_LLM_PROVIDER`. Until then, §9.2's ASR conformance command tests
the local adapter against a remote URL, which is not the same test.

### 8.5 The ASR leg cannot be pointed at a managed provider

`asr_leg.py:135-139` calls `transcribe_with_optional_vad` without
`asr_provider=`, `asr_model=` or `vocabulary=`, all of which the function takes
(`audio_service.py:1511-1521`). Threading them through from environment
variables is the difference between "the synthetic session can evaluate any
provider" and "the synthetic session evaluates the bundled server". It is the
prerequisite for measurement #2 in §7.3.

---

## 9. Open questions and the exact next runs

### 9.1 Open questions

| # | Question | Blocks |
|---|---|---|
| O-1 | AssemblyAI's real retention: 30-day TTL or until deleted? | Any AssemblyAI adoption; §6.1 |
| O-2 | Groq's retention and training terms | The cheapest candidate being evaluable at all |
| O-3 | Gemini's paid-tier retention and training terms | Gemini being a candidate at all |
| O-4 | Is Sonnet 5 still $2/$10 after 2026-08-31? | The review's LLM figure |
| O-5 | Gemini 3.7 Flash's actual 2027 rate ($0.76 or $1.50?) | §4.1's ⚠ row |
| O-6 | Does AssemblyAI's keyterm boosting stay free after beta? | The accuracy case for AssemblyAI |
| O-7 | Real per-session token counts and cached share | Every LLM figure in §5.3 |
| O-8 | Real per-session VAD reduction | The 2× spread between scenarios B and C |

Every one of O-1 to O-6 is answered by reading a vendor page, and none of them
was answerable from the [3P] sources this evaluation had.

### 9.2 The exact commands

All from `webapp/backend`, all inside the backend image.

**The four summary metrics against a managed LLM** (one key; substitute the
other vendor's line):

```sh
QB_EVAL_PROVIDER=anthropic \
QB_EVAL_ENDPOINT=https://api.anthropic.com/v1/messages \
QB_EVAL_MODEL=claude-sonnet-5 \
QB_EVAL_CONTEXT_TOKENS=200000 \
QB_EVAL_API_KEY=... \
  python -m evals --fixtures evals/fixtures/private --provider live --record

QB_EVAL_PROVIDER=openai \
QB_EVAL_ENDPOINT=https://api.openai.com/v1/chat/completions \
QB_EVAL_MODEL=gpt-5 \
QB_EVAL_CONTEXT_TOKENS=128000 \
QB_EVAL_API_KEY=... \
  python -m evals --fixtures evals/fixtures/private --provider live --record
```

**The same, self-hosted** — the PENDING cells in §4.3:

```sh
QB_EVAL_PROVIDER=llamacpp \
QB_EVAL_ENDPOINT=http://<gpu-host>:8080/v1/chat/completions \
QB_EVAL_MODEL=qwen3.5 \
QB_EVAL_CONTEXT_TOKENS=32768 \
  python -m evals --fixtures evals/fixtures/private --provider live --record
```

**Contract conformance for an ASR adapter** (see §8.4 — this drives the
*local* adapter until the provider variable exists):

```sh
QB_CONFORMANCE_ASR_URL=... \
QB_CONFORMANCE_API_KEY=... \
  make conformance-live        # or: pytest tests/conformance --live -q -rs
```

**The synthetic session's ASR leg** — WER, marker detection, drift:

```sh
# Against the bundled server, as measured in §3.3.
QB_SYNTH_ASR_ENDPOINT=http://<whisper-host>:8091 \
  python -m evals.synthetic_session asr-leg --assembly full --record

# Against an OpenAI-compatible endpoint (OpenAI, Groq, or a gateway).
# Needs §8.5 first: asr_leg.py must thread asr_provider/asr_model/vocabulary.
```

**The zero-key experiment that should happen first** (§3.4): the same
`asr-leg` invocation with the fixture's 24 screened markers passed as
`vocabulary=`, and the marker-detection figure compared against 72.2%.

---

## 10. Sources

Gathered 2026-09-05. **[V]** vendor page, **[3P]** third-party aggregator.

**ASR pricing**
- [V] `assemblyai.com/blog/speech-recognition-cost`
- [3P] `costbench.com/software/ai-transcription-apis/assemblyai/`
- [3P] `convertaudiototext.com/blog/deepgram-nova-3-explained`
- [3P] `diyai.io/ai-tools/speech-to-text/openai-whisper-api-pricing-2026/`
- [3P] `cloudzero.com/blog/openai-pricing/`
- [3P] `cloudzero.com/blog/groq-pricing/`
- [3P] `openrouter.ai/openai/whisper-large-v3-turbo`

**LLM pricing** — all third-party
- [3P] `cloudzero.com/blog/claude-pricing/`
- [3P] `benchlm.ai/anthropic/api-pricing`
- [3P] `pricepertoken.com`
- [3P] `morphllm.com/openai-api-pricing`
- [3P] `finout.io/blog/anthropic-api-pricing`
- [3P] `cloudzero.com/blog/gemini-pricing/`
- [3P] `morphllm.com/gemini-api-pricing`
- [3P] `benchlm.ai/google/api-pricing`

**Retention and privacy** — all vendor
- [V] `support.assemblyai.com/articles/2240096256`
- [V] `assemblyai.com/docs/faq/what-is-your-data-retention-policy`
- [V] `developers.deepgram.com/docs/the-deepgram-model-improvement-partnership-program`
- [V] `deepgram.com/privacy`
- [V] `developers.openai.com/api/docs/guides/your-data`
- [V] `platform.claude.com/docs/en/manage-claude/api-and-data-retention`

**Measured in this repository**
- `evals/synthetic_session/README.md` — the ASR leg, 2026-09-04 (#433/#497)
- `evals/fixtures/synthetic_session/manifest.json` — the span derivation in §3.5
- `app/services/ai_pricing.py`, `app/services/usage_service.py`,
  `app/providers/*`, `tests/conformance/cases.py` — every code citation above
