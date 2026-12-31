"""Bounded source and render checks. Only explicit MCP publication writes a short review."""
from __future__ import annotations

import functools
import json
import math
from copy import deepcopy
from pathlib import Path

import numpy as np
import soundfile as sf

from ..core.audio import _file_stamp
from ..core.errors import RocciaError
from ..core.toolkit import tool_result
from ..engine import arrangement
from ..engine.vocal_finish import VOCAL_SPREAD_DB, _activity_samples, _diagnostics, _signal_bounds, _spectra
from ..engine.vocal_layers import printed_layer, vocal_stem
from ..measure.loudness import SILENCE, integrated_lufs, lufs_status, true_peak_db
from ..measure.stereo import correlation
from . import mix_review
from .inspection import _mapping, handoff
from .masking import _clips, compact_findings, context
from .multiverse import _hash, _project, _require, _scope


def _source(root, ref, studio_root=None):
    """Only project audio, Studio loops and registered library references."""
    indexed = ref.startswith(("pack:", "starter:", "user:"))
    loop = arrangement.LOOP_REF.fullmatch(ref)
    if indexed and (".." in Path(ref.split(":", 1)[1]).parts or "\\" in ref):
        return None
    if loop and studio_root is not None and root.parent != studio_root / "progetti":
        return None
    if not indexed and not loop:
        path = (root / Path(ref).expanduser()).resolve()
        if not path.is_relative_to(root):
            return None
    else:
        path = Path(arrangement.resolve_ref(ref, str(root)))
        if path.is_symlink():
            return None
        if ref.startswith("user:"):
            from ..sounds.index import user_folder
            registration = user_folder(ref[5:].split("/", 1)[0])
            if not registration or not path.resolve().is_relative_to(Path(registration["path"]).resolve()):
                return None
    if path.suffix.lower() not in {".wav", ".flac", ".ogg", ".opus", ".mp3", ".aif", ".aiff", ".m4a"}:
        return None
    return path if path.is_file() else None


def _excerpt(path, track, arr):
    """Compare up to three windows of the longest placement, avoiding artificial joins."""
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        if not (8000 <= sr <= 192000 and 1 <= f.channels <= 2):
            return None
        end = arr.get("end") or {}
        cutoff = (arrangement.bars_to_seconds(arr, end.get("bar", arr["bars"]))
                  + end.get("tail_s", arrangement.DEFAULT_TAIL_S))
        spans = []
        if track.get("stem"):
            for part in track["parts"]:
                skip = round(part.get("offset_s", 0) * sr)
                onset = arrangement.bars_to_seconds(arr, part["from"])
                duration = min(cutoff - onset, arrangement.bars_to_seconds(arr, part["to"] - part["from"]))
                spans.append((min(len(f) - skip, round(duration * sr)), skip))
        else:
            # One-shots always begin at frame zero. The longest actually
            # played prefix covers the others, including transposed notes.
            for onset, stop, _, speed, _ in _clips(arr, track, len(f) / sr):
                duration = (min(cutoff, stop) - onset) * speed
                spans.append((min(len(f), round(duration * sr)), 0))
        length, start = max(spans, default=(0, 0))
        if length <= 0 or start < 0:
            return None
        size = min(length, sr * 2)
        # Short PCM placements fit within two windows. Read their union once, preserving
        # the same offsets, reduction order and first-wins tie break. Keep longer reads bounded.
        block = None
        if size < length <= 2 * size and (f.subtype.startswith("PCM_") or f.subtype in ("FLOAT", "DOUBLE")):
            f.seek(start)
            block = f.read(length, dtype="float64", always_2d=True)
            if len(block) != length or not np.isfinite(block).all():
                return None
        best = None
        for offset in sorted({start, start + (length - size) // 2, start + length - size}):
            if block is None:
                f.seek(offset)
                x = f.read(size, dtype="float64", always_2d=True).T
                if not x.size or not np.isfinite(x).all():
                    return None
            else:
                local = offset - start
                x = block[local:local + size].T
            power = np.mean(x * x)
            if best is None or power > best[0]:
                best = (power, offset / sr, x, sr)
        return best


def _stereo_flags(stats):
    flags = []
    if stats.get("mono_vs_stereo_db") is not None and stats["mono_vs_stereo_db"] < -4:
        flags.append("mono_loss")
    if stats.get("correlation") is not None and stats["correlation"] < .2:
        flags.append("low_correlation")
    return flags


def _measure(excerpt, voice):
    power, offset, x, sr = excerpt
    stats = dict(start_s=round(offset, 4), duration_s=round(x.shape[1] / sr, 4), channels=len(x))
    if power < 1e-10:
        if voice:
            stats.update(lufs_status=lufs_status(x, SILENCE, sr), flags=["gated_or_silent"])
        return dict(status="quiet_excerpt", **stats)
    peak = np.max(np.abs(x), axis=0)
    lufs = integrated_lufs(x, sr) if len(peak) >= round(.4 * sr) else SILENCE
    stats["lufs_status"] = lufs_status(x, lufs, sr)
    stats.update(sample_peak_dbfs=round(20 * math.log10(float(peak.max())), 2),
                 full_scale_frames=int(np.count_nonzero(peak >= .99996)),
                 true_peak_db=round(true_peak_db(x, sr), 2), lufs=None if lufs == SILENCE else round(lufs, 1))
    if len(x) == 2:
        # A rounded correlation of 1 can also describe unequal channels with audible side energy.
        if np.array_equal(x[0], x[1]):
            stats.update(identical_channels=True, mono_vs_stereo_db=0.)
            if x[0].var() > 1e-12:
                stats["correlation"] = 1.
        else:
            ratio = np.mean(x.mean(axis=0) ** 2) / power
            stats["mono_vs_stereo_db"] = round(10 * math.log10(max(1e-12, ratio)), 2)
            if np.min(x.var(axis=1)) > 1e-12:
                stats["correlation"] = round(correlation(x), 3)
            # A low variance can also be quiet audio or DC. Only report exact silence in this excerpt.
            elif not np.any(x[0]):
                stats["silent_channel"] = "left"
            elif not np.any(x[1]):
                stats["silent_channel"] = "right"
    flags = _stereo_flags(stats)
    if stats["full_scale_frames"] >= 3 or peak.max() > 1:
        flags.append("possible_clipping")
    elif stats["true_peak_db"] > .05:
        flags.append("intersample_peak")
    # Keep peak and fold-down readings on the original. Do not mistake a fixed
    # baseline for vocal dynamics, or suggest processors on DC alone.
    raw = x.T
    activity = _activity_samples(raw, round(.02 * sr))
    if activity is not raw:
        # Same 0.01 offset threshold as sound quality checks. Always flag pure DC.
        no_signal = not np.any(activity)
        if no_signal or np.max(np.abs(raw - activity)) >= .01:
            flags.append("check_dc")
        if no_signal:
            return dict(status="measured", flags=flags, **stats)
    # Missing LUFS alone can mean a short pickup. Only defer processing when even
    # the peak is below the -60 dBFS activity floor used by vocal diagnostics.
    if voice and lufs == SILENCE and peak.max() < .001:
        flags.append("gated_or_silent")
        return dict(status="measured", flags=flags, **stats)
    first, stop = _signal_bounds(activity, round(.02 * sr))
    x = activity[first:stop].T
    # 100 ms RMS spread across active blocks. Exclude pauses and short one-shots.
    hop = round(.1 * sr)
    n = x.shape[1] // hop
    if n >= 8:
        blocks = x[:, :n * hop].reshape(len(x), n, hop)
        levels = 10 * np.log10(np.maximum(1e-12, (blocks ** 2).mean(axis=(0, 2))))
        active = levels[levels >= max(-50, levels.max() - 30)]
        if len(active) >= 8:
            lo, hi = np.percentile(active, [10, 90])
            stats["active_spread_db"] = round(float(hi - lo), 1)
            if voice and stats["active_spread_db"] > VOCAL_SPREAD_DB:
                flags.append("vocal_level_range")
    if voice and x.shape[1] >= round(.4 * sr):
        hop = round(.02 * sr)
        blocks = x[:, :x.shape[1] // hop * hop].reshape(len(x), -1, hop)
        levels = 10 * np.log10(np.maximum(1e-12, (blocks ** 2).mean(axis=(0, 2))))
        detail = _diagnostics([(levels, _spectra(x.T, hop, sr))])
        if detail["resonance_hz"] is not None:
            stats.update(resonance_hz=detail["resonance_hz"], resonance_db=detail["resonance_db"])
            flags.append("possible_resonance")
    return dict(status="measured", flags=flags, **stats)


def _layers(arr):
    """Same source and written parts can be intentional (parallel processing or doubles)."""
    groups = {}
    for t in arr["tracks"]:
        if not t.get("mute") and t.get("parts"):
            ref = t.get("stem") or arr["sounds"][t["sound"]]["file"]
            key = _hash([ref, t["parts"], t.get("note"), t.get("tuning"), t.get("align_end")])
            groups.setdefault(key, []).append(t["id"])
    return {tid: group for group in groups.values() if len(group) > 1 for tid in group}


def _audition(goal, role, stats, bpm, *, probe=None):
    from .processor_advisor import recommend

    advice = recommend(goal=goal, role=role, evidence=stats, bpm=bpm, limit=1, probe=probe)
    if advice.get("hold"):
        return dict(hold=advice["hold"])
    if not advice["recommendations"]:
        return {}
    # A track-wide chain would be inappropriate for a local overlap. Return a listening test only.
    proposal = advice["recommendations"][0]
    return dict(audition={k: proposal[k] for k in ("processor", "native", "reason", "pitfall")})


def _review(track, row, state, stats, layered, bpm, advise):
    """At most one listening test for an untreated vocal. Never generate an insert chain."""
    tid = row["id"]
    rack = _mapping(row["rack"])
    bus = _mapping(state["buses"].get(row["bus"]))
    if row["locks"] or rack.get("locked"):
        return dict(hold="locked")
    if state["auto_incorporated"] or state["monitor"].get("auto"):
        return dict(hold="auto")
    if tid in state["baked_tracks"] or printed_layer(track) or row.get("stale_forma"):
        return dict(hold="printed_or_edited")
    if layered:
        return dict(hold="check_parallel_layers")
    if any(row["bus"] in (sc.get("to") or []) for sc in state["sidechain"]):
        return dict(hold="review_existing_sidechain")
    if row["inserts"] or row["automation"] or row["eq"] or state["master"].get("inserts") or any(
        bus.get(key) for key in ("ott", "compressor", "eq", "hp", "lp")
    ):
        return dict(hold="review_existing_processing")
    flags = stats.get("flags", [])
    if set(flags) & {"possible_clipping", "intersample_peak", "mono_loss", "low_correlation", "check_dc"}:
        return dict(hold="check_source_first")
    if not advise:
        return {}
    if "vocal_level_range" in flags:
        return advise("dynamics", "vocal", stats, bpm)
    if "possible_resonance" in flags:
        return advise("resonance", "vocal", stats, bpm)
    return {}


def _context(arr, paths, rows, advise):
    result = context(arr, paths, rows)
    if not advise:
        return result
    from .processor_advisor import PAIR_SCOPE
    proposed = {r["id"] for r in rows if r.get("audition")}
    for finding in result["findings"]:
        target = finding["competing"]
        if finding.get("hold") or finding.get("holds"):
            continue
        if target in proposed:
            finding["hold"] = "compare_first_audition_before_stacking"
            continue
        goal = finding["goal"]
        finding.update(advise(goal, "bass" if goal == "kick_bass" else "backing", finding, arr["bpm"]))
        if "audition" in finding:
            finding["audition"]["target"] = target
            finding["audition"]["scope"] = PAIR_SCOPE
            proposed.add(target)
    return result


def _number(value):
    return value if type(value) in (float, int) and math.isfinite(value) else None


def _report(directory, fingerprint, master, sources):
    path = directory / "report.json"
    mix = directory / "mix.wav"
    try:
        if directory.is_symlink() or path.is_symlink() or mix.is_symlink() or (directory / ".studio-render").exists():
            return dict(status="unverified")
        if not path.is_file():
            return dict(status="missing")
        if path.stat().st_size > 16 * 1024 * 1024:
            return dict(status="invalid")
        report = _mapping(json.loads(path.read_text(encoding="utf-8")))
        if report.get("schema") != "roccia.render/1" or report.get("variant") != "normal":
            return dict(status="invalid")
        if not report.get("arrangement_fingerprint"):
            return dict(status="unverified")
        if report["arrangement_fingerprint"] != fingerprint:
            return dict(status="stale_score")
        if any(f and f.exists() and f.stat().st_mtime_ns > path.stat().st_mtime_ns for f in [mix, *sources]):
            return dict(status="newer_audio")
        final = _mapping(report.get("master"))
        lufs, peak = _number(final.get("lufs")), _number(final.get("true_peak_db"))
        if lufs is None or peak is None:
            return dict(status="invalid")
        meas = _mapping(report.get("measurements"))
        stats = dict(lufs=lufs, target_lufs=master["lufs"], true_peak_db=peak, ceiling_db=master["ceiling_db"],
                     mono_vs_stereo_db=_number(_mapping(meas.get("phone")).get("mono_vs_stereo_db")),
                     correlation=_number(meas.get("correlation")), side_below_150_db=_number(meas.get("side_below_150_db")))
        flags = _stereo_flags(stats)
        if lufs == SILENCE:
            # Older reports used one number for silence, short clips and gated blocks.
            status = final.get("lufs_status") or _mapping(meas.get("total")).get("lufs_status")
            stats["lufs_status"] = status if status in ("silent", "too_short", "below_gate") else "unavailable"
            flags.append("gated_or_silent")
        elif abs(lufs - master["lufs"]) > .5:
            flags.append("off_target_lufs")
        if peak > master["ceiling_db"] + .05:
            flags.append("above_ceiling")
        if stats["side_below_150_db"] is not None and stats["side_below_150_db"] > -20:
            flags.append("wide_lows")
        return dict(status="matched_score", flags=flags, **stats)
    except (OSError, ValueError, OverflowError, RecursionError):
        return dict(status="invalid")


def _location(arr, track, path, stats):
    """Only mark a passage if the full measured excerpt occurs in a single placement."""
    try:
        bar = arrangement.bars_to_seconds(arr, 1)
        clips = sorted(_clips(arr, track, sf.info(path).duration))
        for start, stop, skip, speed, _gain in clips:
            a = start + (stats["start_s"] - skip) / speed
            b = a + stats["duration_s"] / speed
            if b - a > .0001 * max(bar, 1) and a >= start - .0001 and b <= min(stop, arr["end"]["bar"] * bar) + .0001:
                return dict(seconds=[round(max(0, v), 4) for v in (a, b)], bars=[round(max(0, v) / bar, 4) for v in (a, b)])
    except (OSError, ValueError, RuntimeError, RocciaError, OverflowError):
        return None


def _source_stats(path, track, arr, group, cache):
    """Share only dry measurements of identical stem placements within this diagnosis."""
    voice = vocal_stem(track)
    key = None
    if group and track.get("stem"):
        stamp = _file_stamp(path)
        key = (group[0], path, stamp, voice)
        if key in cache:
            owner, stats = cache[key]
            return deepcopy(stats), owner
    excerpt = _excerpt(path, track, arr)
    if not excerpt:
        return None, None
    stats = _measure(excerpt, voice)
    if key is not None:
        if _file_stamp(path) != stamp:
            raise RocciaError("Source changed during diagnosis")
        # Track locations, holds and advice are always evaluated separately.
        cache[key] = track["id"], deepcopy(stats)
    return stats, None


def _compact_sources(rows, owners):
    """Factor dry measurements only. Keep complete per-track decisions and per-pair findings."""
    keep = {"id", "status", "flags", "location", "hold", "audition", "same_source_and_parts"}
    independent = []
    for row in rows:
        if row["id"] in owners:
            for key in row.keys() - keep:
                del row[key]
            row["metrics_from"] = owners[row["id"]]
        elif row["status"] == "measured":
            independent.append(row)
    common = {}
    if len(independent) >= 2:
        # Keep channels on independent rows. studio_processors checks mono width using one row alone.
        for key in ("start_s", "duration_s", "lufs_status", "full_scale_frames"):
            value = independent[0].get(key)
            if value is None or (key == "full_scale_frames" and value != 0):
                continue
            if all(row.get(key) == value for row in independent):
                common[key] = value
        # A single shared field on just two rows costs as much as the defaults wrapper.
        if len(independent) == 2 and len(common) < 2:
            return {}
        for row in independent:
            for key in common:
                del row[key]
    return common


def diagnose(project_dir, version, tracks=None, publish=False, *, expected_sha256=None, studio_root=None,
             bars=None, without=None, post_bus=False, compact=False):
    _require(type(post_bus) is bool, "Use post_bus=true or false")
    _require(type(compact) is bool, "Use compact=true or false")
    if bars is not None or without is not None or post_bus:
        _require(bars is not None and publish is False and expected_sha256 is None and studio_root is None,
                 "Pass bars for a read-only phrase check. Publication requires a full saved version.")
        from .passage import probe
        return probe(project_dir, version, bars, tracks, without, post_bus)
    _require(type(publish) is bool and not (publish and tracks is not None), "To publish a full review, omit tracks and set publish=true")
    return _diagnose_saved(project_dir, version, tracks, publish=publish, expected_sha256=expected_sha256,
                           studio_root=studio_root, compact=compact)


def _diagnose_saved(project_dir, version, tracks, *, publish=False, expected_sha256=None,
                    studio_root=None, compact=False, pair_only=False):
    root = _project(project_dir)
    advise = None
    if studio_root is None:
        from .processor_advisor import available
        # Share only discovery within this request. Recheck guards and validate each calculated step.
        advise = functools.partial(_audition, probe=functools.cache(available))
    raw, digest = mix_review.snapshot(root, version, expected_sha256)
    fingerprint = _hash(raw)
    arr = arrangement.load(raw, str(root))
    _scope(tracks)
    by_id = {t["id"]: t for t in arr["tracks"]}
    _require(len(by_id) == len(arr["tracks"]), "Track IDs must be unique.")
    _require(not tracks or set(tracks) <= by_id.keys(), "Unknown track ID")
    state = handoff(arr, tracks)
    layers = _layers(arr)
    cache, owners, groups = {}, {}, {}
    rows, sources, paths = [], [], {}
    for row in state["tracks"]:
        tid = row["id"]
        track = by_id[tid]
        if row["muted"] or not track.get("parts"):
            rows.append(dict(id=tid, status="muted" if row["muted"] else "empty"))
            continue
        try:
            path = _source(root, row["source"], studio_root)
            sources.append(path)
            stats, owner = _source_stats(path, track, arr, layers.get(tid), cache) if path else (None, None)
            if stats is None:
                stats = dict(status="unavailable")
            else:
                paths[tid] = path
                if stats.get("flags"):
                    stats["location"] = _location(arr, track, path, stats)
                if compact and owner is not None:
                    owners[tid] = owner
        except (OSError, RocciaError, RuntimeError, ValueError, OverflowError):
            stats = dict(status="unavailable")
        review = _review(track, row, state, stats, tid in layers, arr["bpm"], advise)
        if compact and tid in layers and len(layers[tid]) > 2:
            groups[layers[tid][0]] = layers[tid]
        elif tid in layers:
            review["same_source_and_parts"] = [other for other in layers[tid] if other != tid]
        rows.append(dict(id=tid, **stats, **review))
    # Trials need fresh source checks and all holds, including those added by earlier proposals.
    pair_context = _context(arr, paths, rows, advise)
    if pair_only:
        return dict(fingerprint=fingerprint, context=pair_context)
    report = _report(root / "renders" / version, fingerprint, state["master"], sources)
    result = dict(version=version, fingerprint=fingerprint, sources=rows, render=report, context=pair_context,
                scope="One high-energy source excerpt per active track before mix processing. "
                      "Render values describe the stored full mix report only. The fingerprint covers the score, not audio bytes.",
                guidance="Check full-scale peaks on the original and fold stereo to mono before changing width. "
                         "Respect holds and compare one change at matched volume. Verify the final WAV with measure_mix.")
    from .arrangement_review import review as examine
    result["arrangement_review"] = examine(root, arr, paths)[0]
    review = result["review"] = mix_review.summarize(result, digest)
    result["published"] = publish
    if publish:
        result["review_file"] = mix_review.publish_review(root, review)
    elif expected_sha256 is not None:
        mix_review.verify(root, review)
    if groups:
        result["parallel_groups"] = list(groups.values())
    # Shorten only the response after all checks, advice and review generation.
    if compact:
        from .processor_advisor import compact_auditions
        compact_findings(result["context"])
        compact_auditions(result["context"]["findings"])
        common = _compact_sources(rows, owners)
        if common:
            result["measured_defaults"] = common
    return result


def register(server):
    @server.tool()
    def studio_diagnose(project_dir: str, version: str, tracks: list[str] | None = None, publish: bool = False,
                        bars: list[float] | None = None, without: list[str] | None = None, post_bus: bool = False,
                        compact: bool = False) -> dict:
        """After studio_inspect, check saved vN source excerpts for peaks, mono cancellation and dynamics.
        Locate possible kick/bass and voice/backing masking by section. Include both track IDs for a scoped comparison.
        Masking windows count distinct spans per pair, even if section names repeat. Overlaps can share evidence.
        Coverage is limited for sections shorter than one full 100 ms frame (kick/bass) or two (voice/backing).
        Check pitch doubles and note releases. Scope to 1–8 active tracks for duration and placement details.
        Reads a matching mix report. No audio edits, plugin loading or render. Read only by default.
        compact=true shares identical dry stem measurements via metrics_from (source row ID) and lists
        groups of 3+ parallel IDs once in parallel_groups. measured_defaults applies only to rows with
        status=measured. Keep each row's own flags, location, hold and advice. Five or more held findings
        use context.held_mask_v1_columns. For studio_processors use one eligible row from sources or
        context.findings as evidence. Omit only audition. Keep the original row for reference.
        For repeated audition text, text_from_v1 is a zero-based index into context.findings. Copy only
        reason, pitfall and scope from that earlier audition. Reviews and phrase checks are unchanged.
        For folder mode, omit tracks and set publish=true to atomically save only .studio/diagnosi/vN.json in the project.

        For a short phrase in vN or live, pass zero-based bars=[start,end) spanning 0.4–8 seconds.
        Use tracks for the focus and without to simulate a mute (1–8 distinct active IDs per group).
        With a focus and no mute, mute_trials identifies up to three tracks sharing energy in the same
        bands and 50 ms frames before shared buses. Check listen_bar, then try one track in without.
        Compare track sums, level-matched residual and competing energy during focus activity.
        Check matched.unit for LUFS or the RMS fallback if attenuation changes the loudness gate.
        Negative backing_change_db means less backing in the focus bands after muting. If focus_silent,
        check the passage. Default excludes inserts and buses. Set post_bus=true for an estimated pre-master
        including native inserts, sends, sidechain and bus effects with up to 4 s of history. Unsupported effects
        return an error. Never publish a phrase or infer artistic quality."""
        return tool_result(diagnose, project_dir, version, tracks, publish, bars=bars, without=without,
                           post_bus=post_bus, compact=compact)
