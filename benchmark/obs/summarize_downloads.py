"""Summarize elapsed times and trace phases from diagnose_download.py."""
import argparse
import csv
import json
import os
from collections import defaultdict
from pathlib import Path
from statistics import median

from configure import REFERENCE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    size = int(json.loads((REFERENCE / "dataset.json").read_text())["bytes"])
    groups = defaultdict(list)
    with args.input.open(newline="") as src:
        for row in csv.DictReader(src):
            if row["cmp"] != "ok":
                raise ValueError("A download did not match the source")
            groups[row["case"]].append(row)
    if not groups:
        raise ValueError("No measurements")
    print("# Download comparison\n")
    print("Medians across verified copies of the same object. GET time includes concurrent ranges once.\n")
    print("| Case | Runs | GETs | Before GET (s) | GET time (s) | CLI (s) | MiB/s | MiB/s with flush |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for mode, rows in groups.items():
        seconds = [float(r["cli_s"]) for r in rows]
        spans = [float(r["get_span_ms"]) / 1000 for r in rows]
        before = [t - span - float(r["after_get_ms"]) / 1000
                  for r, t, span in zip(rows, seconds, spans)]
        rates = [float(r["MiB_per_s"]) for r in rows]
        flushed = [size / 2**20 / (t + float(r["sync_s"])) for r, t in zip(rows, seconds)]
        counts = ", ".join(sorted({r["requests"] for r in rows}))
        print(f"| {mode} | {len(rows)} | {counts} | {median(before):.3f} | {median(spans):.3f} | "
              f"{median(seconds):.3f} | {median(rates):,.1f} | {median(flushed):,.1f} |")
    guide = os.path.relpath(REFERENCE.parent / "REPRODUCE.md", args.input.parent)
    print(f"\n[Raw measurements]({args.input.name}) · [Case settings]({guide})")


if __name__ == "__main__":
    main()
