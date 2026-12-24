"""New speaker names in a transcript a GM has edited by hand (#1610)."""

from app.services.transcript_relabel import (
    as_text,
    only_speakers_differ,
    relabel,
    rendered,
)


def rows(*items):
    return rendered(
        [
            {"key": key, "start": at, "end": at + 1, "speaker": who, "text": said}
            for key, at, who, said in items
        ]
    )


BEFORE = rows(
    (0, 0, "Voice 1", "You enter the cave"),
    (1, 10, "Voice 2", "I light a torch"),
    (2, 20, "Voice 1", "A bat flies out"),
)
AFTER = rows(
    (0, 0, "Dana", "You enter the cave"),
    (1, 10, "Kira", "I light a torch"),
    (2, 20, "Dana", "A bat flies out"),
)


def test_an_unedited_transcript_becomes_the_new_one():
    assert relabel(as_text(BEFORE), BEFORE, AFTER) == as_text(AFTER)


def test_the_gms_words_stay_and_the_speaker_changes():
    edited = as_text(BEFORE).replace("A bat", "A wyvern")
    assert relabel(edited, BEFORE, AFTER) == as_text(AFTER).replace("A bat", "A wyvern")


def test_a_line_whose_row_has_gone_goes_with_all_its_paragraphs():
    edited = as_text(BEFORE).replace("a torch", "a torch\nand hold it up")
    without = [line for line in AFTER if line.key != 1]
    assert relabel(edited, BEFORE, without) == as_text(without)


def test_a_line_the_gm_took_out_does_not_come_back():
    edited = as_text([BEFORE[0], BEFORE[2]])
    assert relabel(edited, BEFORE, AFTER) == as_text([AFTER[0], AFTER[2]])


def test_a_row_that_came_back_goes_in_at_its_time():
    was = [BEFORE[0], BEFORE[2]]
    assert relabel(as_text(was), was, AFTER) == as_text(AFTER)
    first_two = BEFORE[:2]
    assert relabel(as_text(first_two), first_two, AFTER) == as_text(AFTER)


def test_a_speaker_typed_by_hand_is_left_alone():
    edited = as_text(BEFORE).replace("Voice 2: I", "Old Marek: I")
    assert "Old Marek: I light a torch" in relabel(edited, BEFORE, AFTER)


def test_two_lines_of_one_voice_in_one_second_keep_their_own_speakers():
    before = rows((0, 5, "Voice 4", "yes"), (1, 5.4, "Voice 4", "no"))
    after = rows((0, 5, "Dana", "yes"), (1, 5.4, "Kira", "no"))
    said = relabel("\n".join(reversed(as_text(before).split("\n"))), before, after)
    assert sorted(line.split("] ")[1] for line in said.split("\n")) == [
        "Dana: yes",
        "Kira: no",
    ]


def test_only_speakers_differ():
    assert only_speakers_differ(as_text(BEFORE), as_text(AFTER))
    assert not only_speakers_differ(
        as_text(BEFORE), as_text(AFTER).replace("bat", "wyvern")
    )
