"""Source and report checks use only temporary synthetic signals and local test metadata."""
import asyncio
import json
import os

import numpy as np
import pytest
import soundfile as sf

from roccia_music.core.errors import RocciaError
from roccia_music.engine import voice_plugins
from roccia_music.server import build_server
from roccia_music.studio import diagnosis, folder, masking, processor_advisor
from roccia_music.studio.multiverse import _hash

SR = 48000


def tone(hz=220, seconds=2):
    return np.sin(2 * np.pi * hz * np.arange(seconds * SR) / SR)


@pytest.fixture()
def project(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Test", 120)
    arr["sounds"] = {"phase": {"file": "phase.wav"}}
    arr["tracks"] = [
        dict(id="lead", bus="voce", stem="take.wav", parts=[{"from": 0, "to": 1, "offset_s": 1}]),
        dict(id="phase", bus="music", sound="phase", parts=[{"hits": [[0, 0, 1]]}]),
        dict(id="missing", bus="music", stem="missing.wav", parts=[{"from": 0, "to": 1}]),
        dict(id="off", bus="voce", stem="take.wav", mute=True, parts=[{"from": 0, "to": 1}]),
        dict(id="empty", bus="voce", stem="take.wav", parts=[]),
    ]
    sf.write(tmp_path / "phase.wav", np.column_stack([tone(), -tone()]), SR, subtype="FLOAT")
    sf.write(tmp_path / "take.wav", np.r_[np.ones(SR), tone() * np.repeat([.03, .4], SR)], SR)
    folder.write_new_version(tmp_path, arr)
    monkeypatch.setattr(voice_plugins, "locate", lambda name: None)
    return tmp_path


def score(project):
    return json.loads((project / "arrangements/v1.json").read_text())


def test_read_only_no_render(project):
    def files():
        return {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}

    before = files()
    data = diagnosis.diagnose(project, "v1")
    assert files() == before
    assert data["render"] == {"status": "missing"}
    lead, phase, missing, muted, empty = data["sources"]
    assert lead["start_s"] == 1 and lead["full_scale_frames"] == 0
    assert lead["active_spread_db"] == pytest.approx(22.5, abs=.1)
    assert lead["audition"]["processor"] == "compressor"
    assert phase["correlation"] == -1 and phase["mono_vs_stereo_db"] <= -100
    assert set(phase["flags"]) == {"possible_clipping", "low_correlation", "mono_loss"}
    assert phase["hold"] == "check_source_first" and "audition" not in phase
    assert [r["status"] for r in (missing, muted, empty)] == ["unavailable", "muted", "empty"]
    json.dumps(data, allow_nan=False)


@pytest.mark.parametrize(("signal", "expected"), [("dynamics", "ZL Compressor"), ("resonance", "ZL Equalizer 2")])
def test_one_native_audition_when_measured(project, monkeypatch, signal, expected):
    if signal == "resonance":
        sf.write(project / "take.wav", .3 * tone(600, 3), SR)
    monkeypatch.setattr(voice_plugins, "locate", lambda name: name == expected)
    row, = diagnosis.diagnose(project, "v1", ["lead"])["sources"]
    assert row["audition"]["processor"] == expected
    assert row["audition"]["native"] is True


@pytest.mark.parametrize(("meta", "track", "hold"), [
    ({"roccia_locks": {"lead": ["inserts"]}}, {}, "locked"),
    ({"roccia_rack": {"lead": {"locked": ["compressor"]}}}, {}, "locked"),
    ({"roccia_monitor": {"auto": True}}, {}, "auto"),
    ({"auto_master": True}, {}, "auto"),
    ({"roccia_forme": {"lead": {"ref": "take.wav"}}}, {}, "printed_or_edited"),
    ({}, {"role": "vocal_double"}, "printed_or_edited"),
    ({}, {"inserts": [{"effect": "compressor", "params": {}}]}, "review_existing_processing"),
])
def test_never_stack(project, monkeypatch, meta, track, hold):
    raw = score(project)
    raw["meta"].update(meta)
    raw["tracks"][0].update(track)
    folder.write_new_version(project, raw)
    monkeypatch.setattr(voice_plugins, "locate", lambda name: pytest.fail("No new processor on a protected track"))
    row, = diagnosis.diagnose(project, "v2", ["lead"])["sources"]
    assert row["hold"] == hold and "audition" not in row


@pytest.mark.parametrize("voice", [True, False])
def test_stereo_excerpt_distinguishes_silent_side_from_imbalance_and_phase(voice):
    sr = 16000
    x = .12 * np.sin(2 * np.pi * 220 * np.arange(sr // 2) / sr)
    silent = np.zeros_like(x)

    def measure(*channels):
        pcm = np.stack(channels)
        return diagnosis._measure((np.mean(pcm ** 2), 0, pcm, sr), voice)

    for left, right, side in ((silent, x, "left"), (x, silent, "right")):
        row = measure(left, right)
        assert row["silent_channel"] == side and "correlation" not in row
        assert row["mono_vs_stereo_db"] == -3.01 and not row["flags"]
    for other in (x, .05 * x, 1e-7 * x, np.full_like(x, 1e-6)):
        assert "silent_channel" not in measure(x, other)
    assert "silent_channel" not in measure(x)
    assert measure(silent, silent)["status"] == "quiet_excerpt"
    opposite = measure(x, -x)
    assert "silent_channel" not in opposite and opposite["correlation"] == -1
    assert set(opposite["flags"]) == {"mono_loss", "low_correlation"}


def test_dual_mono_keeps_stereo_metering_but_has_no_side_for_processors(monkeypatch):
    sr = 16000
    t = np.arange(sr // 2) / sr
    x = .12 * np.cos(2 * np.pi * 250 * t)
    y = .07 * x + .008 * np.sin(2 * np.pi * 550 * t)
    monkeypatch.setattr(processor_advisor, "available", lambda name: name in {"widen", "mono_below", "gain"})

    def measure(*channels):
        pcm = np.stack(channels)
        return diagnosis._measure((np.mean(pcm ** 2), 0, pcm, sr), True)

    mono, dual = measure(x), measure(x, x)
    assert dual["channels"] == 2 and dual["identical_channels"] and dual["correlation"] == 1
    assert dual["sample_peak_dbfs"] == mono["sample_peak_dbfs"]
    assert dual["lufs"] - mono["lufs"] == pytest.approx(3.01, abs=.1)
    stereo = measure(x, y)
    assert stereo == measure(y, x)
    near = measure(x, .9999 * x)
    assert near["correlation"] == 1 and near["mono_vs_stereo_db"] == 0
    for goal in ("width", "mono_bass"):
        for row in (mono, dual):
            decision = processor_advisor.recommend(goal, evidence=row)
            assert decision["hold"] == "no_stereo_side_signal" and not decision["candidates"]
        for row in (near, stereo):
            assert "identical_channels" not in row and processor_advisor.recommend(goal, evidence=row)["candidates"]
    assert processor_advisor.recommend("trim", evidence=dual)["candidates"]
    dc = measure(np.full_like(x, .1), np.full_like(x, .1))
    assert "correlation" not in dc
    assert processor_advisor.recommend("width", evidence=dc)["hold"] == "check_source_first"


@pytest.mark.parametrize("length,selected,reads", [
    (16000, 0, 1), (16001, 1, 1), (24001, 4000, 1), (32000, 16000, 1), (48001, 32001, 3),
])
def test_short_overlapping_excerpt_reads_preserve_window_and_offset(tmp_path, monkeypatch, length, selected, reads):
    sr, skip, size = 8000, 1000, 16000
    data = np.full((skip + length + 50, 2), .75, dtype=np.float32)
    data[skip:skip + length] = .01
    data[skip + selected:skip + selected + size] = [.25, -.125]
    path = tmp_path / "source.wav"
    sf.write(path, data, sr, subtype="FLOAT")
    track = dict(stem=path.name, parts=[{"from": 0, "to": length / (2 * sr), "offset_s": skip / sr}])
    arr = dict(bpm=120, bars=4, end={"bar": 4})
    original = sf.SoundFile.read
    counts = []

    def counted(file, *args, **kwargs):
        samples = original(file, *args, **kwargs)
        counts.append(len(samples))
        return samples

    monkeypatch.setattr(sf.SoundFile, "read", counted)
    power, start, x, rate = diagnosis._excerpt(path, track, arr)
    assert start == (skip + selected) / sr and rate == sr
    assert np.array_equal(x.T, data[skip + selected:skip + selected + size])
    assert power == np.mean(x * x)
    assert len(counts) == reads and sum(counts) == min(length, 3 * size)


def test_silent_padding_does_not_trigger_vocal_compression():
    sr = 16000
    t = np.arange(sr * 4 // 5) / sr
    for wave in (np.sin, np.cos):
        x = .09 * wave(2 * np.pi * 250 * t) * np.where(t < .3, .255, 1.)
        for pre, post in ((0, 0), (2032, 2448)):
            pcm = np.stack([np.pad(x, (pre, post))] * 2)
            row = diagnosis._measure((np.mean(pcm ** 2), 0, pcm, sr), True)
            assert row["active_spread_db"] == 11.9 and "vocal_level_range" not in row["flags"]


def test_constant_voltage_cannot_trigger_vocal_processing_or_ducking(tmp_path, monkeypatch):
    from roccia_music.engine.vocal_finish import vocal_finish
    from roccia_music.engine.vocal_produce import vocal_produce

    monkeypatch.setattr(processor_advisor, "available", lambda name: False)
    monkeypatch.setattr(voice_plugins, "locate", lambda name: pytest.fail("No plugin lookup"))
    (tmp_path / "project.json").write_text("{}")
    sr = 16000
    t = np.arange(sr * 4 // 5) / sr
    tone = .08 * np.sin(2 * np.pi * 250 * t)
    phrase = tone * ((t >= .2) & (t < .5))
    dc = np.full_like(t, .1)
    signals = {"left": (dc, dc * 0), "both": (dc, dc), "opposite": (dc, -dc), "full": (dc * 10, dc * 0),
               "offset": (phrase, dc), "biased": (phrase + dc, phrase - dc), "dry": (phrase, -phrase),
               "pad": (tone, tone)}
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={}, sections={})
    for tid, channels in signals.items():
        sf.write(tmp_path / f"{tid}.wav", np.column_stack(channels), sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="music" if tid == "pad" else "voce",
                                  parts=[{"from": 0, "to": 1}]))
    folder.write_new_version(tmp_path, arr)
    path = tmp_path / "arrangements/v1.json"
    result = diagnosis.diagnose(tmp_path, "v1", compact=True)
    rows = {r["id"]: r for r in result["sources"]}
    assert any(issue["code"] == "check_dc" for issue in result["review"]["issues"])
    for tid in ("left", "both", "opposite", "full"):
        assert "check_dc" in rows[tid]["flags"] and rows[tid]["hold"] == "check_source_first"
        report = vocal_finish(path, voice_ids=[tid])
        assert not report["phrases"] and not report["proposals"]
        assert report["voices"][0]["analysis"]["active_dbfs"] is None
        if tid == "full":
            assert report["voices"][0]["peak_dbfs"] == 0 and "possible_clipping" in rows[tid]["flags"]
        with pytest.raises(RocciaError, match="No sustained voice activity"):
            vocal_produce(path, voice_ids=[tid], compact=True)
    assert processor_advisor.recommend("width", evidence={"flags": ["check_dc"]})["hold"] == "check_source_first"
    for tid in ("offset", "biased", "dry"):
        report = vocal_finish(path, voice_ids=[tid])
        assert [(p["start_s"], p["end_s"]) for p in report["phrases"]] == [(.2, .5)]
        assert report["backing"][0]["overlap_s"] == .3
    assert "check_dc" not in rows["dry"]["flags"] and "check_dc" not in rows["pad"]["flags"]


def test_vocal_warning_requires_both_missing_loudness_and_a_weak_peak():
    sr = 16000
    wave = np.cos(2 * np.pi * 1800 * np.arange(sr * 4 // 5) / sr)

    def measure(gain, *, short=False, voice=True):
        x = gain * (wave[:sr // 5] if short else wave)[None, :]
        row = diagnosis._measure((np.mean(x * x), 0, x, sr), voice)
        return row["lufs_status"], row["flags"]

    assert measure(.000999, short=True) == ("too_short", ["gated_or_silent"])
    assert measure(.001, short=True) == ("too_short", [])
    assert measure(.0007) == ("ok", [])
    assert measure(.0001, voice=False) == ("below_gate", [])


def test_quiet_vocal_decisions_survive_compaction(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={})
    sr = 16000
    wave = np.cos(2 * np.pi * 1800 * np.arange(sr * 4 // 5) / sr)
    for tid, gain in (("zero", 0), ("trace", 1e-6), ("low", 1e-4), ("low2", 5e-5), ("short", .12), ("normal", .12)):
        samples = wave[:sr // 5] if tid == "short" else wave
        sf.write(tmp_path / f"{tid}.wav", gain * samples, sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="voce", parts=[{"from": 0, "to": 1}]))
    folder.write_new_version(tmp_path, arr)
    monkeypatch.setattr(processor_advisor, "available", {"compressor", "vocal_level"}.__contains__)
    for ids in (["low", "low2"], ["zero"], ["trace"], ["short", "normal"]):
        full = diagnosis.diagnose(tmp_path, "v1", ids)
        small = diagnosis.diagnose(tmp_path, "v1", ids, compact=True)
        assert full["review"] == small["review"]
        issues = small["review"]["issues"]
        quiet = ids[0] != "short"
        assert len(issues) == int(quiet)
        if quiet:
            assert issues[0]["tracks"] == [ids[0]] and issues[0]["severity"] == "warning"
            assert ("silenzio digitale" in issues[0]["reason"]) == (ids[0] == "zero")
        for result in (full, small):
            for row in result["sources"]:
                decision = processor_advisor.advise("dynamics", role="vocal", evidence=row, compact=result is small)
                if quiet:
                    assert "gated_or_silent" in row["flags"] and "audition" not in row
                    assert decision["hold"] == "check_source_first" and not decision["candidates"]
                else:
                    assert not row["flags"] and decision["candidates"]


@pytest.mark.parametrize("shift_frames,offset", [(0, .8), (3, .9), (2.5, .9), (2.51, .9)])
def test_boosted_quiet_excerpt_holds_only_matching_pair_passages(tmp_path, monkeypatch, shift_frames, offset):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    sections = {f"weak{i}": [i / 20, .4] for i in range(4)}
    sections.update(repeat=[.4, .6], phrase=[.6, .9])
    arr.update(bars=1, end={"bar": 1}, sounds={}, sections=sections)
    sr = 12000
    wave = np.cos(2 * np.pi * 1800 * np.arange(sr * 2) / sr)
    sf.write(tmp_path / "lead.wav", wave * np.where(np.arange(len(wave)) < .8 * sr, .0001, .009), sr, subtype="FLOAT")
    sf.write(tmp_path / "pad.wav", .03 * wave, sr, subtype="FLOAT")
    arr["tracks"] = [
        dict(id="lead", bus="voce", stem="lead.wav", parts=[
            {"from": 0, "to": .4, "offset_s": 0, "gain_db": 40},
            {"from": .4, "to": .6, "offset_s": .2, "gain_db": 40},
            {"from": .6, "to": .9, "offset_s": offset}]),
        dict(id="pad", bus="music", stem="pad.wav", parts=[{"from": 0, "to": 1}]),
    ]
    # 2.5 and 2.51 round to different mixer frames but the same displayed seconds.
    # The repeated quiet clip must end before the active phrase in either case.
    shift = shift_frames / (2 * SR)
    for part in arr["tracks"][0]["parts"]:
        part["from"] += shift
        part["to"] += shift
    for span in sections.values():
        span[0] += shift
        span[1] += shift
    folder.write_new_version(tmp_path, arr)
    monkeypatch.setattr(processor_advisor, "available", {"eq"}.__contains__)
    full = diagnosis.diagnose(tmp_path, "v1")
    small = diagnosis.diagnose(tmp_path, "v1", compact=True)
    assert full["review"] == small["review"]
    assert "gated_or_silent" in small["sources"][0]["flags"]
    pairs = [i for i in small["review"]["issues"] if i["code"] == "voice_backing"]
    assert [(i["section"], i["protected"]) for i in pairs] == [("phrase", False)]
    findings = small["context"]["findings"]
    assert len(findings) == 6 and sum("held_mask_v1" in row for row in findings) == 5
    for row, original in zip(findings, full["context"]["findings"], strict=True):
        if original["section"] == "phrase":
            assert row == original and row["audition"]["target"] == "pad"
            advice = processor_advisor.advise(evidence=row, compact=True)
            assert advice["apply_bars"] == [.6, .9] and len(advice["candidates"]) == 1
            assert advice["candidates"] == processor_advisor.advise(evidence=original)["candidates"]
        else:
            assert masking.expand_held(row) == original
            assert original["holds"] == {"lead": "check_source_first"}
            assert "gated_or_silent" in original["flags"]
            for evidence in (row, original):
                advice = processor_advisor.advise(evidence=evidence, compact=evidence is row)
                assert not advice["candidates"] and "quiet vocal excerpt" in advice["scope"]
    # Restore the two compact representations used by this fixture and compare every field.
    defaults = small.pop("measured_defaults", {})
    for source in small["sources"]:
        if source["status"] == "measured":
            source.update(defaults)
    small["context"].pop("held_mask_v1_columns")
    small["context"]["findings"] = [masking.expand_held(r) if "held_mask_v1" in r else r for r in findings]
    assert small == full


def test_silence_short_invalid_and_outside(project):
    for x, status in [(np.zeros(2 * SR), "quiet_excerpt"), (.1 * tone(), "measured"), (np.full(2 * SR, np.nan), "unavailable")]:
        sf.write(project / "phase.wav", x[:4000], SR, subtype="FLOAT")
        row, = diagnosis.diagnose(project, "v1", ["phase"])["sources"]
        assert row["status"] == status and row.get("lufs") is None
        assert "audition" not in row
    external = project / "other"
    external.mkdir()
    (external / "project.json").write_text("{}")
    raw = score(project)
    raw["tracks"][0]["stem"] = "../take.wav"
    folder.write_new_version(external, raw)
    row, = diagnosis.diagnose(external, "v1", ["lead"])["sources"]
    assert row["status"] == "unavailable"


def test_report_matches_score_only(project):
    report = project / "renders/v1/report.json"
    report.parent.mkdir(parents=True)
    data = dict(schema="roccia.render/1", variant="normal", master=dict(lufs=-12, true_peak_db=-.2),
                measurements=dict(phone=dict(mono_vs_stereo_db=-6), correlation=.1, side_below_150_db=-15))

    def check():
        report.write_text(json.dumps(data))
        return diagnosis.diagnose(project, "v1", ["lead"])["render"]

    assert check() == {"status": "unverified"}
    data.update(arrangement_fingerprint="different")
    assert check() == {"status": "stale_score"}
    data.update(arrangement_fingerprint=_hash(score(project)))
    mix = check()
    assert mix["status"] == "matched_score" and mix["target_lufs"] == -9 and mix["ceiling_db"] == -1
    assert set(mix["flags"]) == {"off_target_lufs", "above_ceiling", "low_correlation", "mono_loss", "wide_lows"}
    data.update(master=dict(lufs=-9, true_peak_db=-1), measurements=None)
    assert check()["flags"] == []
    data["master"]["lufs"] = float("nan")
    assert check() == {"status": "invalid"}
    data["master"]["lufs"] = -9
    data["variant"] = "slowed"
    assert check() == {"status": "invalid"}
    data["variant"] = "normal"
    os.utime(project / "take.wav", (2_500_000_000, 2_500_000_000))
    assert check() == {"status": "newer_audio"}


def test_mcp_scope_validation(project):
    server = build_server()

    def call(version, tracks):
        args = {"project_dir": str(project), "version": version, "tracks": tracks}
        return asyncio.run(server.call_tool("studio_diagnose", args)).structured_content

    assert call("v1", ["lead"])["ok"]
    for version, tracks in [("live", None), ("v1", []), ("v1", ["missing_id"]), ("v1", ["lead", "lead"])]:
        assert not call(version, tracks)["ok"]


def test_identical_source_parts_reviewed_even_if_scoped(project):
    raw = score(project)
    raw["tracks"].append(dict(raw["tracks"][0], id="parallel", gain_db=-12))
    folder.write_new_version(project, raw)
    row, = diagnosis.diagnose(project, "v2", ["lead"])["sources"]
    assert row["same_source_and_parts"] == ["parallel"]
    assert row["hold"] == "check_parallel_layers" and "audition" not in row


def test_parallel_dry_analysis_and_masking_are_shared_only_within_call(project, monkeypatch):
    raw = score(project)
    ids = ["lead", "double-a", "double-b", "double-c", "double-d"]
    raw["tracks"] = [dict(raw["tracks"][0], id=tid, gain_db=-i) for i, tid in enumerate(ids)]
    raw["meta"].update(roccia_locks={"double-a": ["inserts"]})
    folder.write_new_version(project, raw)
    sf.write(project / "take.wav", .2 * tone(1800, 3), SR)
    measured, read = [], []
    measure, audio = diagnosis._measure, masking._audio

    def count_measure(excerpt, voice):
        measured.append(voice)
        return measure(excerpt, voice)

    def count_audio(path, track, *args):
        read.append(track["id"])
        return audio(path, track, *args)

    monkeypatch.setattr(diagnosis, "_measure", count_measure)
    monkeypatch.setattr(masking, "_audio", count_audio)
    full = diagnosis.diagnose(project, "v2")
    assert measured == [True] and read == ids
    assert len({f["competing_dbfs"] for f in full["context"]["findings"]}) == 4
    assert all("metrics_from" not in row for row in full["sources"])
    assert full["sources"][0]["flags"] is not full["sources"][1]["flags"]
    compact = diagnosis.diagnose(project, "v2", compact=True)
    assert measured == [True, True] and read == ids * 2
    assert len(json.dumps(compact)) < len(json.dumps(full))
    assert compact.pop("parallel_groups") == [ids]
    owner = compact["sources"][0]
    assert owner["hold"] == "check_parallel_layers"
    assert compact["sources"][1]["hold"] == "locked"
    for row in compact["sources"][1:]:
        assert row.pop("metrics_from") == owner["id"] and "lufs" not in row
        for key in owner.keys() - {"id", "status", "flags", "location", "hold", "audition"}:
            row[key] = owner[key]
    for row in compact["sources"]:
        row["same_source_and_parts"] = [tid for tid in ids if tid != row["id"]]
    assert compact == full
    scoped = diagnosis.diagnose(project, "v2", tracks=ids[1:3], compact=True)
    assert scoped["sources"][1]["metrics_from"] == ids[1]
    assert "metrics_from" not in scoped["sources"][0]
    assert scoped["parallel_groups"] == [ids]


def test_compact_mcp_defaults_apply_to_measured_sources_only(project):
    raw = score(project)
    lead = raw["tracks"][0]
    for i in range(2):
        name = f"distinct-{i}.wav"
        sf.write(project / name, tone(500 + i * 100, 3) * .1, SR)
        raw["tracks"].append(dict(lead, id=f"take-{i}", stem=name))
    folder.write_new_version(project, raw)
    args = {"project_dir": str(project), "version": "v2"}
    server = build_server()

    def call(**kw):
        return asyncio.run(server.call_tool("studio_diagnose", {**args, **kw})).structured_content

    full, brief = call(), call(compact=True)
    assert full["ok"] and brief["ok"] and len(json.dumps(brief)) < len(json.dumps(full))
    defaults = brief.pop("measured_defaults")
    assert "channels" not in defaults and "start_s" not in defaults
    assert defaults["duration_s"] == 2 and "full_scale_frames" not in defaults
    assert next(r for r in brief["sources"] if r["id"] == "phase")["full_scale_frames"] > 0
    for row in brief["sources"]:
        if row["status"] == "measured":
            row.update(defaults)
    assert brief == full


def test_different_offset_voice_class_and_file_revision_are_independent(project, monkeypatch):
    raw = score(project)
    lead = raw["tracks"][0]
    raw["tracks"] = [lead, dict(lead, id="pad", bus="music"), dict(lead, id="double"),
                     dict(lead, id="shifted", parts=[{"from": 0, "to": 1, "offset_s": 0}])]
    folder.write_new_version(project, raw)
    result = diagnosis.diagnose(project, "v2", compact=True)
    assert [r.get("metrics_from") for r in result["sources"]] == [None, None, "lead", None]
    assert result["sources"][-1]["start_s"] == 0
    resolve = diagnosis._source
    calls = []

    def replace_before_next(*args):
        calls.append(True)
        if len(calls) == 2:
            sf.write(project / "take.wav", np.zeros(2 * SR), SR)
        return resolve(*args)

    monkeypatch.setattr(diagnosis, "_source", replace_before_next)
    a, b = diagnosis.diagnose(project, "v2", tracks=["lead", "double"], compact=True)["sources"]
    assert a["status"] == "measured" and b["status"] == "quiet_excerpt" and "metrics_from" not in b


def test_broken_report_or_symlink_never_replaces_source_results(project):
    path = project / "renders/v1/report.json"
    path.parent.mkdir(parents=True)
    path.write_text("{")
    assert diagnosis.diagnose(project, "v1", ["lead"])["render"] == {"status": "invalid"}
    path.unlink()
    path.symlink_to(project / "project.json")
    data = diagnosis.diagnose(project, "v1", ["lead"])
    assert data["render"] == {"status": "unverified"}
    assert data["sources"][0]["status"] == "measured"


@pytest.fixture()
def competition(project):
    arr = score(project)
    arr.update(bars=4, end={"bar": 4}, sections={"intro": [0, 1], "verse": [1, 2], "chorus": [2, 3], "end": [3, 4]})
    arr["sounds"] = {"bd": {"file": "kick.wav", "role": "kick"}, "sub": {"file": "bass.wav", "root_midi": 48}}
    arr["tracks"] = [
        dict(id="bd", bus="drums", sound="bd", parts=[{"hits": [[0, 0, 1], [1, 4, 1], [2, 0, 1]]}]),
        dict(id="sub", bus="bass", sound="sub", parts=[{"hits": [[0, 8, 1, 36], [1, 4, 1, 36], [2, 0, 1, 48]]}]),
        dict(id="voce", bus="voce", stem="voice.wav", parts=[{"from": 1, "to": 4, "offset_s": 1}]),
        dict(id="pad", bus="music", stem="pad.wav", parts=[{"from": 1, "to": 4}]),
    ]
    sf.write(project / "kick.wav", tone(60, 1)[:SR//4] * .2, SR)
    sf.write(project / "bass.wav", tone(120, 1)[:SR//4] * .3, SR)
    sf.write(project / "voice.wav", np.r_[tone(1500, 1), tone(1800, 6)] * .2, SR)
    sf.write(project / "pad.wav", np.r_[tone(1680), tone(1800), tone(1680)] * .2, SR)
    folder.write_new_version(project, arr)
    return project, arr


def test_section_pairs_require_simultaneous_matching_frequencies(competition):
    project, _ = competition
    result = diagnosis.diagnose(project, "v2")["context"]
    assert len(result["findings"]) == 2
    lows, voice = sorted(result["findings"], key=lambda item: item["goal"])
    assert lows["section"] == "verse" and lows["seconds"][0] == 2.5
    assert lows["band_hz"] == [35, 75] and lows["audition"]["target"] == "sub"
    assert lows["overlap_ms"] >= 190 and lows["competing_dbfs"] > lows["focus_dbfs"]
    assert voice["section"] == "chorus" and voice["bars"] == [2, 3]
    assert voice["band_hz"] == [1500, 2200] and voice["audition"]["target"] == "pad"
    assert voice["audition"]["processor"] == "eq" and "pitfall" in voice["audition"]
    assert voice["spectral_overlap"] > .99 and voice["focus_dbfs"] == pytest.approx(-17, abs=.2)
    assert all(pair["windows"] <= 8 for pair in result["pairs"])
    assert not result["limited"] and not result["partial_tracks"]
    json.dumps(result, allow_nan=False)


def test_scoped_pair_honours_protection_and_sidechain(competition, monkeypatch):
    project, arr = competition
    arr["meta"]["roccia_locks"] = {"voce": ["source"]}
    arr["sidechain"] = [{"from": ["bd"], "to": ["bass"], "db": -3}]
    folder.write_new_version(project, arr)
    monkeypatch.setattr(diagnosis, "_audition", lambda *args: pytest.fail("Protected pair"))
    lows, voice = sorted(diagnosis.diagnose(project, "v3")["context"]["findings"], key=lambda item: item["goal"])
    assert lows["holds"] == {"sub": "review_existing_sidechain"}
    assert voice["holds"] == {"voce": "locked"}
    assert not diagnosis.diagnose(project, "v3", ["voce"])["context"]["pairs"]


def test_context_level_pan_and_time_exclusions(competition):
    project, arr = competition
    bd, sub, voice, pad = arr["tracks"]
    sub["gain_db"] = -30
    voice["pan"], pad["pan"] = -1, 1
    folder.write_new_version(project, arr)
    assert not diagnosis.diagnose(project, "v3")["context"]["findings"]
    pad.update(pan=-1, mute=True)
    sub["mute"] = True
    folder.write_new_version(project, arr)
    assert not diagnosis.diagnose(project, "v4")["context"]["pairs"]


def test_compact_multisection_findings_are_standalone_processor_evidence(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, sounds={}, tracks=[],
               sections={f"s{i}": [i / 8, (i + 1) / 8] for i in range(6)})
    sr = 16000
    for i, tid in enumerate(["lead", "pad-a", "pad-b", "pad-c", "pad-d", "kick", "bass-a", "bass-b", "bass-c", "bass-d"]):
        x = .16 * np.sin(2 * np.pi * (1800 if i < 5 else 90) * np.arange(sr * 3 // 2) / sr)
        name = f"probe-{i}.wav"
        sf.write(tmp_path / name, x, sr)
        bus = "voce" if i == 0 else "music" if i < 5 else "drums" if i == 5 else "bass"
        arr["tracks"].append(dict(id=tid, stem=name, bus=bus, gain_db=-(i % 5), parts=[{"from": 0, "to": 1}]))
    arr["meta"]["roccia_locks"] = {"pad-d": ["inserts"]}
    folder.write_new_version(tmp_path, arr)
    monkeypatch.setattr(voice_plugins, "locate", lambda name: "/mock/plugin")
    monkeypatch.setattr(processor_advisor, "available", lambda name: True)
    server = build_server()

    async def compare():
        async def call(tool, **kw):
            return (await server.call_tool(tool, kw)).structured_content

        args = {"project_dir": str(tmp_path), "version": "v1"}
        full = await call("studio_diagnose", **args)
        small = await call("studio_diagnose", compact=True, **args)
        assert full["ok"] and small["ok"] and full["review"] == small["review"]
        rows = small["context"]["findings"]
        original = full["context"]["findings"]
        assert len(rows) == len(original) == 48
        assert len(json.dumps(small["context"])) < .85 * len(json.dumps(full["context"]))
        columns = small["context"]["held_mask_v1_columns"]
        assert sum("holds" in row for row in rows) == 6
        copies = 0
        for i, (row, expected) in enumerate(zip(rows, original, strict=True)):
            if expected.get("hold"):
                assert row["hold"] == expected["hold"]
                assert dict(zip(columns, row["held_mask_v1"], strict=True)).items() <= expected.items()
                assert masking.expand_held(row) == expected
            elif "text_from_v1" in row["audition"]:
                copies += 1
                trial = dict(row["audition"])
                j = trial.pop("text_from_v1")
                assert 0 <= j < i and "text_from_v1" not in rows[j]["audition"]
                trial.update({key: rows[j]["audition"][key] for key in ("reason", "pitfall", "scope")})
                assert dict(row, audition=trial) == expected
            else:
                assert row == expected
            actual = await call("studio_processors", evidence=row)
            assert actual["ok"] and actual == await call("studio_processors", evidence=expected)
            if expected.get("hold"):
                assert actual["hold"] and not actual["candidates"]
            else:
                assert actual["masking"] == expected and actual["track"] == expected["competing"]
        assert copies == 5  # Three free backing tracks and four bass tracks, two distinct descriptions.
        # Single source rows must still carry the channel count needed to reject mono widening.
        pad = next(s for s in small["sources"] if s["id"] == "pad-a")
        assert (await call("studio_processors", goal="width", evidence=pad))["hold"] == "no_stereo_side_signal"
        held = next(row for row in rows if row.get("hold"))
        for invalid in [dict(held, hold=""), dict(held, goal="kick_bass"), dict(held, held_mask_v1=[])]:
            assert not (await call("studio_processors", evidence=invalid))["ok"]

    asyncio.run(compare())


def test_processor_discovery_shared_only_within_one_diagnosis(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={})
    sr = 12000
    t = np.arange(sr * 4 // 5) / sr
    data = .12 * np.cos(2 * np.pi * 1800 * t) * np.where(t < .4, .1, 1)
    for i, tid in enumerate(("lead", "lead2", "lead3")):
        sf.write(tmp_path / f"{tid}.wav", data * (.8 ** i), sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="voce", parts=[{"from": 0, "to": 1}]))
    arr["meta"]["roccia_locks"] = {"lead3": ["inserts"]}
    folder.write_new_version(tmp_path, arr)
    probes, thresholds = [], []
    available = {"compressor"}
    chain = processor_advisor.inserts.chain

    def discover(name):
        probes.append(name)
        return name in available

    def validate(steps, bpm):
        if steps[0]["effect"] == "compressor":
            thresholds.append(steps[0]["params"]["threshold_db"])
        return chain(steps, bpm)

    monkeypatch.setattr(processor_advisor, "available", discover)
    monkeypatch.setattr(processor_advisor.inserts, "chain", validate)
    for compact in (False, True):
        probes.clear()
        thresholds.clear()
        a, b, locked = diagnosis.diagnose(tmp_path, "v1", compact=compact)["sources"]
        assert probes == ["ZL Compressor", "compressor"]
        assert thresholds == [round(row["sample_peak_dbfs"] - 8, 1) for row in (a, b)]
        assert thresholds[0] != thresholds[1] and a["audition"] == b["audition"]
        assert locked["hold"] == "locked" and "audition" not in locked
    available.clear()
    probes.clear()
    result = diagnosis.diagnose(tmp_path, "v1", compact=True)
    assert probes == ["ZL Compressor", "compressor", "vocal_level"]
    assert [r["hold"] for r in result["sources"]] == ["no_compatible_processor", "no_compatible_processor", "locked"]
    available.add("vocal_level")
    assert processor_advisor.advise(evidence=a)["candidates"][0]["label"] == "vocal_level"


def test_two_matching_names_keep_separate_diagnoses_and_locks(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={})
    sr = 12000
    t = np.arange(sr * 4 // 5) / sr
    for tid, hz, gain in (("takeA", 1800, np.where(t < .4, .1, 1)), ("takeB", 600, 1)):
        (tmp_path / tid).mkdir()
        stem = f"{tid}/take.wav"
        sf.write(tmp_path / stem, .12 * gain * np.cos(2 * np.pi * hz * t), sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, description="Voce", stem=stem, bus="voce", parts=[{"from": 0, "to": 1}]))
    arr["meta"]["roccia_locks"] = {"takeB": ["inserts"]}
    folder.write_new_version(tmp_path, arr)
    monkeypatch.setattr(processor_advisor, "available", {"compressor", "eq"}.__contains__)
    full = diagnosis.diagnose(tmp_path, "v1")
    brief = diagnosis.diagnose(tmp_path, "v1", compact=True)
    assert len(json.dumps(brief)) < len(json.dumps(full))
    a, b = brief["sources"]
    assert (a["id"], b["id"]) == ("takeA", "takeB")
    assert a["flags"] == ["vocal_level_range"] and b["flags"] == ["possible_resonance"]
    assert b["hold"] == "locked" and "audition" not in b
    assert {i["tracks"][0]: i["protected"] for i in brief["review"]["issues"]} == {"takeA": False, "takeB": True}
    defaults = brief.pop("measured_defaults")
    for row, original in zip(brief["sources"], full["sources"], strict=True):
        assert processor_advisor.advise(evidence=row) == processor_advisor.advise(evidence=original)
        row.update(defaults)
    assert brief == full

    arr["tracks"][1]["id"] = "takeA"
    folder.write_new_version(tmp_path, arr)
    for compact in (False, True):
        with pytest.raises(RocciaError, match="unique"):
            diagnosis.diagnose(tmp_path, "v2", compact=compact)


def test_pair_recheck_refreshes_evidence_without_building_unused_reports(tmp_path, monkeypatch):
    from roccia_music.studio import arrangement_review, mix_review, processor_trials, producer_tools

    root = tmp_path.resolve()
    (root / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={}, sections={"a": [0, .4]})
    signal = .12 * np.cos(2 * np.pi * 1800 * np.arange(12800) / 16000)
    for tid in ("lead", "keys", "pad"):
        sf.write(root / f"{tid}.wav", signal, 16000, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, description="Voce", stem=f"{tid}.wav",
                                  bus="voce" if tid == "lead" else "music", parts=[{"from": 0, "to": 1}]))
    arr["meta"]["roccia_locks"] = {"keys": ["inserts"]}
    folder.write_new_version(root, arr)
    monkeypatch.setattr(processor_advisor, "available", {"eq", "compressor", "vocal_level"}.__contains__)
    brief = diagnosis.diagnose(root, "v1", compact=True)
    rows = {r["competing"]: r for r in brief["context"]["findings"]}
    assert rows["keys"]["holds"] == {"keys": "locked"}
    assert rows["pad"]["audition"]["target"] == "pad"

    def unused(*args, **kwargs):
        pytest.fail("Pair validation should stop before report generation")

    def stop_before_audio(*args):
        raise RuntimeError("Validated pair")

    monkeypatch.setattr(diagnosis, "_report", unused)
    monkeypatch.setattr(arrangement_review, "review", unused)
    monkeypatch.setattr(mix_review, "summarize", unused)
    monkeypatch.setattr(producer_tools, "_window", stop_before_audio)

    def check(row):
        processor_trials._checked_pair(root, "v1", arr, row["competing"], row, None, None)

    with pytest.raises(RuntimeError, match="Validated pair"):
        check(rows["pad"])
    with pytest.raises(RocciaError, match="Pair changed or on hold"):
        check(dict(rows["pad"], competing_dbfs=-46))
    # Even if the caller omits all protection fields, the saved lock must be checked.
    with pytest.raises(RocciaError, match="Pair changed or on hold"):
        check({k: v for k, v in rows["keys"].items() if k not in ("hold", "holds", "protected")})
    arr["meta"]["roccia_locks"]["pad"] = ["inserts"]
    with pytest.raises(RocciaError, match="Recheck the saved pair and version"):
        check(rows["pad"])


def test_same_mcp_server_refreshes_processor_paths_and_monitor_state(tmp_path, monkeypatch):
    from roccia_music.core import plugins

    # Empty markers only. Never search system folders or instantiate a plugin.
    present, local = tmp_path / "present", tmp_path / "local"
    monkeypatch.setenv("ROCCIA_MUSIC_HOME", str(local))
    monkeypatch.setattr(plugins, "vst3_dirs", lambda: [])
    monkeypatch.setattr(plugins, "load", lambda *a, **kw: pytest.fail("No plugin loading during diagnosis"))
    native = ["ZL Compressor", voice_plugins.ZL]
    for name in native:
        (present / "voice-vst3" / f"{name}.vst3").mkdir(parents=True)

    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={})
    sr = 12000
    t = np.arange(sr * 4 // 5) / sr
    for tid, hz, gain in [("lead", 1800, np.where(t < .4, .1, 1)), ("lead2", 600, 1)]:
        sf.write(tmp_path / f"{tid}.wav", .12 * gain * np.cos(2 * np.pi * hz * t), sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="voce", parts=[{"from": 0, "to": 1}]))
    folder.write_new_version(tmp_path, arr)
    arr["meta"]["roccia_monitor"] = {"auto": True}
    folder.write_new_version(tmp_path, arr)
    server = build_server()

    async def compare():
        async def check(home, version, compact):
            monkeypatch.setenv("ROCCIA_MUSIC_HOME", str(home))
            args = dict(project_dir=str(tmp_path), version=version, compact=compact)
            report = (await server.call_tool("studio_diagnose", args)).structured_content
            assert report["ok"]
            for row in report["sources"]:
                if row["status"] == "measured":
                    row.update(report.get("measured_defaults", {}))
            return report["sources"]

        fallback = await check(local, "v1", True)
        assert [r["audition"]["processor"] for r in fallback] == ["compressor", "eq"]
        preferred = await check(present, "v1", False)
        assert [r["audition"]["processor"] for r in preferred] == native
        with monkeypatch.context() as guarded_env:
            guarded_env.setattr(processor_advisor, "available", lambda _: pytest.fail("Auto must skip discovery"))
            guarded = await check(present, "v2", True)
        assert len(guarded) == 2 and all(r["hold"] == "auto" and "audition" not in r for r in guarded)
        assert await check(present, "v1", True) == preferred
        assert await check(local, "v1", False) == fallback
        for row, name in zip(preferred, ("compressor", "eq"), strict=True):
            advice = (await server.call_tool("studio_processors", dict(evidence=row, compact=True))).structured_content
            assert advice["ok"] and advice["candidates"][0]["label"] == name
        # A change in the same directory must also invalidate a previous negative result.
        (local / "voice-vst3" / f"{voice_plugins.ZL}.vst3").mkdir(parents=True)
        assert await check(local, "v1", True) == [fallback[0], preferred[1]]

    asyncio.run(compare())


def test_vocal_processor_evidence_can_omit_only_the_advice(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, sounds={}, tracks=[])
    sr = 16000
    t = np.arange(sr * 4 // 5) / sr
    for tid, hz, gain in [("resonance", 600, 1), ("dynamics", 1800, np.where(t < .4, .1, 1))]:
        sf.write(tmp_path / f"{tid}.wav", .12 * gain * np.cos(2 * np.pi * hz * t), sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="voce", parts=[{"from": 0, "to": 1}]))
    folder.write_new_version(tmp_path, arr)
    monkeypatch.setattr(processor_advisor, "available", {"eq", "compressor", "vocal_level"}.__contains__)
    report = diagnosis.diagnose(tmp_path, "v1", compact=True)
    assert len(report["sources"]) == 2
    for row in report["sources"]:
        evidence = {k: v for k, v in row.items() if k != "audition"}
        assert len(json.dumps(evidence)) < len(json.dumps(row))
        advice = processor_advisor.advise(evidence=evidence, compact=True)
        assert advice["goal"] == row["id"] and advice["candidates"]
        assert advice == processor_advisor.advise(evidence=row, compact=True)
        for guard in (dict(hold="locked"), dict(partial=True), dict(sample_peak_dbfs=1)):
            blocked = processor_advisor.advise(evidence={**evidence, **guard}, compact=True)
            assert blocked["hold"] and not blocked["candidates"]


def test_partial_pair_review_follows_the_selected_version(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, sounds={}, tracks=[], sections={"a": [0, .2]})
    sr = 16000
    data = .12 * np.cos(2 * np.pi * 1800 * np.arange(sr * 4 // 5) / sr)
    for tid, bus in (("lead", "voce"), ("pad", "music")):
        sf.write(tmp_path / f"{tid}.wav", data, sr)
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus=bus, parts=[{"from": 0, "to": 1}]))
    folder.write_new_version(tmp_path, arr)
    arr["sections"]["b"] = [.2, .4]
    folder.write_new_version(tmp_path, arr)
    arr["meta"]["roccia_locks"] = {"lead": ["inserts"]}
    folder.write_new_version(tmp_path, arr)
    read = masking._audio

    def incomplete(path, track, clips, start, duration):
        if track["id"] == "pad" and start >= .4:
            raise OSError("Unreadable second window")
        return read(path, track, clips, start, duration)

    monkeypatch.setattr(masking, "_audio", incomplete)
    monkeypatch.setattr(processor_advisor, "available", lambda name: name == "eq")
    for version, compact in (("v1", True), ("v2", True), ("v2", False), ("v3", True), ("v1", True)):
        report = diagnosis.diagnose(tmp_path, version, compact=compact)
        finding, = report["context"]["findings"]
        issue, = report["review"]["issues"]
        assert issue["code"] == "voice_backing" and issue["section"] == finding["section"] == "a"
        evidence = {k: v for k, v in finding.items() if k != "audition"}
        proposal = processor_advisor.advise(evidence=evidence, compact=compact)
        if version == "v1":
            assert not issue["protected"] and not issue["holds"] and proposal["candidates"]
        else:
            assert finding["partial"] and proposal["hold"] and not proposal["candidates"]
            assert issue["protected"] and issue["holds"]["pad"] == "Verifica prima la sorgente"
            assert issue["holds"]["lead"] == ("Controlli bloccati" if version == "v3" else "Verifica prima la sorgente")
            assert finding.get("holds", {}) == ({"lead": "locked"} if version == "v3" else {})


def test_combined_compact_flow_preserves_partial_pairs_and_unavailable_processors(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, sounds={}, tracks=[],
               sections={f"s{i}": [i / 8, (i + 1) / 8] for i in range(3)})
    sr = 16000
    data = .16 * np.sin(2 * np.pi * 1800 * np.arange(sr * 3 // 4) / sr)
    for i, tid in enumerate(["lead", "pad-a", "pad-b", "pad-c", "pad-d", "missing"]):
        if tid != "missing":
            sf.write(tmp_path / f"{tid}.wav", data, sr)
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="music" if i else "voce",
                                  gain_db=-i, parts=[{"from": 0, "to": 1}]))
    arr["meta"]["roccia_locks"] = {"pad-c": ["inserts"]}
    folder.write_new_version(tmp_path, arr)
    read = masking._audio

    def incomplete(path, track, clips, start, duration):
        if track["id"] == "pad-b" and start >= .25:
            raise OSError("Unreadable second window")
        return read(path, track, clips, start, duration)

    monkeypatch.setattr(masking, "_audio", incomplete)
    available = {"eq"}
    monkeypatch.setattr(processor_advisor, "available", available.__contains__)
    server = build_server()

    async def compare():
        async def call(tool, **kw):
            result = (await server.call_tool(tool, kw)).structured_content
            assert result["ok"]
            return result

        args = dict(project_dir=str(tmp_path), version="v1")
        full = await call("studio_diagnose", **args)
        brief = await call("studio_diagnose", compact=True, **args)
        assert brief["review"] == full["review"] and brief["review"]["coverage"]["limited"]
        assert brief["context"]["partial_tracks"] == ["lead", "pad-b"]
        missing = next(s for s in brief["sources"] if s["id"] == "missing")
        assert (await call("studio_processors", compact=True, evidence=missing))["hold"] == "check_source_first"
        original, compact = full["context"]["findings"], brief["context"]["findings"]
        assert len(original) == len(compact) == 10
        partial, = [r for r in original if r.get("partial")]
        assert partial["competing"] == "pad-b" and partial["section"] == "s0"
        assert partial["hold"] and "audition" not in partial
        assert any(r.get("partial") and "held_mask_v1" in r for r in compact)
        assert {r["competing"] for r in original if not r.get("hold")} == {"pad-a", "pad-d"}
        assert all(r["holds"]["pad-c"] == "locked" for r in original if r["competing"] == "pad-c")

        for enabled in (True, False):
            if not enabled:
                available.clear()
            for entry, short in zip(original, compact, strict=True):
                expected = await call("studio_processors", evidence=entry)
                result = await call("studio_processors", compact=True, evidence=short)
                evidence = {k: v for k, v in short.items() if k != "audition"}
                lean = await call("studio_processors", compact=True, evidence=evidence)
                if "masking" in result:
                    assert lean["masking"] == evidence
                    assert len(json.dumps(lean)) < len(json.dumps(result))
                    assert lean == dict(result, masking=evidence)
                else:
                    assert lean == result
                if entry.get("hold") or not enabled:
                    assert result["hold"] and not result["candidates"] and not result["recommendations"]
                else:
                    assert [c["label"] for c in result["candidates"]] == ["eq"]
                for row, candidate in zip(result["recommendations"], result["candidates"], strict=True):
                    assert "steps" not in row and row["processor"] == candidate["label"]
                    row["steps"] = candidate["steps"]
                assert result == expected

    asyncio.run(compare())


@pytest.mark.parametrize("tracks,hz,min_bars", [
    ((("lead", "voce"), ("pad", "music")), 1800, .1),
    ((("kick", "drums"), ("bass", "bass")), 60, .05),
])
def test_masking_counts_distinct_usable_windows_and_keeps_section_names(tmp_path, monkeypatch, tracks, hz, min_bars):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={})
    sr = 12000
    data = .12 * np.cos(2 * np.pi * hz * np.arange(sr * 3 // 5) / sr)
    for tid, bus in tracks:
        sf.write(tmp_path / f"{tid}.wav", data, sr)
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus=bus, parts=[{"from": 0, "to": 1}]))
    read, calls = masking._audio, []

    def counted(path, track, clips, start, duration):
        calls.append((track["id"], start, duration))
        return read(path, track, clips, start, duration)

    monkeypatch.setattr(masking, "_audio", counted)
    monkeypatch.setattr(processor_advisor, "available", lambda name: name == "eq")

    def check(sections, windows, limited):
        calls.clear()
        arr["sections"] = sections
        version, _ = folder.write_new_version(tmp_path, arr)
        result = diagnosis.diagnose(tmp_path, version, compact=True)
        pair, = result["context"]["pairs"]
        coverage = result["review"]["coverage"]
        assert coverage["windows"] == pair["windows"] == windows
        assert coverage["limited"] is limited and not result["context"]["partial_tracks"]
        assert len(calls) == 2 * windows
        return result["context"]["findings"]

    rows = check({"a": [0, .2], "alias": [0, .2], "shift": [.1, .3]}, 2, False)
    assert {row["section"] for row in rows} == {"a", "alias", "shift"}
    assert sum("audition" in row for row in rows) == 1
    assert all(row["overlap_ms"] == 400 for row in rows)
    assert not check({"tiny": [0, .04], "short": [.1, .1 + min_bars - .01]}, 0, True)
    valid, = check({"tiny": [0, .04], "valid": [.1, .1 + min_bars]}, 1, True)
    assert valid["section"] == "valid" and valid["audition"]["processor"] == "eq"


@pytest.mark.parametrize("target,gain,cut", [("pad", .8, -1), ("pad", 1.6, -1.5), ("cori", 1., None)])
def test_overlapping_sections_preserve_one_treatment_per_target(tmp_path, monkeypatch, target, gain, cut):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={}, sections={"a": [0, .2]})
    sr = 12000
    t = np.arange(sr * 4 // 5) / sr
    tone = .12 * np.cos(2 * np.pi * 1800 * t)
    backing = tone * gain if target == "pad" else tone * np.where(t < .4, 1, .1)
    for tid, data in (("lead", tone), (target, backing)):
        sf.write(tmp_path / f"{tid}.wav", data, sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="music" if tid == "pad" else "voce",
                                  parts=[{"from": 0, "to": 1}]))
    monkeypatch.setattr(processor_advisor, "available", {"eq", "compressor"}.__contains__)
    baseline = None
    for count in (1, 6):
        if count == 6:
            arr["sections"].update(b=[0, .2], c=[.05, .25], d=[.1, .3], e=[0, .15], f=[0, .19])
        version, _ = folder.write_new_version(tmp_path, arr)
        for compact in (False, True):
            report = diagnosis.diagnose(tmp_path, version, compact=compact)
            rows = report["context"]["findings"]
            assert len(rows) == count
            blocked = count - int(cut is not None)
            assert sum("held_mask_v1" in r for r in rows) == (blocked if compact and blocked >= 5 else 0)
            issue, = [r for r in report["review"]["issues"] if r["code"] == "voice_backing"]
            proposals = [processor_advisor.advise(evidence=r, compact=compact) for r in rows]
            free = [p for p in proposals if p["candidates"]]
            if cut is None:
                assert report["sources"][1]["audition"]["processor"] == "compressor"
                assert all(r["hold"] == "compare_first_audition_before_stacking" for r in rows)
                assert not free and issue["protected"] and set(issue["holds"]) == {target}
            else:
                proposal, = free
                assert not issue["protected"] and proposal["apply_bars"] == [0, .2]
                candidate, = proposal["candidates"]
                assert candidate["steps"][0]["params"]["db"] == cut
            current = (issue, [p["candidates"] for p in free])
            if baseline is None:
                baseline = current
            assert current == baseline


@pytest.mark.parametrize("layer_gain", [1., .65])
def test_review_distinguishes_held_and_available_targets_after_role_change(tmp_path, monkeypatch, layer_gain):
    (tmp_path / "project.json").write_text("{}")
    arr = folder.empty_arrangement("Probe", 120)
    arr.update(bars=1, end={"bar": 1}, tracks=[], sounds={}, sections={"a": [0, .2], "b": [.1, .3], "c": [.05, .25]})
    sr = 12000
    t = np.arange(sr * 4 // 5) / sr
    tone = .12 * np.cos(2 * np.pi * 1800 * t)
    for tid, gain in (("lead", 1.), ("layer", layer_gain * np.where(t < .4, 1., .1)), ("keys", .8)):
        sf.write(tmp_path / f"{tid}.wav", tone * gain, sr, subtype="FLOAT")
        arr["tracks"].append(dict(id=tid, stem=f"{tid}.wav", bus="voce" if tid == "lead" else "music",
                                  parts=[{"from": 0, "to": 1}]))
    available = {"eq", "compressor"}
    monkeypatch.setattr(processor_advisor, "available", available.__contains__)
    layer = arr["tracks"][1]

    def check(tracks=None):
        version, _ = folder.write_new_version(tmp_path, arr)
        full = diagnosis.diagnose(tmp_path, version, tracks)
        brief = diagnosis.diagnose(tmp_path, version, tracks, compact=True)
        assert full["review"] == brief["review"]
        issues = brief["review"]["issues"]
        assert len(issues) <= 3
        pairs = [i for i in issues if i["code"] == "voice_backing"]
        for result in (full, brief):
            eligible = [r["competing"] for r in result["context"]["findings"] if r.get("audition")]
            assert eligible == (["keys"] if "eq" in available else [])
            if "eq" not in available:
                assert pairs[0]["holds"] == {"keys": "Nessun processore compatibile"}
        return [(i["tracks"][1], i["protected"]) for i in pairs]

    layer.update(bus="voce", role="backing")
    expected = [("layer", True), ("keys", False)]
    if layer_gain < .8:
        expected.reverse()
    assert check() == expected
    layer.update(role="vocal_double")
    assert check() == expected
    assert check(["lead", "keys"]) == [("keys", False)]
    layer.update(mute=True)
    assert check() == [("keys", False)]
    available.remove("eq")
    assert check() == [("keys", True)]


def test_repeated_context_capped_and_one_audition_per_target(competition):
    project, arr = competition
    arr["sections"] = {f"part-{i}": [i / 4, (i + 1) / 4] for i in range(16)}
    sf.write(project / "pad.wav", tone(1800, 6) * .2, SR)
    voice, pad = arr["tracks"][2:]
    arr["tracks"] = [voice, pad, *[dict(pad, id=f"pad-{i}", gain_db=-30) for i in range(5)]]
    folder.write_new_version(project, arr)
    result = diagnosis.diagnose(project, "v3")["context"]
    assert result["limited"] and len(result["sections"]) == 6 and len(result["pairs"]) == 4
    assert result["sections"][0]["name"] == "part-0" and result["sections"][-1]["name"] == "part-15"
    # Parallel copies block all auditions, even when only some pairs fit.
    assert result["findings"] and all("audition" not in item for item in result["findings"])
    folder.write_new_version(project, dict(arr, tracks=[voice, pad]))
    findings = diagnosis.diagnose(project, "v4")["context"]["findings"]
    assert len(findings) > 1 and sum("audition" in item for item in findings) == 1


def test_long_section_centred_excerpt_and_pathological_placements(competition):
    project, arr = competition
    arr["sections"] = {"all": [0, 4]}
    arr["tracks"] = arr["tracks"][2:]
    arr["tracks"][1]["parts"][0].update({"from": 1, "to": 4})
    # Co-written from 2 to 8 s, but the shared tone is confined to the middle.
    sf.write(project / "pad.wav", np.r_[tone(1680), tone(1800, 1), tone(1680, 3)] * .2, SR)
    folder.write_new_version(project, arr)
    result = diagnosis.diagnose(project, "v3")["context"]
    assert result["pairs"][0]["windows"] == 3
    assert result["findings"][0]["seconds"] == [4., 5.]
    arr["tracks"][1]["parts"][0].update(length_bars=1e-8)
    folder.write_new_version(project, arr)
    result = diagnosis.diagnose(project, "v4")["context"]
    assert result["partial_tracks"] and result["pairs"][0]["partial"] and not result["findings"]


def test_time_gating_within_frame(competition):
    project, arr = competition
    a = np.arange(SR) % (SR // 10) < SR // 20
    sf.write(project / "kick.wav", tone(60, 1) * a * .2, SR)
    sf.write(project / "bass.wav", tone(60, 1) * ~a * .2, SR)
    arr["tracks"] = arr["tracks"][:2]
    for track in arr["tracks"]:
        track["parts"] = [{"hits": [[0, 0, 1]]}]
    folder.write_new_version(project, arr)
    result = diagnosis.diagnose(project, "v3")["context"]
    assert result["pairs"][0]["windows"] == 1
    assert not result["findings"]


def test_bus_compression_suspends_more_vocal_processing(project, monkeypatch):
    arr = score(project)
    arr.update(buses={"voce": {"compressor": {"ratio": 2}}})
    folder.write_new_version(project, arr)
    monkeypatch.setattr(diagnosis, "_audition", lambda *args: pytest.fail("Check bus first"))
    row, = diagnosis.diagnose(project, "v2", ["lead"])["sources"]
    assert row["hold"] == "review_existing_processing"


def test_unplayed_tail_and_muted_notes_do_not_trigger_source_warnings(project):
    arr = score(project)
    phase = arr["tracks"][1]
    phase.update(max_s=.125)
    # Large antiphase tail, never played. The onset itself is clean.
    head = tone() * .2
    tail = tone()
    tail[:SR // 8] = head[:SR // 8]
    right = -tail
    right[:SR // 8] = head[:SR // 8]
    sf.write(project / "phase.wav", np.column_stack([tail, right]), SR, subtype="FLOAT")
    folder.write_new_version(project, arr)
    row, = diagnosis.diagnose(project, "v2", ["phase"])["sources"]
    assert row["duration_s"] == .125
    assert row["correlation"] == pytest.approx(1) and not row["flags"]
    phase["parts"][0]["hits"][0][2] = 0
    folder.write_new_version(project, arr)
    row, = diagnosis.diagnose(project, "v3", ["phase"])["sources"]
    assert row["status"] == "unavailable" and not row.get("flags")


def test_diagnose_respects_pitch_choke_and_song_end(project):
    arr = score(project)
    arr["sounds"]["phase"]["root_midi"] = 48
    arr["tracks"][1].update(choke=True, parts=[{"hits": [[0, 0, 1, 60], [0, 1, 1, 48]]}])
    arr["end"] = {"bar": .125, "tail_s": 0}
    folder.write_new_version(project, arr)
    row, = diagnosis.diagnose(project, "v2", ["phase"])["sources"]
    assert row["duration_s"] == .25  # a 125 ms hit one octave up reads 250 ms
    assert row["location"]["seconds"] == [0, .125]
