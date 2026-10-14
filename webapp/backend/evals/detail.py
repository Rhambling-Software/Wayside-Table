"""How specific are the verified beats, and is any of that detail invented? (#1189)

The five scorers in ``scoring.py`` say whether the right events reached the
summary, by the right people, in the right order, and nothing false besides. None
of them says how much a beat *tells* a reader: "Kira made a deal." and "Kira paid
Old Brannoc ten silver for the map to the Saltmere ford." score the same. #1189
was exactly that complaint about the event log on a real session, and a prompt
change aimed at it needs a number that can rise, next to one that says whether
the extra detail is real.

Two measures, over every **verified story beat** (failed beats never reach a
reader, and ``table_admin`` beats are folded in the event log and never
narrated, so neither is what the complaint was about):

* **words per beat** — the mean length of ``summary``, in words.
* **names** — capitalised name runs in each summary, found with the same rule the
  compose-step critic uses (``beat_service._capitalised_names``: a sentence's
  first word only counts if something vouches for it). Each is sorted into one
  of three bins by where its words appear:

  - ``cited``: in the beat's own cited lines (text or speaker label);
  - ``elsewhere``: somewhere else in the transcript, or in the speaker legend the
    model was given;
  - ``invented``: nowhere the model could have read it. **This is the number a
    detail-seeking prompt must not raise.**

A report, not a gate: deliberately not wired to any ``--fail-under-*`` flag.
Capitalisation is a crude proxy for "a specific name", and a threshold on it
would be tuning the prompt to the proxy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services import beat_service

_WORD_RE = re.compile(r"[a-z0-9'’]+")


@dataclass(frozen=True)
class DetailResult:
    beats: int
    """Verified story beats measured."""

    words: int
    names_cited: int
    names_elsewhere: int
    names_invented: int
    invented: tuple[str, ...] = ()
    """The invented names themselves, so a rise can be read, not just counted."""

    @property
    def words_per_beat(self) -> float | None:
        return self.words / self.beats if self.beats else None

    @property
    def names_per_beat(self) -> float | None:
        if not self.beats:
            return None
        return (self.names_cited + self.names_elsewhere) / self.beats


def _words(text: str) -> set[str]:
    return {
        beat_service._POSSESSIVE_RE.sub("", word)
        for word in _WORD_RE.findall((text or "").casefold())
    }


def _name_words(name: str) -> list[str]:
    return [
        beat_service._POSSESSIVE_RE.sub("", word)
        for word in _WORD_RE.findall(name.casefold())
    ]


def score_detail(validations: list, transcript: str, legend: str = "") -> DetailResult:
    """Measure the verified story beats in *validations* against *transcript*.

    *legend* is the speaker legend the extractor was shown in its header: a
    character name it names from there was given to it, not invented.
    """
    lines = beat_service.transcript_lines(transcript)
    by_second: dict[int, list] = {}
    for line in lines:
        by_second.setdefault(line.seconds, []).append(line)
    known = _words(transcript) | _words(legend)
    # Words the transcript or legend capitalises mid-sentence vouch for the same
    # word opening a beat's sentence, as the summary itself does for the critic.
    # Speaker labels are names by construction, wherever they sit in a line.
    vouched = beat_service._vouched_for_words(f"{transcript}\n{legend}") | {
        word for line in lines for word in _words(line.speaker)
    }

    beats = words = cited_n = elsewhere_n = invented_n = 0
    invented: list[str] = []
    for result in validations:
        beat = result.beat
        if not result.ok or beat.kind == beat_service.TABLE_ADMIN:
            continue
        beats += 1
        words += len(beat.summary.split())
        cited_text = " ".join(
            f"{line.speaker} {line.text}"
            for second in beat.evidence
            for line in by_second.get(second, [])
        )
        cited = _words(cited_text)
        summary_vouched = vouched | beat_service._vouched_for_words(beat.summary)
        for sentence in beat_service._SENTENCE_SPLIT_RE.split(beat.summary.strip()):
            for name in beat_service._capitalised_names(
                sentence.strip(), vouched=summary_vouched
            ):
                parts = _name_words(name)
                if not parts:
                    continue
                if all(part in cited for part in parts):
                    cited_n += 1
                elif all(part in known for part in parts):
                    elsewhere_n += 1
                else:
                    invented_n += 1
                    invented.append(name)
    return DetailResult(
        beats=beats,
        words=words,
        names_cited=cited_n,
        names_elsewhere=elsewhere_n,
        names_invented=invented_n,
        invented=tuple(invented),
    )


def _fmt(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "n/a"


def render_detail_report(results: list) -> str:
    """One row per scored fixture, plus totals. Pure: the stub renders identically."""
    header = (
        f"{'fixture':<28} {'beats':>6} {'words/beat':>11} {'names cited':>12} "
        f"{'elsewhere':>10} {'invented':>9}"
    )
    lines = ["Beat detail (#1189)", header, "-" * len(header)]
    total = DetailResult(0, 0, 0, 0, 0)
    for result in results:
        detail = getattr(result, "detail", None)
        if result.skipped_reason or detail is None:
            continue
        lines.append(
            f"{result.fixture_id:<28} {detail.beats:>6} "
            f"{_fmt(detail.words_per_beat):>11} {detail.names_cited:>12} "
            f"{detail.names_elsewhere:>10} {detail.names_invented:>9}"
        )
        total = DetailResult(
            total.beats + detail.beats,
            total.words + detail.words,
            total.names_cited + detail.names_cited,
            total.names_elsewhere + detail.names_elsewhere,
            total.names_invented + detail.names_invented,
            total.invented + detail.invented,
        )
    lines.append("-" * len(header))
    lines.append(
        f"{'TOTAL (pooled over beats)':<28} {total.beats:>6} "
        f"{_fmt(total.words_per_beat):>11} {total.names_cited:>12} "
        f"{total.names_elsewhere:>10} {total.names_invented:>9}"
    )
    if total.invented:
        lines.append(f"invented: {', '.join(sorted(set(total.invented)))}")
    return "\n".join(lines)
