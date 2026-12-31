"""Read-only phrase detection and the audible result of accepting a proposal."""
import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from roccia_music.core.audio import SR
from roccia_music.core.errors import RocciaError
from roccia_music.engine import arrangement as A
from roccia_music.engine.mixer import Mixer
from roccia_music.engine.vocal_finish import _activity_samples, _envelope, vocal_finish
from roccia_music.server import build_server


def test_activity_baseline_requires_matching_edges_and_consistent_flat_windows():
    hop = 160
    varying = .1 * np.sin(np.arange(hop))
    flat = np.full(hop, .1)
    for data in (np.r_[varying, flat, varying], np.r_[flat, varying, -flat], np.r_[flat, -flat, flat]):
        samples = data[:, None]
        assert _activity_samples(samples, hop) is samples
    block = np.column_stack((np.r_[flat, varying + .1, flat], np.tile(varying, 3)))
    raw = block.copy()
    activity = _activity_samples(block, hop)
    np.testing.assert_array_equal(block, raw)
    np.testing.assert_array_equal(activity[:, 1], raw[:, 1])
    np.testing.assert_allclose(activity[:, 0], np.r_[flat * 0, varying, flat * 0], atol=1e-12)


def test_padding_preserves_phrase_analysis_and_mix_windows(tmp_path):
    sr = 16000
    (tmp_path / "project.json").write_text("{}")
    (tmp_path / "arrangements").mkdir()
    path = tmp_path / "arrangements/v1.json"
    tracks = [dict(id=k, bus=bus, stem=k + ".wav", parts=[{"from": 0, "to": 1}])
              for k, bus in (("lead", "voce"), ("pad", "music"))]
    path.write_text(json.dumps(dict(schema=A.SCHEMA, bpm=120, bars=1, tracks=tracks, sounds={})))
    t = np.arange(round(.8 * sr)) / sr
    pad = .09 * np.cos(2 * np.pi * 250 * t)
    for voice, expected in ((np.full_like(t, .1), []), (.1 + pad * ((t >= .2) & (t < .5)), [(.2, .5)]),
                            (pad * np.where(t < .3, .19, 1), [(.3, .8)]), (pad[:round(.51 * sr)], [(0., .51)])):
        for pre, post in ((0, 0), (.2, 0), (0, .2), (.127, .153)):
            for name, signal in (("lead", voice), ("pad", pad[:len(voice)])):
                data = np.pad(signal, (round(pre * sr), round(post * sr)))
                sf.write(tmp_path / f"{name}.wav", data, sr, subtype="FLOAT")
            result = vocal_finish(path)
            if pre == post == 0:
                original = result
            assert result["voices"] == original["voices"]
            assert result["backing"] == original["backing"]
            assert [(round(p["start_s"] - pre, 3), round(p["end_s"] - pre, 3)) for p in result["phrases"]] == expected
            cuts = [step["bars"] for p in result["proposals"] for step in p["append_inserts"]]
            assert [(round(a * 2 - pre, 3), round(b * 2 - pre, 3)) for a, b in cuts] == expected


def test_partial_hop_across_decode_boundary_preserves_internal_pause(tmp_path):
    sr, hop = 8000, 160
    signal = .1 * np.cos(2 * np.pi * 250 * np.arange(259 * hop + hop // 2) / sr)
    signal[5 * hop:255 * hop] = 0
    for pre, post in ((0, 0), (53, 917)):
        path = tmp_path / "short.wav"
        sf.write(path, np.pad(signal, (pre, post)), sr, subtype="FLOAT")
        with sf.SoundFile(path) as f:
            levels, width, _, leading, used = _envelope(f, 0, len(f))
        assert (width, leading, used) == (hop, pre, len(signal))
        assert len(levels) == 260 and not np.any(levels[5:255])
        np.testing.assert_allclose(levels[[0, 255, 256, -1]], .005, rtol=1e-6)


class VocalFinishTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "song"
        self.path = self.root / "arrangements" / "v13.json"
        self.path.parent.mkdir(parents=True)
        (self.root / "parts").mkdir()
        (self.root / "project.json").write_text("{}")
        t = np.arange(4 * SR) / SR
        tone = .18 * np.sin(2 * np.pi * 220 * t)
        voice = tone * (((t >= .4) & (t < 1.3)) | ((t >= 1.9) & (t < 2.9)))
        # Opposite polarity deliberately. An average of channels would cancel the voice.
        sf.write(self.root / "parts/a.wav", np.stack([voice, -voice], axis=1), SR)
        sf.write(self.root / "parts/b.wav", tone, SR)
        self.source = {
            "schema": A.SCHEMA, "genre": "reggaeton arabo", "bpm": 120, "bars": 4,
            "sections": {"intro": [0, 1], "hook": [1, 4]},
            "sounds": {"hit": {"file": "parts/b.wav"}},
            "tracks": [
                {"id": "a", "bus": "voce", "stem": "parts/a.wav",
                 "parts": [{"from": 1, "to": 3, "length_bars": 2}]},
                {"id": "b", "bus": "music", "stem": "parts/b.wav",
                 "automation": [{"type": "volume", "points": [[0, -1]]}],
                 "parts": [{"from": 0, "to": 4, "length_bars": 2}]},
                {"id": "d", "bus": "drums", "sound": "hit", "max_s": .25,
                 "parts": [{"hits": [[1, 4, .8]]}]},
                {"id": "m", "bus": "music", "mute": True, "sound": "hit",
                 "parts": [{"hits": [[1, 4, 1]]}]},
            ],
        }
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.source))

    def test_public_tool_and_no_file_writes(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        server = build_server()
        args = {"arrangement_path": str(self.path), "lyrics": "Uno due"}
        r = asyncio.run(server.call_tool("vocal_finish", args)).structured_content
        self.assertTrue(r["ok"] and r["read_only"] and r["requires_approval"])
        self.assertEqual(r["lyrics"], {"supplied": "Uno due", "transcribed": False, "aligned": False})
        self.assertEqual(r["style"], "reggaeton")
        self.assertEqual(r["voices"][0]["phrases"], 2)
        self.assertEqual(r["phrases"][0], {"track": "a", "section": "hook", "bars": [1.2, 1.65],
                                           "start_s": 2.4, "end_s": 3.3})
        self.assertEqual(r["backing"], [{"track": "b", "overlap_s": 1.9, "phrases": 2, "basis": "stem_energy"}])
        self.assertEqual(snapshot(), before)

    def test_accept_in_memory_preserves_original_and_reduces_backing_only_within_scope(self):
        r = vocal_finish(self.path, style="rap", bars=[1.3, 2.2])
        self.assertIsNone(r["lyrics"]["supplied"])
        arr = A.load(str(self.path), str(self.root))
        dry = Mixer(arr).run()
        proposal, = r["proposals"]
        self.assertEqual(proposal["track"], "b")
        curve = proposal["append_automation"]
        self.assertEqual(curve["points"][0], [1.3, 0])
        self.assertEqual(curve["points"][-1], [2.2, 0])
        arr["tracks"][1]["automation"].append(curve)
        self.assertEqual(A.validate(arr)["errors"], [])
        wet = Mixer(arr).run()
        for bus in ("voce", "drums"):
            np.testing.assert_array_equal(wet[bus], dry[bus])
        for a, b, db in [(0, 2.59, 0), (2.8, 3.2, -3.5), (3.5, 3.7, 0), (4.1, 4.3, -3.5), (4.41, 7, 0)]:
            window = slice(round(SR * a), round(SR * b))
            ratio = np.std(wet["music"][:, window]) / np.std(dry["music"][:, window])
            self.assertAlmostEqual(20 * np.log10(ratio), db, places=2)

    def test_explicit_backing_and_two_overlapping_vocals(self):
        self.source["tracks"].append(dict(self.source["tracks"][0], id="double", bus="vocals"))
        self.write()
        r = vocal_finish(self.path, backing_ids=["d"])
        self.assertEqual(len(r["phrases"]), 4)
        self.assertEqual(r["backing"], [{"track": "d", "overlap_s": .25, "phrases": 1, "basis": "written_rhythm"}])
        self.assertEqual(len(r["proposals"][0]["append_automation"]["points"]), 4)
        r = vocal_finish(self.path, voice_ids=["double"], backing_ids=[])
        self.assertEqual(len(r["voices"]), 1)
        self.assertEqual(r["proposals"], [])
        self.assertEqual(r["warnings"], [])

    def test_loop_placement_and_silence(self):
        self.source["tracks"][0]["parts"] = [{"from": 0, "to": 4, "length_bars": 2}]
        self.write()
        self.assertEqual([p["start_s"] for p in vocal_finish(self.path)["phrases"]], [.4, 1.9, 4.4, 5.9])
        r = vocal_finish(self.path, bars=[0, .15])
        self.assertFalse(r["phrases"] or r["proposals"])
        self.assertTrue(r["warnings"])

    def test_auto_uses_project_genre_and_skips_existing_curve(self):
        del self.source["genre"]
        (self.root / "project.json").write_text('{"genre": "hip hop"}')
        self.write()
        r = vocal_finish(self.path)
        self.assertEqual(r["style"], "rap")
        self.source["tracks"][1]["automation"].append(r["proposals"][0]["append_automation"])
        self.write()
        retried = vocal_finish(self.path)
        self.assertFalse(retried["proposals"])
        self.assertIn("already", retried["warnings"][0])

    def test_reject_out_of_scope_and_missing_take(self):
        for kwargs in ({"voice_ids": ["b"]}, {"backing_ids": ["m"]}, {"backing_ids": ["a"]},
                       {"style": "invalid"}, {"bars": [3, 2]}, {"bars": [1, 5]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(RocciaError):
                vocal_finish(self.path, **kwargs)
        (self.root / "parts/a.wav").rename(self.root.parent / "other.wav")
        with self.assertRaises(RocciaError):
            vocal_finish(self.path)
        self.source["tracks"][0]["stem"] = "../other.wav"
        self.write()
        with self.assertRaises(RocciaError):
            vocal_finish(self.path)
