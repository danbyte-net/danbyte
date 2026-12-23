#!/usr/bin/env python3
"""How evenly the CI shards were filled, and the file that fills them.

    python3 scripts/test_timings.py DIR            # say how uneven a run was
    python3 scripts/test_timings.py DIR --write    # and take its seconds over

``DIR`` holds the ``timings-<shard>.json`` files of one CI run (the
``test-timings-*`` artifacts; ``gh run download <run> -p 'test-timings-*' -D DIR``).
The report warns about a module the shards were not cut for: over a minute long
and missing from danbyte/test_timings.json, or far from what it says there.
Standard library only. A slow shard is no failed test: it exits 0.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KNOWN = Path(__file__).resolve().parent.parent / "danbyte" / "test_timings.json"
#: Seconds from which one module can unbalance a shard.
LONG = 60
#: A shard this many times the average is worth new timings.
UNEVEN = 1.5
#: And a module this many times what the file says.
OFF = 2


def read(folder) -> dict[int, dict[str, float]]:
    return {int(m.group(1)): json.loads(p.read_text())
            for p in sorted(Path(folder).rglob("timings-*.json"))
            if (m := re.fullmatch(r"timings-(\d+)\.json", p.name))}


def report(shards: dict[int, dict[str, float]], known: dict[str, float]) -> tuple[list, list]:
    """``(lines, warnings)``."""
    totals = {k: sum(mods.values()) for k, mods in shards.items()}
    average = sum(totals.values()) / len(totals) or 1
    lines = [f"{'shard':>5}  {'test seconds':>12}  {'of average':>10}  longest module"]
    warnings = []
    for k in sorted(shards):
        name, most = max(shards[k].items(), key=lambda kv: kv[1], default=("-", 0))
        lines.append(f"{k:>5}  {totals[k]:>12,.0f}  {totals[k] / average:>10.0%}  "
                     f"{name} ({most:,.0f} s)")
    slowest = max(totals, key=totals.get)
    lines.append(f"Slowest: shard {slowest}, {totals[slowest] / average:.1f} times the average.")
    if totals[slowest] > UNEVEN * average:
        warnings.append(f"Shard {slowest} took {totals[slowest] / average:.1f} times the average. "
                        "Renew danbyte/test_timings.json: scripts/test_timings.py --write.")
    for name, secs in sorted(((n, s) for mods in shards.values() for n, s in mods.items()),
                             key=lambda kv: -kv[1]):
        if secs <= LONG:
            break
        was = known.get(name)
        if was is None:
            warnings.append(f"{name} took {secs:,.0f} s and is not in danbyte/test_timings.json.")
        elif secs > OFF * was:
            warnings.append(f"{name} took {secs:,.0f} s; danbyte/test_timings.json says {was:,.0f}.")
    return lines, warnings


def main(args: list[str]) -> int:
    folders = [a for a in args if a != "--write"]
    if len(folders) != 1:
        print(__doc__)
        return 2
    shards = read(folders[0])
    if not shards:
        print(f"No timings-*.json in {folders[0]}.")
        return 0
    known = json.loads(KNOWN.read_text()) if KNOWN.exists() else {}
    lines, warnings = report(shards, known)
    print("\n".join(lines))
    for n, text in enumerate(warnings):
        # An annotation on the run's page in CI, which shows ten.
        print(f"::warning::{text}" if n < 10 else text)
    if "--write" in args:
        fresh = {n: round(s, 2) for mods in shards.values() for n, s in mods.items()}
        KNOWN.write_text(json.dumps(dict(sorted(fresh.items())), indent=1) + "\n")
        print(f"Wrote {len(fresh)} modules to {KNOWN}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
