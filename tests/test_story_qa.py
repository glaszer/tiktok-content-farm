import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from backend.services.story import Beat, build_timing
from backend.services.story_qa import FREEZE_THRESHOLD, find_freezes, frame_changes, qa_report

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def test_frame_changes_identical_frames_are_zero():
    frames = np.full((5, 4, 4), 120, dtype=np.uint8)
    assert frame_changes(frames).tolist() == [0.0, 0.0, 0.0, 0.0]


def test_frame_changes_measures_mean_difference():
    frames = np.zeros((2, 2, 2), dtype=np.uint8)
    frames[1] = 10
    assert frame_changes(frames).tolist() == [10.0]


def test_find_freezes_needs_min_duration():
    fps = 30
    # 14 still transitions (< 0.5 s at 30 fps) must NOT be reported
    short = np.array([1.0] * 5 + [0.0] * 14 + [1.0] * 5)
    assert find_freezes(short, fps) == []
    # 15 still transitions (exactly 0.5 s) must be reported
    long = np.array([1.0] * 5 + [0.0] * 15 + [1.0] * 5)
    freezes = find_freezes(long, fps)
    assert len(freezes) == 1
    start, end = freezes[0]
    # 15 still transitions = 16 identical frames (5..20), i.e. 16 / fps seconds
    assert start == pytest.approx(5 / fps, abs=1e-3)
    assert end - start == pytest.approx(16 / fps, abs=1e-3)


def test_find_freezes_reports_stretch_at_end_of_clip():
    changes = np.array([1.0] * 3 + [0.0] * 20)
    freezes = find_freezes(changes, 30)
    assert len(freezes) == 1 and freezes[0][1] == pytest.approx(24 / 30)


def test_threshold_is_below_visible_motion():
    assert 0 < FREEZE_THRESHOLD < 0.5


@needs_ffmpeg
def test_qa_flags_static_clip_and_passes_moving_clip(tmp_path: Path):
    moving = tmp_path / "moving.mp4"
    still = tmp_path / "still.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=216x384:d=2", "-r", "30", str(moving)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=#1E293B:s=216x384:d=2", "-r", "30", str(still)],
        check=True,
    )
    assert qa_report(moving)["passed"] is True
    report = qa_report(still)
    assert report["passed"] is False
    assert report["max_freeze_sec"] >= 1.0


def test_build_timing_is_contiguous_and_in_frames():
    beats = [
        Beat(role=r, duration_ratio=0.125, image_prompt="a" * 25, on_screen_text="hi there", motion="zoom_in")
        for r in ["hook", "setup", "setup", "escalate", "twist", "reaction", "reaction", "payoff"]
    ]
    timing = build_timing(beats, 28.0)
    assert timing["fps"] == 30 and timing["totalFrames"] == 840
    frames = timing["beats"]
    assert frames[0]["startFrame"] == 0
    assert frames[-1]["endFrame"] == 840
    for a, b in zip(frames, frames[1:]):
        assert a["endFrame"] == b["startFrame"]
