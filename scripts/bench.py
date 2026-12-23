"""Times hound beside ripgrep and grep on logs from make_logs.py, and checks what hound found.

    python scripts/bench.py HOUND --shape shop deep --scale small medium
    python scripts/bench.py HOUND LOGS [--shape SHAPE]
    python scripts/bench.py HOUND --scale large --task trail --baseline OTHER_HOUND

Logs that --shape and --scale ask for are made once and kept in --cache; delete them there after
changing make_logs.py. LOGS is a directory made by hand, of the shape named by --shape.
Under some 200 requests a day user=1017 is rare enough for hound to follow, which counts as wrong here.

Every tool gets the same files and writes to a pipe. Tools take turns, so that a busy moment hits all
of them. A first round, not counted, brings the files into the page cache. rg and grep are given all ids
of the trail and search once; hound is given the first one. grep is left out of .gz tasks, and tools that
are not installed are left out of all.

Exit status: 1 when hound missed part of a trail, showed something else, or differs from the baseline.
"""

import argparse
import json
import os
import pathlib
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass

# An untracked __pycache__ would make release.py refuse to run.
sys.dont_write_bytecode = True
import make_logs

SCENT = make_logs.REQ
# Not hexadecimal, so no shape makes it, yet it shares all but its last character with the scent.
ABSENT = SCENT[:-1] + "z"
SINCE = f"{make_logs.DAY:%Y-%m-%d}"
TASKS = {
    "one-id": "one id, plain files",
    "missing": "an id that is not there, plain files",
    "trail": "whole trail, plain files",
    "trail-gz": "whole trail, plain and .gz",
    "since": f"whole trail, plain and .gz, --since {SINCE}",
}


@dataclass
class Command:
    tool: str
    argv: list
    files: list
    # Whether the tool is a hound, whose answer can be checked.
    hound: bool = False

    def shown(self):
        return " ".join([pathlib.Path(self.argv[0]).name, *self.argv[1:], f"<{len(self.files)} files>"])


class Logs:
    def __init__(self, root, shape, scale):
        self.root, self.shape, self.scale = root, shape, scale
        self.trail = make_logs.SHAPES[shape].TRAIL
        paths = sorted(p for p in root.rglob("*") if p.is_file())
        if not paths:
            sys.exit(f"no logs in {root}")
        # Relative, because Windows limits a command line to 32,767 characters.
        self.every = [p.relative_to(root).as_posix() for p in paths]
        self.plain = [name for name in self.every if not name.endswith(".gz")]
        self.packed = [name for name in self.every if name.endswith(".gz")]
        self.plain_bytes = sum((root / name).stat().st_size for name in self.plain)
        self.packed_bytes = sum((root / name).stat().st_size for name in self.packed)
        self.unpacked_bytes = sum(unpacked_size(root / name) for name in self.packed)

    def title(self):
        gz = f" + {self.packed_bytes / 1e6:.1f} MB .gz ({self.unpacked_bytes / 1e6:.1f} MB unpacked) in {len(self.packed)}" if self.packed else ""
        return f"{self.shape} {self.scale or self.root}: {self.plain_bytes / 1e6:.1f} MB plain in {len(self.plain)} files{gz}"


def unpacked_size(path):
    with open(path, "rb") as file:
        file.seek(-4, os.SEEK_END)
        return int.from_bytes(file.read(4), "little")


def cached(cache, shape, scale):
    root = cache / f"{shape}-{scale}"
    if not root.exists():
        print(f"making {root}", file=sys.stderr, flush=True)
        # Renamed when complete, so that an interrupted run is not taken for finished logs.
        part = cache / f"{root.name}.part"
        shutil.rmtree(part, ignore_errors=True)
        make_logs.generate(part, shape, make_logs.requests_for(scale, shape))
        part.rename(root)
    return root


def plan(args, logs, hounds, hops):
    """The commands of each task."""
    known = [part for _, needle, hop in logs.trail.ids if hop <= hops for part in ("-e", needle)]
    rg = ["rg", "--no-config", "-F", *(["-j", str(args.threads)] if args.threads else [])]

    def track(scent, files, *options):
        return [Command(name, [path, "track", scent, *options], files, hound=True) for name, path in hounds.items()]

    whole = ("--hops", str(hops))
    found = {
        "one-id": [*track(SCENT, logs.plain, "--hops", "0"), Command("rg", [*rg, "-e", SCENT], logs.plain), Command("grep", ["grep", "-F", "-e", SCENT], logs.plain)],
        "missing": [*track(ABSENT, logs.plain, *whole), Command("rg", [*rg, "-e", ABSENT], logs.plain), Command("grep", ["grep", "-F", "-e", ABSENT], logs.plain)],
        "trail": [*track(SCENT, logs.plain, *whole), Command("rg", [*rg, *known], logs.plain), Command("grep", ["grep", "-F", *known], logs.plain)],
        "trail-gz": [*track(SCENT, logs.every, *whole), Command("rg", [*rg, "-z", *known], logs.every)],
        "since": track(SCENT, logs.every, *whole, "--since", SINCE),
    }
    if not logs.packed:
        del found["trail-gz"]
    return {task: [c for c in commands if shutil.which(c.argv[0])] for task, commands in found.items() if task in args.task}


def launch(command, logs, env, take):
    """Seconds until the tool has exited and its output is read; `take` gets each piece of it."""
    want = 1 if ABSENT in command.argv else 0
    with tempfile.TemporaryFile() as errors:
        start = time.perf_counter()
        with subprocess.Popen([*command.argv, *command.files], cwd=logs.root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, bufsize=0) as process:
            while piece := process.stdout.read(1 << 20):
                take(piece)
            code = process.wait()
        spent = time.perf_counter() - start
        errors.seek(0)
        if code != want:
            sys.exit(f"{command.shown()}: exit {code}, not {want}: {errors.read(300).decode(errors='replace')}")
    return spent


def output_of(command, logs, env):
    out = bytearray()
    launch(command, logs, env, out.extend)
    return bytes(out)


def check(command, logs, env, hops):
    """What is wrong with the trail, from the JSON report: the text one also names ids it did not follow."""
    asked = Command(command.tool, [*command.argv, "--json"], command.files)
    records = [json.loads(line) for line in output_of(asked, logs, env).splitlines()]
    events = sum(r["type"] == "event" for r in records)
    if ABSENT in command.argv:
        return [f"{events} events for an id that is not there"] if events else []
    if "0" == command.argv[command.argv.index("--hops") + 1]:
        hops = 0
    followed = {r["pivot"] for r in records if r["type"] == "pivot" and r["fate"] in ("followed", "wide")}
    missed = [label for label, _, hop in logs.trail.ids if hop <= hops and label not in followed]
    wrong = [f"did not follow {', '.join(missed)}"] if missed else []
    if events != logs.trail.events[hops]:
        wrong.append(f"showed {events} events, not {logs.trail.events[hops]}")
    return wrong


def measure(args, logs, hounds, env):
    hops = logs.trail.hops if args.hops is None else min(args.hops, logs.trail.hops)
    results, problems = [], []
    for task, commands in plan(args, logs, hounds, hops).items():
        sizes, sums = {}, {}
        for command in commands:
            if command.hound:
                problems += [f"{logs.shape} {task}: {command.tool} {wrong}: {command.shown()}" for wrong in check(command, logs, env, hops)]
            out = output_of(command, logs, env)
            sizes[command.tool], sums[command.tool] = len(out), zlib.crc32(out)
        if "baseline" in sums and sums["baseline"] != sums["hound"]:
            problems.append(f"{logs.shape} {task}: hound and the baseline print different reports")
        times = {command.tool: [] for command in commands}
        for _ in range(args.runs):
            for command in commands:
                times[command.tool].append(launch(command, logs, env, len))
        # --since leaves files closed, so a rate over all of them would mean nothing.
        size = {"trail-gz": logs.plain_bytes + logs.unpacked_bytes, "since": None}.get(task, logs.plain_bytes)
        for command in commands:
            spent = times[command.tool]
            results.append({
                "task": task, "tool": command.tool, "command": command.shown(), "seconds": spent,
                "min": min(spent), "median": statistics.median(spent),
                "gb_per_s": size and size / min(spent) / 1e9, "output_bytes": sizes[command.tool],
            })
    return results, problems


def version(argv0):
    said = subprocess.run([argv0, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    return said.splitlines()[0].strip() if said else "unknown"


def cells(result):
    rate = "-" if result["gb_per_s"] is None else f"{result['gb_per_s']:.2f}"
    return [TASKS[result["task"]], result["tool"], f"{result['min']:.3f}", f"{result['median']:.3f}", rate, f"{result['output_bytes']}"]


def show(logs, results, markdown):
    rows = [["task", "tool", "min s", "median s", "GB/s", "output bytes"], *map(cells, results)]
    print(f"\n{'### ' if markdown else ''}{logs.title()}\n")
    if markdown:
        rows.insert(1, ["---", "---", "---:", "---:", "---:", "---:"])
        print("\n".join(f"| {' | '.join(row)} |" for row in rows))
    else:
        widths = [max(map(len, column)) for column in zip(*rows)]
        for row in rows:
            print("  ".join(cell.ljust(w) if i < 2 else cell.rjust(w) for i, (cell, w) in enumerate(zip(row, widths))))
    print("\nGiven (a baseline gets what hound gets):\n")
    for result in results:
        if result["tool"] == "baseline":
            continue
        line = f"{result['task']}, {result['tool']}: "
        print(f"- {line}`{result['command']}`" if markdown else f"  {line}{result['command']}")


def positive(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("hound")
    parser.add_argument("logs", type=pathlib.Path, nargs="?")
    parser.add_argument("--shape", nargs="+", choices=make_logs.SHAPES, default=["shop"])
    parser.add_argument("--scale", nargs="+", choices=make_logs.SCALES, help="default: medium")
    parser.add_argument("--task", nargs="+", choices=TASKS, default=list(TASKS))
    parser.add_argument("--runs", type=positive, default=10)
    parser.add_argument("--threads", type=positive, help="BLOOD_THREADS for hound, -j for rg; grep has one (default: up to each tool)")
    parser.add_argument("--hops", type=int, choices=range(100), metavar="N", help="default: the length of the trail; rg and grep get the ids within N")
    parser.add_argument("--baseline", metavar="OTHER_HOUND", help="a second hound, to time beside the first and compare reports with")
    parser.add_argument("--cache", type=pathlib.Path, default=pathlib.Path.home() / ".cache" / "hound-bench")
    form = parser.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true")
    form.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    if args.logs and (args.scale or len(args.shape) > 1):
        parser.error("LOGS takes no --scale and one --shape")

    hounds = {}
    for name, given in [("hound", args.hound), ("baseline", args.baseline)]:
        if given:
            path = shutil.which(given)
            if not path:
                parser.error(f"cannot run {given}")
            hounds[name] = str(pathlib.Path(path).resolve())
    env = dict(os.environ)
    if args.threads:
        env["BLOOD_THREADS"] = str(args.threads)

    tools = {name: f"{version(path)} ({path})" for name, path in hounds.items()}
    tools |= {name: version(name) if shutil.which(name) else "not installed" for name in ("rg", "grep")}
    threads = env.get("BLOOD_THREADS", "default")
    if not args.json:
        for name, about in tools.items():
            print(f"{'- ' if args.markdown else ''}{name}: {about}")
        print(f"{'- ' if args.markdown else ''}{args.runs} runs, {os.cpu_count()} CPUs, BLOOD_THREADS {threads}, rg -j {args.threads or 'default'}")

    if args.logs:
        chosen = [(args.logs.resolve(), args.shape[0], None)]
    else:
        chosen = [(None, shape, scale) for scale in args.scale or ["medium"] for shape in args.shape]
    report, problems = [], []
    for root, shape, scale in chosen:
        logs = Logs(root or cached(args.cache.resolve(), shape, scale), shape, scale)
        results, wrong = measure(args, logs, hounds, env)
        problems += wrong
        report.append({
            "shape": shape, "scale": scale, "directory": str(logs.root), "plain_files": len(logs.plain), "packed_files": len(logs.packed),
            "plain_bytes": logs.plain_bytes, "packed_bytes": logs.packed_bytes, "unpacked_bytes": logs.unpacked_bytes, "results": results,
        })
        if not args.json:
            show(logs, results, args.markdown)
            sys.stdout.flush()
    if args.json:
        print(json.dumps({"platform": platform.platform(), "cpus": os.cpu_count(), "tools": tools, "runs": args.runs, "threads": args.threads, "logs": report, "problems": problems}, indent=2))
    if problems:
        sys.exit("\n".join(["", "WRONG RESULTS", *problems]))


if __name__ == "__main__":
    main()
