"""Synthetic contacts only. Validate against Studio in memory without playing audio."""
import json
import subprocess
import sys

import pytest

from roccia_music.engine import arrangement
from roccia_music.studio import live
from scripts import import_contacts as contacts

MAPPING = {"piano": "clap", "bordo": "impact"}


def hit(t=0, zone="piano", strength=.5):
    return {"t": t, "zone": zone, "strength": strength}


def capture(*hits):
    return {"format": "roccia-contacts/1", "hits": list(hits)}


def test_native_studio_patch_and_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCCIA_MUSIC_HOME", str(tmp_path / "home"))
    source = capture(hit(2.2), hit(0, "bordo"), hit(.137, strength=.1), hit(.137, strength=.3))
    fragment = contacts.convert(source, MAPPING, 97.5, bus="music")
    arr = {"schema": arrangement.SCHEMA, "title": "Test", "tracks": [],
           "sounds": {name: arrangement.EXAMPLE_SOUNDS[name] for name in MAPPING.values()}}
    live._edit(arr, fragment, [], [], {})
    check = live._validate(tmp_path, arr)
    assert check["summary"]["sounds_missing"] == []
    assert check["summary"]["buses"] == ["music"]
    assert check["summary"]["tracks"] == 2
    assert [row["description"] for row in arr["tracks"]] == ["bordo", "piano"]
    events = arrangement.track_events(arr, arr["tracks"][1])
    assert [e["t"] for e in events] == pytest.approx([.137, .137, 2.2], abs=1 / 48000)
    assert [e["vel"] for e in events] == [.1, .3, .5]


def test_half_steps_carry_and_collisions():
    source = capture(hit(.0625), hit(1.9375, strength=.3), hit(.06249), hit(2), hit(.125, "bordo", 0))
    fragment = contacts.convert(source, MAPPING, 120, "1/16")
    assert fragment["bars"] == 2
    assert fragment["tracks"][0]["parts"][0]["hits"] == [[0, 1, 0]]
    assert fragment["tracks"][1]["parts"][0]["hits"] == [[0, 0, .5], [0, 1, .5], [1, 0, .3], [1, 0, .5]]
    # Choosing the same sound for two zones keeps two independently editable rows.
    both = contacts.convert(source, {"piano": "impact", "bordo": "impact"}, 120, "1/32")
    assert [track["id"] for track in both["tracks"]] == ["contact_01", "contact_02"]
    assert both["tracks"][1]["parts"][0]["hits"][0][1] == .5


def test_limits_and_stable_track_ids():
    source = capture(*(hit(i / 100) for i in range(4096)))
    fragment = contacts.convert(source, MAPPING, 300)
    assert len(fragment["tracks"]) == 1
    assert fragment["tracks"][0]["id"] == "contact_02"
    assert len(fragment["tracks"][0]["parts"][0]["hits"]) == 4096
    source["hits"].append(hit())
    with pytest.raises(ValueError, match="4096"):
        contacts.convert(source, MAPPING, 300)


@pytest.mark.parametrize("event", [
    {}, [], hit(-.001), hit(True), hit("1"), hit(float("inf")), hit(36000), hit(0, "unknown"),
    hit(0, ["piano"]), hit(strength=1.1), hit(strength=-.1), hit(strength=float("nan")), hit(strength=False),
])
def test_bad_event(event):
    with pytest.raises(ValueError):
        contacts.convert(capture(event), MAPPING, 120)


@pytest.mark.parametrize("bpm", [True, float("nan"), 29, 301, None])
def test_bad_tempo(bpm):
    with pytest.raises(ValueError):
        contacts.convert(capture(hit()), MAPPING, bpm)


def test_bad_input():
    for data in [capture(), None, {"format": "other", "hits": [hit()]}]:
        with pytest.raises(ValueError):
            contacts.convert(data, MAPPING, 120)
    for mapping in [{}, [], {"piano": "user:alias/wav"}, {"piano": " "}, {str(i): "clap" for i in range(65)}]:
        with pytest.raises(ValueError):
            contacts.convert(capture(hit()), mapping, 120)
    with pytest.raises(ValueError):
        contacts.convert(capture(hit()), MAPPING, 120, grid="beat")


def test_cli_read_only(tmp_path):
    source, mapping = tmp_path / "contacts.json", tmp_path / "zones.json"
    data = capture(hit(0), hit(.137))
    source.write_text(json.dumps(data))
    mapping.write_text(json.dumps(MAPPING))
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}

    def run():
        return subprocess.run([sys.executable, contacts.__file__, source, "--map", mapping, "--bpm", "120",
                               "--grid", "1/16"], cwd=tmp_path, capture_output=True, text=True, timeout=10)

    result = run()
    assert result.returncode == 0 and not result.stderr
    assert json.loads(result.stdout) == contacts.convert(data, MAPPING, 120, "1/16")
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    mapping.write_text('{"piano":"a","piano":"b"}')
    result = run()
    assert result.returncode == 2 and "Duplicate" in result.stderr and not result.stdout
