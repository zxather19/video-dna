import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from video_dna.cli import compare, frame_budget, shot_lengths


def test_shot_lengths():
    assert shot_lengths([2.0, 5.5], 10.0) == [2.0, 3.5, 4.5]
    assert shot_lengths([], 15.0) == [15.0]


def test_frame_budget_scales_and_caps():
    assert frame_budget(15, 60) == 30
    assert frame_budget(45, 60) == 40
    assert frame_budget(600, 60) == 60
    assert frame_budget(600, 200) == 80


def _report(cuts_per_minute, median_shot, wpm, lufs):
    return {"editing_dna": {
        "cuts_per_minute": cuts_per_minute,
        "median_shot_length_s": median_shot,
        "words_per_minute": wpm,
        "loudness": {"integrated_lufs": lufs},
    }}


def test_compare_verdicts():
    result = compare(_report(20, 3.0, 150, -14.0),
                     _report(21, 2.9, 200, -13.0))
    assert result["metrics"]["cuts_per_minute"]["verdict"] == "match"
    assert result["metrics"]["words_per_minute"]["verdict"] == "off"
    assert result["metrics"]["integrated_lufs"]["verdict"] == "match"
    assert result["biggest_gap"] == "words_per_minute"
