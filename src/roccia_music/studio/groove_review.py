"""Read-only, score-aligned A/B cues for previously verified normal renders."""
from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

from ..engine.arrangement import bars_to_seconds
from ..measure.loudness import SILENCE, integrated_lufs, lufs_status
from ..measure.rhythm import bounce
from ..measure.spectrum import band_balance

MAX_WINDOWS = 12
MAX_SECONDS = 6


def _spans(score):
    end = score["end"]["bar"]
    # Section IDs may change when a section is retitled. Compare physical boundaries.
    spans = sorted((lo, hi) for lo, hi in (score.get("sections") or {}).values())
    if not spans:
        count = min(3, max(1, int(end // 2)))
        edges = [int(i * end / count) for i in range(count)] + [end]
        spans = list(zip(edges, edges[1:], strict=False))
    if any(not 0 <= lo < hi <= end for lo, hi in spans):
        raise ValueError("Invalid section range")
    return spans


def _windows(spans, seconds_per_bar):
    """Sample distinct whole-bar passages so fragments and overlaps don't consume the read budget."""
    max_width = min(2, int(MAX_SECONDS / seconds_per_bar))
    passages = {}
    for lo, hi in spans:
        start, stop = math.ceil(lo), math.floor(hi)
        width = min(max_width, stop - start)
        if width > 0 and width * seconds_per_bar >= .4:
            start += (stop - start - width) // 2
            passages[start, start + width] = None
    windows = list(passages)
    count = min(MAX_WINDOWS, len(windows))
    for i in np.linspace(0, len(windows) - 1, count).round().astype(int):
        yield list(windows[i])


def _excerpt(file, bars, seconds_per_bar, skipped_lufs):
    sr = file.samplerate
    first, end = [round(b * seconds_per_bar * sr) for b in bars]
    if end > file.frames:
        raise ValueError("Incomplete mix")
    file.seek(first)
    x = file.read(end - first, always_2d=True).T
    if x.shape[1] != end - first or not np.isfinite(x).all():
        raise ValueError("Invalid PCM")
    level = integrated_lufs(x, sr)
    if level == SILENCE:
        skipped_lufs[lufs_status(x, level, sr)] += 1
        return "gated_or_silent"
    # Bounce reads the mono sum. Strong side-only bass or a treble-only passage
    # cannot give a reliable estimate of low-end motion.
    low = band_balance(x, bands=[(30, 110)], sr=sr)[0]
    if low < -45 or np.mean(x.mean(axis=0) ** 2) < 1e-8:
        return "insufficient_mono_bass"
    return x, level, low


def compare_mixes(base_path: Path, candidate_path: Path, before: dict, after: dict) -> dict:
    """Compare corresponding excerpts only. The caller verifies both render reports first."""
    skipped = Counter()
    skipped_lufs = {"base": Counter(), "candidate": Counter()}
    cues = []
    try:
        if before["bpm"] != after["bpm"]:
            return {"status": "different_tempo"}
        spans = _spans(before)
        if (before["end"]["bar"] != after["end"]["bar"] or bool(before.get("sections")) != bool(after.get("sections"))
                or spans != _spans(after)):
            return {"status": "different_form"}
        bar = bars_to_seconds(before, 1)
        if not math.isfinite(bar) or bar <= 0:
            return {"status": "invalid_tempo"}
        if any(path.is_symlink() or not path.is_file() for path in (base_path, candidate_path)):
            return {"status": "unavailable_audio"}
        with sf.SoundFile(base_path) as a, sf.SoundFile(candidate_path) as b:
            if (a.samplerate != b.samplerate or a.channels != b.channels
                    or not 8000 <= a.samplerate <= 96000 or a.channels not in (1, 2)):
                return {"status": "incompatible_audio"}
            for bars in _windows(spans, bar):
                left = _excerpt(a, bars, bar, skipped_lufs["base"])
                right = _excerpt(b, bars, bar, skipped_lufs["candidate"])
                if isinstance(left, str) or isinstance(right, str):
                    skipped[left if isinstance(left, str) else right] += 1
                    continue
                target = min(left[1], right[1])
                # Attenuate only, locally, at analysis time. Leave the mix files untouched.
                levels, motion = [], []
                for pcm, lufs, _ in (left, right):
                    gain = target - lufs
                    levels.append(round(gain, 2))
                    motion.append(round(bounce(pcm * 10 ** (gain / 20), before["bpm"], sr=a.samplerate), 2))
                cues.append(dict(bars=bars, trim_db=levels, bounce_db=motion, low_share_delta_db=round(right[2] - left[2], 2)))
    except (OSError, RuntimeError, ValueError, OverflowError, TypeError, KeyError, ZeroDivisionError):
        return {"status": "unavailable_audio_or_grid"}
    # Keep one legacy reason per pair. Both sides can independently lack usable LUFS.
    counts = {"skipped": dict(skipped)}
    if any(skipped_lufs.values()):
        counts["skipped_lufs"] = {side: dict(reasons) for side, reasons in skipped_lufs.items() if reasons}
    if not cues:
        return {"status": "no_comparable_windows", **counts}
    # Do not recommend arbitrary "problem bars" when both measurements agree.
    changes = [c for c in cues if c["bounce_db"][0] != c["bounce_db"][1] or c["low_share_delta_db"]]
    changes.sort(key=lambda c: (abs(c["bounce_db"][1] - c["bounce_db"][0]), abs(c["low_share_delta_db"])), reverse=True)
    return dict(status="ok", compared=len(cues), **counts, audition=changes[:3],
                scope="Sampled bars [start,end), zero-based. Pairs [base,candidate], trims match local LUFS. "
                      "Largest changes in mono 30–110 Hz beat envelope range. Low share delta is candidate minus base. "
                      "Listen for pulse and space in context. Bounce alone cannot judge groove or quality.")
