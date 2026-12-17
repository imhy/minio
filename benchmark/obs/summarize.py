"""Validate the full set of uploads and cross-reads, then print a Markdown comparison."""
import argparse
from collections import Counter
import csv
import os
from pathlib import Path
from statistics import median

from configure import REFERENCE

CLIENTS = ("obsutil", "mc")


def read_rounds(path, rounds):
    with path.open(newline="") as src:
        rows = list(csv.DictReader(src))
    size = int(rows[0]["bytes"])
    for i in range(rounds + 1):
        block = [row for row in rows if int(row["round"]) == i]
        expected = [(c, "upload", c) for c in CLIENTS]
        expected += [(c, "download", owner) for c in CLIENTS for owner in CLIENTS]
        actual = [(r["client"], r["direction"], r["uploaded_by"]) for r in block]
        if Counter(actual) != Counter(expected):
            raise ValueError(f"Missing or duplicated transfers in round {i}")
        tags = {r["client"]: r["etag"] for r in block if r["direction"] == "upload"}
        for r in block:
            check = "HEAD+cmp" if r["direction"] == "download" else "HEAD"
            if r["check"] != check or int(r["bytes"]) != size or r["etag"] != tags[r["uploaded_by"]]:
                raise ValueError(f"Verification failed in round {i}")
    if len(rows) != (rounds + 1) * 6:
        raise ValueError("Unexpected number of transfers")
    return [r for r in rows if int(r["round"]) > 0]


def metrics(rows, client, sync=False):
    selected = [r for r in rows if r["client"] == client]
    times = [float(r["seconds"]) + (float(r["post_download_sync_s"]) if sync else 0)
             for r in selected]
    rates = [int(selected[0]["bytes"]) / 2**20 / t for t in times]
    return median(rates), median(times), min(rates), max(rates), len(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?", default=REFERENCE / "transfers.csv")
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    rows = read_rounds(args.input, args.rounds)
    uploads = [r for r in rows if r["direction"] == "upload"]
    downloads = [r for r in rows if r["direction"] == "download"]
    size = int(rows[0]["bytes"])
    print("# MinIO transfer benchmark\n")
    print(f"{size:,} bytes per transfer. {args.rounds} measured rounds after one warm-up. "
          f"All {len(downloads)} measured downloads matched the input byte for byte.\n")
    print("| Operation | Client | Runs | Median seconds | Median MiB/s | Min–max MiB/s |")
    print("|---|---|---:|---:|---:|---:|")
    differences = []
    for label, group, sync in [("Upload", uploads, False), ("Download", downloads, False),
                               ("Download + local flush", downloads, True)]:
        rates = {}
        for client in CLIENTS:
            rate, seconds, lo, hi, count = metrics(group, client, sync)
            rates[client] = rate
            print(f"| {label} | {client} | {count} | {seconds:.3f} | {rate:,.1f} | {lo:,.1f}–{hi:,.1f} |")
        slow, fast = sorted(CLIENTS, key=rates.get)
        gain = 100 * (rates[fast] / rates[slow] - 1)
        differences.append(f"- **{label}** — {fast} had {gain:.1f}% higher median throughput than {slow}.")
    print("\n" + "\n".join(differences))
    print("\n## Median download throughput by object\n")
    print("| Uploaded by | Upload parts | obsutil MiB/s | mc MiB/s |")
    print("|---|---:|---:|---:|")
    for owner in CLIENTS:
        group = [r for r in downloads if r["uploaded_by"] == owner]
        parts = sorted({r["etag"].split("-")[-1] for r in group})
        obs, mc = (metrics(group, c)[0] for c in CLIENTS)
        print(f"| {owner} | {', '.join(parts)} | {obs:,.1f} | {mc:,.1f} |")
    print("\nTimings cover CLI launch through exit on local HTTP loopback. "
          "The flush row adds the measured fdatasync time to each download before computing medians. "
          "Verification is excluded. Transfers are sequential and client order alternates. "
          "Linux caches remain enabled. Results reflect both client defaults and local storage.\n")
    guide = os.path.relpath(REFERENCE.parent / "README.md", args.input.parent)
    print(f"See the [method and commands]({guide}) and [raw timings]({args.input.name}).")


if __name__ == "__main__":
    main()
