"""Time MinIO GETs and CLI downloads of the existing lineitem benchmark object."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time

from run import BUCKET, ROOT, SOURCE, STATE, copy_command, s3_client

KEY = "obsutil/lineitem.parquet"
CASES = {
    "obs": ([], {}),
    "v2": ([], {"signature": "v2"}),
    "mc": ([], {}),
    "progress": ([], {"showProgressBar": "true"}),
    "direct": (["-threshold=2147483648"], {}),
    "parallel8": (["-p=8"], {}),
    "part64": (["-ps=67108864"], {}),
    "buffer1": ([], {"writeBufferIoSize": "1048576"}),
    "batch": (["-r", "-f", "-flat", f"-include={KEY}"], {}),
    "record": (["-fr"], {}),
}
FIELDS = ["round", "order", "case", "cli_s", "MiB_per_s", "before_head_ms", "head_ms",
          "head_to_get_ms", "get_span_ms", "after_get_ms", "requests", "ranges",
          "first_get_bytes", "sync_s", "cmp"]


@contextmanager
def observe():
    # Keep trace data in memory and extract only timings and counts for this file.
    cmd = [ROOT / "bin/mc", "-C", STATE / "mc", "--json", "admin", "trace",
           "--call", "s3", "bench"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
        output = pool.submit(proc.stdout.read)
        try:
            time.sleep(.45)
            if proc.poll() is not None:
                raise RuntimeError("MinIO trace could not start")
            yield output
        finally:
            time.sleep(.25)
            proc.terminate()
            proc.wait(timeout=10)


def phases(raw, start, end, size):
    decoder = json.JSONDecoder()
    pos = 0
    calls = []
    while pos < len(raw):
        if raw[pos].isspace():
            pos += 1
            continue
        d, pos = decoder.raw_decode(raw, pos)
        if d["path"] != "/" + KEY or d["api"] not in ("s3.GetObject", "s3.HeadObject"):
            continue
        if d["statusCode"] not in (200, 206):
            raise RuntimeError("Unsuccessful request in MinIO trace")
        stamp, _, sub = d["time"].rstrip("Z").partition(".")
        when = datetime.fromisoformat(stamp + "+00:00").timestamp() + float("0." + sub)
        calls.append((when, when + d["duration"] / 1e9, d))
    gets = sorted([c for c in calls if c[2]["api"] == "s3.GetObject"], key=lambda x: x[0])
    heads = [c for c in calls if c[2]["api"] == "s3.HeadObject"]
    if not gets or sum(c[2]["callStats"]["tx"] for c in gets) != size:
        raise RuntimeError(f"Incomplete trace. Received {len(gets)} downloads")
    first = gets[0][0]
    last = max(c[1] for c in gets)
    if heads:
        head = max(heads, key=lambda x: x[1])
        pre = [head[0] - start, head[1] - head[0], first - head[1]]
    else:
        pre = [None, None, None]  # Prefix listing in batch mode can replace HEAD.
    timings = [*pre, last - first, end - last]
    return [*["" if t is None else round(t * 1000, 3) for t in timings],
            len(gets), sum(c[2]["statusCode"] == 206 for c in gets), gets[0][2]["callStats"]["tx"]]


def command(name, tmp, target, cfg):
    flags, config = CASES[name]
    if name == "mc":
        return copy_command("mc", KEY, target, False, tmp)
    original = STATE / "obsutilconfig"
    if config:
        # obsutil's locally encrypted keys are tied to the configuration directory.
        settings = dict(line.split("=", 1) for line in original.read_text().splitlines()
                        if "=" in line)
        settings.update(config)
        cfg.write_text("".join(f"{k}={v}\n" for k, v in settings.items()))
    else:
        cfg = original
    if name == "batch":
        return [ROOT / "bin/obsutil", "cp", f"obs://{BUCKET}/obsutil/", target.parent,
                f"-config={cfg}", f"-cpd={tmp}/checkpoints", f"-tempFileDir={tmp}",
                f"-o={tmp}/logs", *flags]
    if name == "record":
        flags = [*flags, f"-o={tmp}/logs"]
    return [ROOT / "bin/obsutil", "cp", f"obs://{BUCKET}/{KEY}", target,
            f"-config={cfg}", f"-cpd={tmp}/checkpoints", *flags]


def run_trial(name, size):
    with TemporaryDirectory(dir=STATE / "tmp") as work, NamedTemporaryFile(dir=STATE) as cfg:
        tmp = Path(work)
        path = tmp / "lineitem.parquet"
        cmd = command(name, tmp, path, Path(cfg.name))
        with observe() as output:
            start = time.time()
            t0 = time.perf_counter()
            result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=120, text=True)
            seconds = time.perf_counter() - t0
            end = time.time()
        if result.returncode or not path.is_file():
            raise RuntimeError(result.stdout[-1000:])
        t0 = time.perf_counter()
        with path.open("rb+") as f:
            os.fdatasync(f.fileno())
        sync = time.perf_counter() - t0
        subprocess.run(["cmp", "--silent", SOURCE, path], check=True)
        stats = phases(output.result(), start, end, size)
        return [name, round(seconds, 6), round(size / 2**20 / seconds, 2), *stats,
                round(sync, 6), "ok"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES,
                        default=["obs", "batch", "v2", "direct", "mc"])
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use a positive number of rounds")
    size = SOURCE.stat().st_size
    objects = s3_client().list_objects_v2(Bucket=BUCKET, Prefix="obsutil/")["Contents"]
    if [(o["Key"], o["Size"]) for o in objects if o["Size"]] != [(KEY, size)]:
        raise ValueError("Check object size and contents of the benchmark prefix")
    with args.output.open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(FIELDS)
        print(*FIELDS, flush=True)
        for i in range(args.rounds):
            order = args.cases if i % 2 == 0 else args.cases[::-1]
            for j, name in enumerate(order):
                row = [i + 1, j + 1, *run_trial(name, size)]
                writer.writerow(row)
                out.flush()
                print(*row, flush=True)


if __name__ == "__main__":
    main()
