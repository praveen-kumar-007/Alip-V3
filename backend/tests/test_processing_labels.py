"""Every stage the pipeline can run has words and a weight on the Processing screen (5 December 2026: a stage added to
the pipeline but not to the screen's lists made the whole Processing screen fail with an internal error)."""

from __future__ import annotations

from app.pipeline.runner import PHASES, STAGES
from app.services import processing


def test_every_stage_has_a_label_and_a_weight() -> None:
    every = set(STAGES) | {s for stages in PHASES.values() for s in stages}
    assert every - set(processing.LABELS) == set()
    assert every - set(processing.WEIGHTS) == set()


def test_a_stage_without_words_is_shown_by_its_name_and_does_not_fail() -> None:
    assert processing._label("some_new_stage") == "Some new stage"
