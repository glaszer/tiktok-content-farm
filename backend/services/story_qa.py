"""Motion QA for rendered story videos.

Stills can look perfect while the motion is frozen, so we measure the frames themselves:
decode a tiny grayscale copy, compare each frame with the previous one, and report any
stretch that does not change for at least `min_sec`.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

# Средняя абсолютная разница яркости соседних кадров (шкала 0..255) на уменьшенной копии.
# Ниже порога = кадр почти не изменился. Порог предварительный: калибруется на реальных кадрах FLUX.
FREEZE_THRESHOLD = 0.05
MIN_FREEZE_SEC = 0.5
QA_WIDTH, QA_HEIGHT = 108, 192


def decode_gray_frames(video: Path, width: int = QA_WIDTH, height: int = QA_HEIGHT) -> np.ndarray:
    """Все кадры видео как массив (frames, height, width), grayscale, маленький размер."""
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video),
            "-vf", f"scale={width}:{height},format=gray",
            "-f", "rawvideo", "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    frame_size = width * height
    count = len(raw) // frame_size
    return np.frombuffer(raw[: count * frame_size], dtype=np.uint8).reshape(count, height, width)


def frame_changes(frames: np.ndarray) -> np.ndarray:
    """Средняя разница между каждым кадром и предыдущим. Длина на 1 меньше числа кадров."""
    if len(frames) < 2:
        return np.zeros(0, dtype=np.float64)
    diffs = np.abs(frames[1:].astype(np.int16) - frames[:-1].astype(np.int16))
    return diffs.reshape(len(diffs), -1).mean(axis=1)


def find_freezes(
    changes: np.ndarray,
    fps: int,
    min_sec: float = MIN_FREEZE_SEC,
    threshold: float = FREEZE_THRESHOLD,
) -> list[tuple[float, float]]:
    """Отрезки в секундах, где кадры не менялись дольше min_sec. Индекс i = переход i -> i+1."""
    need = max(1, round(min_sec * fps))
    still = changes < threshold
    freezes: list[tuple[float, float]] = []
    run_start: int | None = None
    for i, is_still in enumerate(list(still) + [False]):  # хвост закрывает последний отрезок
        if is_still and run_start is None:
            run_start = i
        elif not is_still and run_start is not None:
            run_len = i - run_start
            if run_len >= need:
                freezes.append((round(run_start / fps, 3), round((i + 1) / fps, 3)))
            run_start = None
    return freezes


def qa_report(video: Path, fps: int = 30) -> dict[str, object]:
    frames = decode_gray_frames(video)
    changes = frame_changes(frames)
    freezes = find_freezes(changes, fps)
    max_freeze = max((end - start for start, end in freezes), default=0.0)
    return {
        "frames": int(len(frames)),
        "mean_change": round(float(changes.mean()) if len(changes) else 0.0, 3),
        "min_change": round(float(changes.min()) if len(changes) else 0.0, 3),
        "freezes": [{"start": s, "end": e} for s, e in freezes],
        "max_freeze_sec": round(max_freeze, 3),
        "threshold": FREEZE_THRESHOLD,
        "passed": not freezes,
    }
