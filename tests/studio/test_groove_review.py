"""Small metering signals exercise the matched-render comparison without rendering music."""
import asyncio
import json
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from roccia_music.server import MCPServer, _Registrar
from roccia_music.studio import groove_review as gr
from roccia_music.studio import mcp_tools
from roccia_music.studio.multiverse import _hash

SR = 12000
SCORE = {"bpm": 120, "sections": {"a": [0, 2], "b": [2, 4]}, "end": {"bar": 4}}


def signal(bars=4, hz=60):
    return .2 * np.sin(2 * np.pi * hz * np.arange(2 * bars * SR) / SR)


def write(tmp_path, x, name="base", sr=SR):
    path = tmp_path / (name + ".wav")
    sf.write(path, x, sr, subtype="FLOAT")
    return path


def test_gain_change_only_has_no_motion_delta_and_no_writes(tmp_path):
    a = write(tmp_path, signal())
    b = write(tmp_path, signal() * 2, "other")
    saved = [p.read_bytes() for p in (a, b)]
    result = gr.compare_mixes(a, b, SCORE, SCORE)
    assert result["status"] == "ok" and result["compared"] == 2
    assert result["audition"] == []
    assert [p.read_bytes() for p in (a, b)] == saved
    json.dumps(result, allow_nan=False)


def test_largest_change_is_local_and_level_matched(tmp_path):
    x = signal()
    y = x.copy()
    y[4 * SR:] *= np.where(np.arange(4 * SR) % (SR // 2) < SR // 4, .1, 1)
    a, b = write(tmp_path, x), write(tmp_path, y, "other")
    result = gr.compare_mixes(a, b, SCORE, {**SCORE, "sections": {"x": [0, 2], "y": [2, 4]}})
    cue = result["audition"][0]
    assert cue["bars"] == [2, 4]
    assert cue["bounce_db"][1] - cue["bounce_db"][0] > 15
    assert cue["trim_db"][0] < -1 and cue["trim_db"][1] == 0
    assert len(result["audition"]) == 1
    louder = write(tmp_path, y * 2, "louder")
    louder_cue = gr.compare_mixes(a, louder, SCORE, SCORE)["audition"][0]
    assert louder_cue["trim_db"][0] == 0
    assert louder_cue["trim_db"][1] == pytest.approx(-6.02 - cue["trim_db"][0], abs=.02)
    assert louder_cue["bounce_db"] == pytest.approx(cue["bounce_db"], abs=.01)


def test_no_guessing_when_sections_or_bpm_change(tmp_path):
    a = write(tmp_path, signal())
    assert gr.compare_mixes(a, a, SCORE, {**SCORE, "bpm": 128})["status"] == "different_tempo"
    changed = {**SCORE, "sections": {"a": [0, 1], "b": [1, 4]}}
    assert gr.compare_mixes(a, a, SCORE, changed)["status"] == "different_form"
    assert gr.compare_mixes(a, tmp_path / "missing.wav", SCORE, SCORE)["status"] == "unavailable_audio"
    assert gr.compare_mixes(a, write(tmp_path, signal(1), "short"), SCORE, SCORE)["status"] == "unavailable_audio_or_grid"
    assert gr.compare_mixes(a, write(tmp_path, signal(), "other", 8000), SCORE, SCORE)["status"] == "incompatible_audio"


def test_skip_silence_no_low_band_and_mono_cancellation(tmp_path):
    x = signal()
    a = write(tmp_path, np.stack((x, x), axis=1))
    silent = np.zeros_like(x)
    for left, right, reason in ((silent, silent, "gated_or_silent"), (x, -x, "insufficient_mono_bass"),
                                (signal(hz=3200), signal(hz=3200), "insufficient_mono_bass")):
        b = write(tmp_path, np.stack((left, right), axis=1), "other")
        expected = {"status": "no_comparable_windows", "skipped": {reason: 2}}
        if reason == "gated_or_silent":
            expected["skipped_lufs"] = {"candidate": {"silent": 2}}
        assert gr.compare_mixes(a, b, SCORE, SCORE) == expected


def test_studio_compare_distinguishes_both_sides_without_remeasuring(tmp_path):
    server = MCPServer(name="groove-check")
    mcp_tools.register(_Registrar(server))
    (tmp_path / "arrangements").mkdir()
    (tmp_path / "project.json").write_text("{}")
    (tmp_path / "source.wav").touch()
    score = dict(schema="roccia.arrangement/1", bpm=240, bars=2, sections={"a": [0, 1], "b": [1, 2]},
                 sounds={}, tracks=[dict(id="track", bus="music", stem="source.wav", parts=[{"from": 0, "to": 2}])])
    report = dict(schema="roccia.render/1", variant="normal", arrangement_fingerprint=_hash(score),
                  master=dict(lufs=-14, true_peak_db=-2))
    x = signal(1)[:SR]
    for version, first in (("v1", x * 0), ("v2", x * 1e-5), ("v3", None)):
        (tmp_path / "arrangements" / f"{version}.json").write_text(json.dumps(score))
        directory = tmp_path / "renders" / version
        directory.mkdir(parents=True)
        if first is not None:
            write(directory, np.r_[first, x], "mix")
        (directory / "report.json").write_text(json.dumps(report))

    def compare(candidate):
        args = dict(project_dir=str(tmp_path), base="v1", candidate=candidate)
        data = asyncio.run(server.call_tool("studio_compare", args)).structured_content
        assert data["ok"]
        return data["groove_review"]

    with patch.object(gr, "integrated_lufs", wraps=gr.integrated_lufs) as meter:
        result = compare("v2")
        assert result["status"] == "ok" and result["compared"] == 1
        assert result["skipped"] == {"gated_or_silent": 1}
        assert result["skipped_lufs"] == {"base": {"silent": 1}, "candidate": {"below_gate": 1}}
        assert compare("v3") == {"status": "unavailable_audio"}
        assert meter.call_count == 4


def test_lufs_reason_survives_other_side_skipping_for_bass(tmp_path):
    a = write(tmp_path, signal(hz=3200))
    b = write(tmp_path, signal() * 1e-5, "weak")
    result = gr.compare_mixes(a, b, SCORE, SCORE)
    assert result == {"status": "no_comparable_windows", "skipped": {"insufficient_mono_bass": 2},
                      "skipped_lufs": {"candidate": {"below_gate": 2}}}


def test_overlapping_sections_compare_or_skip_the_same_passage_once(tmp_path):
    score = dict(bpm=240, end={"bar": 2}, sections={"wide": [.25, 2], "narrow": [1, 2]})
    x = signal(1)
    y = x * np.where(np.arange(len(x)) % (SR // 4) < SR // 8, .1, 1)
    a = write(tmp_path, x)
    b = write(tmp_path, y, "other")
    weak = write(tmp_path, x * 1e-5, "weak")
    with patch.object(gr, "integrated_lufs", wraps=gr.integrated_lufs) as meter:
        result = gr.compare_mixes(a, b, score, score)
        assert result["compared"] == 1 and [cue["bars"] for cue in result["audition"]] == [[1, 2]]
        assert meter.call_count == 2
        skipped = gr.compare_mixes(a, weak, score, score)
        assert skipped["skipped"] == {"gated_or_silent": 1}
        assert skipped["skipped_lufs"] == {"candidate": {"below_gate": 1}}
        assert meter.call_count == 4
        # A different cut can yield the same whole bars. Still reject the form mismatch.
        changed = dict(score, sections={"wide": [.5, 2], "narrow": [1, 2]})
        assert gr.compare_mixes(a, b, score, changed) == {"status": "different_form"}
        assert meter.call_count == 4


def test_partial_sections_do_not_displace_complete_windows():
    # Sampling 12 of these 13 sections before filtering would omit the only complete bar.
    fragments = [(i / 8, (i + 1) / 8) for i in [*range(6), *range(16, 22)]]
    assert not list(gr._windows(fragments, 1))
    assert list(gr._windows(sorted([*fragments, (1, 2)]), 1)) == [[1, 2]]
    assert list(gr._windows([(0, 1.75), (1.75, 2.25), (2.25, 4)], 1)) == [[0, 1], [3, 4]]
    assert list(gr._windows([(0, 2), (1, 3)], 1)) == [[0, 2], [1, 3]]


def test_read_budget_is_bounded_even_for_long_tracks():
    windows = list(gr._windows([(i * 8, i * 8 + 8) for i in range(5000)], 4))
    assert len(windows) == gr.MAX_WINDOWS
    assert all(0 < (stop - start) * 4 <= gr.MAX_SECONDS for start, stop in windows)
    assert windows[0][0] < 8 and windows[-1][0] >= 4999 * 8


def test_nonfinite_data_is_unavailable_without_numbers(tmp_path):
    x = signal()
    x[10] = np.nan
    path = write(tmp_path, x)
    result = gr.compare_mixes(path, path, SCORE, SCORE)
    assert result["status"] == "unavailable_audio_or_grid"
    json.dumps(result, allow_nan=False)
