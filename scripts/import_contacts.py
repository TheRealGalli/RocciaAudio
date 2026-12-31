"""Convert local Vision contacts to editable Roccia Audio tracks. No project I/O."""
import argparse
import json
import re
from fractions import Fraction
from pathlib import Path

GRIDS = {"off": None, "1/4": 4, "1/8": 8, "1/16": 16, "1/32": 32, "1/64": 64}
MAX_BYTES = 8 * 1024 * 1024


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}", value)


def _zone(value):
    return isinstance(value, str) and value.strip() and len(value) <= 96 and value.isprintable()


def _number(value, low, high, field):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{field} must be a number in {low}..{high}")
    return value


def convert(data, mapping, bpm, grid="off", bus="fx"):
    """Build a score fragment with a stable row per mapped zone that was hit."""
    if not isinstance(data, dict) or data.get("format") != "roccia-contacts/1":
        raise ValueError("Expected roccia-contacts/1")
    hits = data.get("hits")
    if not isinstance(hits, list) or not 1 <= len(hits) <= 4096:
        raise ValueError("Expected 1..4096 hits")
    if not isinstance(mapping, dict) or not 1 <= len(mapping) <= 64:
        raise ValueError("Provide a JSON object mapping 1..64 zones to sound IDs")
    if not all(_zone(k) and _identifier(v) for k, v in mapping.items()):
        raise ValueError("Use printable zone names and sound IDs, not file paths")
    if grid not in GRIDS or not _identifier(bus):
        raise ValueError("Invalid grid or bus ID")
    tempo = Fraction(str(_number(bpm, 30, 300, "bpm")))
    events = {zone: [] for zone in sorted(mapping)}
    for index, hit in enumerate(hits):
        name = f"hits[{index}]"
        if not isinstance(hit, dict) or not _zone(hit.get("zone")):
            raise ValueError(f"{name} requires a zone name")
        zone = hit["zone"]
        if zone not in mapping:
            raise ValueError(f"{name} has no sound mapping for zone {zone!r}")
        t = _number(hit.get("t"), 0, 36000, name + ".t")
        strength = _number(hit.get("strength"), 0, 1, name + ".strength")
        events[zone].append((t, strength))

    bars = 0
    tracks = []
    for index, (zone, events_in_zone) in enumerate(events.items(), 1):
        if not events_in_zone:
            continue
        notes = []
        for t, strength in sorted(events_in_zone, key=lambda event: event[0]):
            # Quantize the absolute time once. Exact decimal ties go forward,
            # including ties at the start of the following bar.
            position = Fraction(str(t)) * tempo / 240
            if divisions := GRIDS[grid]:
                tick = (position * divisions + Fraction(1, 2)) // 1
                position = Fraction(tick, divisions)
            bar, fraction = divmod(position, 1)
            step = float(16 * fraction)
            if step == 16:
                bar, step = bar + 1, 0
            notes.append([bar, step, strength])
            bars = max(bars, bar + 1)
        tracks.append({"id": f"contact_{index:02}", "description": zone, "bus": bus,
                       "sound": mapping[zone], "parts": [{"hits": notes}]})
    # Match the AV bridge's 10-hour limit including Audio's default tail.
    if bars * 240 / tempo + Fraction(3, 2) > 36000:
        raise ValueError("The score with its default tail exceeds 10 hours")
    return {"bpm": bpm, "bars": bars, "tracks": tracks}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def _read(path):
    if not path.is_file():
        raise ValueError(f"Expected a local JSON file at {path}")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Each JSON file must be at most 8 MiB")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contacts", type=Path, help="Local roccia-contacts/1 JSON file")
    parser.add_argument("--map", required=True, type=Path, help="Local JSON object mapping zones to sound IDs")
    parser.add_argument("--bpm", required=True, type=float, help="Tempo of the destination arrangement (30..300)")
    parser.add_argument("--grid", choices=GRIDS, default="off", help="Snap to nearest grid, ties forward (default off)")
    parser.add_argument("--bus", default="fx", help="Destination bus ID (default fx)")
    args = parser.parse_args()
    try:
        fragment = convert(_read(args.contacts), _read(args.map), args.bpm, args.grid, args.bus)
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(fragment, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
