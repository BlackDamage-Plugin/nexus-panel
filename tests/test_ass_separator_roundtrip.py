r"""Focused behavioral contract for ASS \N, \n and \h source escapes."""

import pytest

from subtitle_safety import protect_inline, same_control_spans, translate_cues


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, chunks):
        self.calls.append(list(chunks))
        return [f"TR[{index}]" for index, _ in enumerate(chunks)]


@pytest.mark.parametrize(
    ("source", "expected_controls", "expected_chunks"),
    [
        (r"before\Nafter", (r"\N",), ("before", "after")),
        (r"before\n,after", (r"\n",), ("before", ",after")),
        (r"before\hafter", (r"\h",), ("before", "after")),
        (r"\Nbefore", (r"\N",), ("before",)),
        (r"before\N", (r"\N",), ("before",)),
        (r"before\N\Nafter", (r"\N\N",), ("before", "after")),
        (r"before\h\hafter", (r"\h\h",), ("before", "after")),
        (r"one\N, two\n! three\h? four", (r"\N", r"\n", r"\h"),
         ("one", ", two", "! three", "? four")),
        (r"\N\n\h", (r"\N\n\h",), ()),
    ],
)
def test_ass_separator_forms_are_exact_opaque_spans(source, expected_controls, expected_chunks):
    protected = protect_inline(source, dialect="ass")

    assert protected.reason is None
    assert protected.chunks == expected_chunks
    assert tuple(value for kind, value in protected.parts if kind == "opaque") == expected_controls
    assert same_control_spans(source, protected.rebuild(
        [f"translated-{index}" for index, _ in enumerate(expected_chunks)]))


def test_ass_separator_controls_stay_in_place_and_only_dialogue_fragments_reach_provider():
    source = r"start\N, middle\n! end\hlast"
    spy = Spy()

    translated = translate_cues(spy, [source], dialect="ass")

    assert spy.calls == [["start", ", middle", "! end", "last"]]
    assert translated == [r"TR[0]\NTR[1]\nTR[2]\hTR[3]"]
    assert same_control_spans(source, translated[0])


def test_ass_separator_only_cue_is_unchanged_and_never_sent_to_provider():
    source = r"\N\n\h"
    spy = Spy()

    assert translate_cues(spy, [source], dialect="ass") == [source]
    assert spy.calls == []
