"""Exercise the same insertion validator used by studio_audition without processing audio."""
import asyncio
import json

import pytest

from roccia_music.core import plugins
from roccia_music.core.errors import RocciaError
from roccia_music.engine import inserts, voice_plugins
from roccia_music.fx import vocal
from roccia_music.fx.inserts import CONTROLS, VST
from roccia_music.server import MCPServer, _Registrar
from roccia_music.studio import processor_advisor as advisor
from roccia_music.studio import processor_trials


@pytest.fixture(autouse=True)
def discovered(monkeypatch):
    monkeypatch.setattr(plugins, "find", lambda name: "/private/path")
    monkeypatch.setattr(voice_plugins, "locate", lambda name: "/private/path")
    monkeypatch.setattr(plugins, "load", lambda *args: pytest.fail("No plugin instances in the advisor"))


def test_catalog_matches_engine_and_exposes_bounds():
    inventory = advisor.advise()
    assert inventory["rendered"] is False
    assert inventory["hold"] == "no_clear_need" and not inventory["candidates"]
    native = set(VST) | set(voice_plugins.PARAMS)
    internal = set(CONTROLS) | set(vocal.PROCESSORS)
    assert set(inventory["native"]) == native and all(inventory["native"].values())
    assert set(inventory["internal"]) == internal
    for name in native | internal:
        info = advisor.describe(name)
        assert info["available"] and info["native"] == (name in native)
        assert info["use"] and info["pitfall"] and (info["controls"] or name == "RNNoise")
        assert "/private/" not in json.dumps(info, allow_nan=False)
    assert advisor.describe("ZL Equalizer 2")["controls"]["bands"]["fields"]["q"]["max"] == 16
    assert "Chromatic" in advisor.describe("Quackapella")["controls"]["scale"]["choices"]
    assert not advisor.available("../../custom.vst3")
    with pytest.raises(RocciaError):
        advisor.describe("../../custom.vst3")


def test_every_processor_has_a_validated_one_step_trial():
    seen = set()
    for goal in advisor.GOALS:
        role = {"kick_bass": "bass", "voice_backing": "backing"}.get(goal, "vocal")
        roles = ["pad", "track", "vocal", "drums"] if goal == "space" else [role]
        for role in roles:
            stats = dict(resonance_hz=658, semitones=-7, flags=["possible_masking"], overlap_ms=180,
                         focus_dbfs=-18, competing_dbfs=-15, band_hz=[35, 75] if role == "bass" else [1500, 2200])
            result = advisor.recommend(goal, role=role, evidence=stats, bpm=100)
            if goal == "auto":
                assert result["hold"] == "no_clear_need"
                continue
            assert not result["hold"] and not result["rendered"]
            assert 1 <= len(result["candidates"]) <= 3
            for suggestion, trial in zip(result["recommendations"], result["candidates"], strict=True):
                assert set(trial) == {"label", "steps"} and trial["label"] == suggestion["processor"]
                assert suggestion["reason"] and suggestion["pitfall"] and len(trial["steps"]) == 1
                assert inserts.chain(trial["steps"], bpm=100) is None
                seen.add(suggestion["processor"])
    assert seen == set(VST) | set(voice_plugins.PARAMS) | set(CONTROLS) | set(vocal.PROCESSORS)


@pytest.mark.parametrize(("goal", "role", "fallback"), [
    ("warmth", "bass", "saturate"), ("space", "vocal", "reverb"), ("double", "vocal", "vocal_double"),
    ("dynamics", "vocal", "compressor"), ("sibilance", "vocal", "deess"), ("noise", "vocal", "gate"),
    ("pitch", "vocal", "pitch_correct"), ("texture", "guitar", "bitcrush"), ("delay", "keys", "delay"),
])
def test_unavailable_processors_never_enter_a_candidate(monkeypatch, goal, role, fallback):
    monkeypatch.setattr(plugins, "find", lambda name: None)
    monkeypatch.setattr(voice_plugins, "locate", lambda name: None)
    result = advisor.recommend(goal, role=role)
    assert result["candidates"][0]["label"] == fallback
    assert all(not row["native"] for row in result["recommendations"])


@pytest.mark.parametrize("kwargs", [
    {}, {"protected": True, "goal": "space"}, {"role": "vocal_fx", "goal": "texture"},
    {"evidence": {"hold": "auto"}}, {"evidence": {"status": "quiet_excerpt"}}, {"evidence": {"rack": {"locked": ["gain"]}}},
    {"evidence": {"edited_take": True}}, {"evidence": {"baked_forma": {"ref": "take.wav"}}},
    {"evidence": {"locks": ["notes"]}}, {"evidence": {"inserts": [{"effect": "gain"}]}},
    {"evidence": {"flags": ["vocal_level_range", "possible_clipping"]}}, {"evidence": {"sample_peak_dbfs": .3}},
    {"evidence": {"monitor": {"auto": True}}}, {"evidence": {"holds": {"lead": "printed"}}},
    {"goal": "width", "evidence": {"channels": 1}}, {"role": "vocal", "evidence": {"role": "vocal_double"}},
    {"goal": "width", "role": "bass"}, {"goal": "pitch", "role": "master"},
    {"goal": "transpose"}, {"goal": "kick_bass", "role": "bass"}, {"goal": "resonance"},
])
def test_holds_do_not_probe_native_processors(monkeypatch, kwargs):
    monkeypatch.setattr(advisor, "available", lambda name: pytest.fail("No discovery needed"))
    if "evidence" in kwargs:
        kwargs.setdefault("goal", "dynamics")
    result = advisor.recommend(**kwargs)
    assert result["hold"] and not result["recommendations"] and not result["candidates"]


def test_role_tempo_and_measured_evidence_change_ranking():
    def first(goal, **kwargs):
        return advisor.recommend(goal, **kwargs)["candidates"][0]

    assert first("space", role="vocal")["label"] == "DragonflyPlateReverb"
    assert first("space", role="pad")["label"] == "DragonflyHallReverb"
    assert first("space", role="drums")["label"] == "DragonflyEarlyReflections"
    assert [c["label"] for c in advisor.recommend("width", role="master")["candidates"]] == ["widen"]
    assert first("delay", bpm=12)["label"] == "delay"  # ChowMatrix would exceed 1500 ms
    assert advisor.recommend("delay", bpm=2)["hold"] == "no_compatible_processor"
    dynamics = first("auto", evidence=dict(flags=["vocal_level_range"], sample_peak_dbfs=-17))
    assert dynamics["label"] == "ZL Compressor"
    assert dynamics["steps"][0]["params"]["threshold_db"] == -25
    resonance = first("auto", evidence=dict(flags=["possible_resonance"], resonance_hz=1250))
    assert resonance["steps"][0]["params"]["bands"][0]["hz"] == 1250


def test_masking_only_targets_the_competitor_with_sufficient_overlap():
    evidence = dict(goal="kick_bass", band_hz=[35, 75], focus_dbfs=-19, competing_dbfs=-15, overlap_ms=90,
                    flags=["possible_masking"])
    for role, extra in [("kick", {}), ("bass", {"overlap_ms": 10}), ("bass", {"band_hz": [75, 35]}),
                        ("bass", {"competing_dbfs": -40}), ("bass", {"focus_dbfs": float("nan")})]:
        assert advisor.recommend(role=role, evidence={**evidence, **extra})["hold"] == "check_pair_in_context"
    result = advisor.advise(role="bass", evidence=dict(evidence, bars=[1.5, 2]))
    assert result["apply_bars"] == [1.5, 2] and "source_seconds" not in result
    static, dynamic = result["candidates"]
    band = static["steps"][0]["params"]
    assert 35 < band["hz"] < 75 and -2 < band["db"] < 0
    assert dynamic["steps"][0]["params"]["bands"][0]["target_db"] == band["db"]


@pytest.mark.parametrize("kwargs", [
    {"goal": "anything"}, {"role": []}, {"limit": 4}, {"bpm": float("nan")}, {"protected": "false"},
    {"evidence": [1]}, {"evidence": {"flags": ["low_correlation", {}]}},
])
def test_invalid_requests(kwargs):
    with pytest.raises(RocciaError):
        advisor.recommend(**kwargs)


@pytest.mark.parametrize("native", [True, False])
def test_compact_advice_round_trips_every_goal_without_audio(monkeypatch, native):
    if not native:
        monkeypatch.setattr(plugins, "find", lambda name: None)
        monkeypatch.setattr(voice_plugins, "locate", lambda name: None)
    for goal in advisor.GOALS:
        role = {"kick_bass": "bass", "voice_backing": "backing"}.get(goal, "vocal")
        evidence = dict(resonance_hz=658, semitones=-7, flags=["possible_masking"], overlap_ms=180,
                        focus_dbfs=-18, competing_dbfs=-15, band_hz=[35, 75] if role == "bass" else [1500, 2200])
        if role != "vocal":
            evidence.update(goal=goal, focus="lead" if role == "backing" else "kick", competing=role,
                            bars=[.1, .2], seconds=[.2, .4], spectral_overlap=.8)
        args = dict(goal=goal, role=role, evidence=evidence, bpm=100)
        full = advisor.advise(**args)
        small = advisor.advise(**args, compact=True)
        assert small["candidates"] == full["candidates"]
        if small["candidates"]:
            assert len(json.dumps(small)) < len(json.dumps(full))
        for row, candidate in zip(small["recommendations"], small["candidates"], strict=True):
            assert row["processor"] == candidate["label"] and "steps" not in row
            row["steps"] = candidate["steps"]
        assert json.dumps(small) == json.dumps(full)


def test_compact_candidates_pass_audition_input_checks(monkeypatch):
    server = MCPServer(name="processor-tests")
    advisor.register(_Registrar(server))
    args = dict(goal="dynamics", role="vocal", compact=True)
    result = asyncio.run(server.call_tool("studio_processors", args)).structured_content
    assert result["ok"] and len(result["candidates"]) == 3
    assert all("steps" not in item for item in result["recommendations"])
    arr = {"tracks": [{"id": "lead", "parts": [{"from": 0, "to": 1}]}]}
    state = dict(tracks=[dict(locks=[], rack={})], auto_incorporated=False, monitor={}, baked_tracks=[])
    monkeypatch.setattr(processor_trials, "_project", lambda _: None)
    monkeypatch.setattr(processor_trials.mix_review, "snapshot", lambda *_: (arr, "mock"))
    monkeypatch.setattr(processor_trials, "handoff", lambda *_: state)

    class InputsAccepted(Exception):
        pass

    def stop_before_audio(job):
        assert job == "studio_audition"
        raise InputsAccepted

    monkeypatch.setattr(processor_trials, "heavy_job", stop_before_audio)
    for candidate in result["candidates"]:
        assert inserts.chain(candidate["steps"], bpm=120) is None
    with pytest.raises(InputsAccepted):
        processor_trials.audition("mock", "v1", "lead", result["candidates"])


def test_registered_tool():
    server = MCPServer(name="processor-tests")
    advisor.register(_Registrar(server))

    def call(**kwargs):
        return asyncio.run(server.call_tool("studio_processors", kwargs)).structured_content

    assert call()["hold"] == "no_clear_need"
    assert call(name="DeBess")["detail"]["available"]
    assert call(name="DeBess", compact=True) == call(name="DeBess")
    assert call(protected=True, compact=True) == call(protected=True)
    assert call(goal="dynamics", role="vocal", limit=1)["candidates"][0]["label"] == "ZL Compressor"
    assert not call(name="/private/path")["ok"]


@pytest.mark.parametrize("evidence", [
    {"monitor": {"incorporato": True}}, {"production": {"monitor_reference_db": 0}}, {"sidechain": [{"to": ["bass"]}]},
    {"correlation": -.8}, {"mono_vs_stereo_db": -6}, {"true_peak_db": float("nan")}, {"partial": True},
])
def test_hold_unsafe_inspection_fields_without_discovery(evidence, monkeypatch):
    monkeypatch.setattr(advisor, "available", lambda name: pytest.fail("No discovery for a held source"))
    assert advisor.recommend("dynamics", evidence=evidence)["hold"]


@pytest.mark.parametrize("goal", ["auto", "dynamics", "resonance", "sibilance"])
def test_inconsistent_vocal_measurements_stop_before_processor_selection(goal, monkeypatch):
    monkeypatch.setattr(advisor, "available", lambda name: pytest.fail("Recheck this source first"))
    dynamic = dict(id="lead", status="measured", flags=["vocal_level_range"], sample_peak_dbfs=-18)
    peak = dict(id="lead", status="measured", flags=["possible_resonance"], resonance_hz=600)
    for row in (dynamic, dict(dynamic, active_spread_db=0), dict(dynamic, active_spread_db=12),
                dict(dynamic, active_spread_db=None), peak, dict(peak, resonance_db=-2), dict(peak, resonance_db=True),
                dict(id="lead", status="measured", flags=["possible_resonance"], resonance_db=8)):
        result = advisor.advise(goal, role="vocal", evidence=row, compact=True)
        assert result["hold"] == "check_source_first" and not result["candidates"]
    held = advisor.advise(goal, role="vocal", evidence=dict(dynamic, partial=True))
    assert held["hold"] == "protected_or_already_processed"


def test_vocal_measurements_respect_rounding_and_manual_requests(monkeypatch):
    monkeypatch.setattr(advisor, "available", {"eq", "compressor", "deess"}.__contains__)
    dynamic = dict(id="lead", status="measured", flags=["vocal_level_range"], active_spread_db=12.1)
    # Resonance is rounded after thresholding. A measured 6.0 dB is possible.
    peak = dict(id="lead", status="measured", flags=["possible_resonance"], resonance_hz=600, resonance_db=6.)
    for row, name in ((dynamic, "compressor"), (peak, "eq"), (dict(flags=["vocal_level_range"]), "compressor")):
        assert advisor.advise(evidence=row)["candidates"][0]["label"] == name
    for row in (None, peak, dynamic, dict(status="measured", flags=[], active_spread_db=0)):
        assert advisor.advise("sibilance", role="vocal", evidence=row)["candidates"][0]["label"] == "deess"
    assert advisor.advise("resonance", role="vocal")["hold"] == "confirm_resonance_hz"


@pytest.mark.parametrize("name", ["eq", advisor.ZL])
def test_repeated_audition_text_is_standalone_and_ordered(name, monkeypatch):
    from roccia_music.studio.diagnosis import _audition

    monkeypatch.setattr(advisor, "available", lambda processor: processor == name)

    def finding(target, lo=1500, hi=2200):
        row = dict(goal="voice_backing", focus="lead", competing=target, flags=["possible_masking"],
                   band_hz=[lo, hi], overlap_ms=500, spectral_overlap=.9, focus_dbfs=-18, competing_dbfs=-16,
                   bars=[0, .25])
        trial = _audition("voice_backing", "backing", row, 120)["audition"]
        row["audition"] = dict(**trial, target=target, scope=advisor.PAIR_SCOPE)
        return row

    rows = [finding("pad"), finding("keys", 1000, 1500), finding("fx"), finding("guitar")]
    rows[2]["audition"]["pitfall"] += " Extra caution."
    before = json.loads(json.dumps(rows))
    advisor.compact_auditions(rows)
    assert rows[:3] == before[:3]
    copy = rows[-1]
    assert copy["audition"]["text_from_v1"] == 0 and copy["audition"]["target"] == "guitar"
    assert len(json.dumps(rows)) < len(json.dumps(before))
    # Even if processor availability changes, the original description survives a separate MCP call.
    monkeypatch.setattr(advisor, "available", lambda processor: processor != name)
    result = advisor.advise(evidence=copy)
    assert result == advisor.advise(evidence=before[-1])
    assert json.dumps(result["masking"]) == json.dumps(before[-1])
    assert "reason" not in copy["audition"]
    assert advisor.advise(evidence=dict(copy, hold="locked"))["hold"] == "protected_or_already_processed"
    for fields in ({"target": "other"}, {"text_from_v1": -1}, {"text_from_v1": False}, {"reason": "override"}):
        with pytest.raises(RocciaError):
            advisor.advise(evidence=dict(copy, audition={**copy["audition"], **fields}))


def test_reordered_pair_uses_track_ids_and_rejects_retargeting(tmp_path, monkeypatch):
    from roccia_music.studio import folder

    monkeypatch.setattr(advisor, "available", lambda name: name == "eq")
    rows = []
    for tid in ("keys", "pad"):
        row = dict(goal="voice_backing", focus="lead", competing=tid, flags=["possible_masking"],
                   band_hz=[1500, 2200], overlap_ms=400, spectral_overlap=.9, focus_dbfs=-18, competing_dbfs=-16,
                   bars=[0, .2], seconds=[0, .4])
        row["audition"] = advisor._pair_audition(row["goal"], row, "eq")
        rows.append(row)
    advisor.compact_auditions(rows)
    assert rows[1]["audition"]["text_from_v1"] == 0
    arr = folder.empty_arrangement("Probe", 120)
    arr["tracks"] = [dict(id=tid, stem=tid + ".wav", bus="music", parts=[{"from": 0, "to": 1}])
                     for tid in ("pad", "keys", "lead")]
    monkeypatch.setattr(processor_trials, "_source", lambda *_: pytest.fail("Check IDs before reading"))
    for row in rows:
        trial = advisor.advise(evidence=row, compact=True)
        assert trial["track"] == trial["masking"]["audition"]["target"] == row["competing"]
        other = "keys" if row["competing"] == "pad" else "pad"
        crossed = dict(row, competing=other)
        with pytest.raises(RocciaError, match="target"):
            advisor.advise(evidence=crossed, compact=True)
        with pytest.raises(RocciaError, match="target"):
            processor_trials._checked_pair(tmp_path, "v1", arr, other, crossed, None, None)
    for replacement in ([], [dict(arr["tracks"][0], id="pad-new")]):
        changed = dict(arr, tracks=arr["tracks"][1:] + replacement)
        with pytest.raises(RocciaError, match="track IDs"):
            processor_trials._checked_pair(tmp_path, "v2", changed, "pad", rows[1], None, None)


def test_advisor_pair_requires_distinct_ids_and_an_explicit_valid_passage():
    e = dict(goal="voice_backing", focus="lead", competing="pad", flags=["possible_masking"], band_hz=[1500, 2200],
             overlap_ms=500, spectral_overlap=.9, focus_dbfs=-18, competing_dbfs=-16, bars=[0, .25])
    result = advisor.recommend(evidence=e)
    assert result["track"] == "pad" and result["masking"] == e
    for extra in ({"bars": [1, 1]}, {"bars": None}, {"focus": "pad"}, {"competing": ""}, {"spectral_overlap": .1}):
        assert advisor.recommend(evidence={**e, **extra})["hold"] == "check_pair_in_context"


def test_pair_timing_rejects_mixed_sections_before_discovery(monkeypatch):
    row = dict(goal="voice_backing", focus="lead", competing="pad", flags=["possible_masking"],
               band_hz=[1500, 2200], overlap_ms=400, spectral_overlap=.9, focus_dbfs=-18, competing_dbfs=-16,
               section="a", bars=[0, .2], seconds=[0, .4])
    monkeypatch.setattr(advisor, "available", lambda name: name == "eq")
    # Timings rounded by studio_diagnose at 137.3 BPM must work even when the caller omits bpm.
    rounded = dict(row, section="b", seconds=[.3496, .6496], bars=[.2, .3716], overlap_ms=300)
    for evidence in (row, rounded, {k: v for k, v in row.items() if k != "seconds"}):
        result = advisor.advise(evidence=evidence, compact=True)
        assert result["candidates"] and result["masking"] == evidence

    monkeypatch.setattr(advisor, "available", lambda _: pytest.fail("Check the passage before discovery"))
    for change in (dict(seconds=[.4, .8]), dict(bars=[.2, .4]), dict(overlap_ms=900),
                   dict(bars=[.2, .4], seconds=[.6, 1.]), dict(seconds=[True, 1]), dict(seconds=[.4, .4]),
                   dict(seconds=[-.1, .3]), dict(seconds=[0, float("nan")]), dict(seconds=None), dict(seconds=[])):
        for compact in (True, False):
            held = advisor.advise(evidence={**row, **change}, compact=compact)
            assert held["hold"] == "check_pair_in_context" and not held["candidates"]
            assert "studio_diagnose" in held["scope"]
            assert "masking" not in held and "apply_bars" not in held
    guarded = advisor.advise(evidence=dict(row, partial=True, seconds=[.4, .8]))
    assert guarded["hold"] == "protected_or_already_processed"
