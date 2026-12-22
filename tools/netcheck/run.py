"""How does the interview's voice hold up on a slow connection? See README.md in this folder.

uv run python tools/netcheck/run.py            # every case, about 8 minutes
uv run python tools/netcheck/run.py up-5-limited up-5-full-speed
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from hv_netcheck.bench import Failed, run, write
from hv_netcheck.cases import CASES

RESULTS = Path(__file__).resolve().parents[2] / ".ci-local" / "netcheck"


def main() -> int:
    parser = argparse.ArgumentParser(description="The voice on a slow connection")
    parser.add_argument("cases", nargs="*", help="only these cases (default: all)")
    parser.add_argument("--out", type=Path, default=RESULTS, help="folder for the results")
    parser.add_argument("--list", action="store_true", help="name the cases and stop")
    args = parser.parse_args()
    if args.list:
        for case in CASES:
            print(f"{case.name:<16} {case.about}")
        return 0
    known = {case.name: case for case in CASES}
    if unknown := [name for name in args.cases if name not in known]:
        parser.error(f"unknown case: {', '.join(unknown)} (see --list)")
    chosen = [known[name] for name in args.cases] or list(CASES)
    try:
        results = asyncio.run(run(chosen))
    except (Failed, FileNotFoundError) as failed:
        print(f"The test couldn't run: {failed}. Is Docker Desktop started?", file=sys.stderr)
        return 1
    print(f"Written to {write(results, args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
