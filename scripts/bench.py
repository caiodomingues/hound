"""Times hound beside ripgrep and grep on logs from make_logs.py.

    python scripts/bench.py HOUND LOGS [--runs N]

LOGS is a directory; without it, make one first:
    python scripts/make_logs.py LOGS --requests 800000 --rotated 1

Tools take turns, so that a busy moment hits all of them. The fastest run counts. A first round,
not counted, brings the files into the page cache.
"""

import argparse
import pathlib
import shutil
import subprocess
import time

SCENT = "req_7f3a9c21"
TRAIL = [SCENT, "ord_58213377", "pay_4c1e77ab02", "99127640"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("hound")
    parser.add_argument("logs", type=pathlib.Path)
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args()
    plain = sorted(str(p) for p in args.logs.glob("*.log"))
    every = sorted(str(p) for p in args.logs.iterdir())
    known = [part for one in TRAIL for part in ("-e", one)]
    tasks = {
        "one id, plain files": {
            "hound --hops 0": [args.hound, "track", SCENT, *plain, "--hops", "0"],
            "rg -F": ["rg", "-F", SCENT, *plain],
            "grep -F": ["grep", "-F", SCENT, *plain],
        },
        "whole trail, plain files": {
            "hound": [args.hound, "track", SCENT, *plain],
            "rg -F, all four ids known": ["rg", "-F", *known, *plain],
            "grep -F, all four ids known": ["grep", "-F", *known, *plain],
        },
        "whole trail, plain and .gz": {
            "hound": [args.hound, "track", SCENT, *every],
            "hound --since 2026-12-23": [args.hound, "track", SCENT, *every, "--since", "2026-12-23"],
            "rg -z -F, all four ids known": ["rg", "-z", "-F", *known, *every],
        },
    }
    size = sum(pathlib.Path(p).stat().st_size for p in plain)
    packed = sum(pathlib.Path(p).stat().st_size for p in every) - size
    print(f"{size / 1e6:.0f} MB plain, {packed / 1e6:.0f} MB .gz, best of {args.runs}")
    for task, commands in tasks.items():
        commands = {k: v for k, v in commands.items() if shutil.which(v[0])}
        times = {k: [] for k in commands}
        for run in range(args.runs + 1):
            for name, command in commands.items():
                start = time.perf_counter()
                done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                spent = time.perf_counter() - start
                if done.returncode != 0 or not done.stdout:
                    raise SystemExit(f"{name}: exit {done.returncode}: {done.stderr.decode()[:300]}")
                if run > 0:
                    times[name].append(spent)
        for name, spent in times.items():
            print(f"| {task} | `{name}` | {min(spent):.2f} s |")


main()
