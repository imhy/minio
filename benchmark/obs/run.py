"""Measure both CLIs against a single local MinIO, including cross-client reads."""
import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

import boto3
from botocore.config import Config
from configure import BUCKET, ENDPOINT, REFERENCE, ROOT, STATE

SOURCE = ROOT / "data/lineitem.parquet"
CLIENTS = ("obsutil", "mc")
COLUMNS = ["round", "order", "utc", "client", "direction", "uploaded_by", "bytes",
           "seconds", "MiB_per_s", "post_download_sync_s", "etag", "check"]


def s3_client():
    creds = dict(line.split("=", 1) for line in (STATE / "credentials.env").read_text().splitlines())
    return boto3.client("s3", endpoint_url=ENDPOINT, region_name="us-east-1",
                        aws_access_key_id=creds["MINIO_ROOT_USER"],
                        aws_secret_access_key=creds["MINIO_ROOT_PASSWORD"],
                        config=Config(signature_version="s3v4", proxies={},
                                      s3={"addressing_style": "path"}))


def copy_command(client, key, local, upload, tmp):
    if client == "obsutil":
        remote = f"obs://{BUCKET}/{key}"
        cmd = [ROOT / "bin/obsutil", "cp"]
        options = [f"-config={STATE}/obsutilconfig", f"-cpd={tmp}/checkpoints"]
    else:
        remote = f"bench/{BUCKET}/{key}"
        cmd = [ROOT / "bin/mc", "-C", STATE / "mc", "--quiet", "cp"]
        options = []
    pair = [local, remote] if upload else [remote, local]
    return [*cmd, *pair, *options]


def transfer(s3, client, owner, upload, size):
    key = f"{owner}/lineitem.parquet"
    with TemporaryDirectory(dir=STATE / "tmp") as tmp:
        path = SOURCE if upload else Path(tmp) / "lineitem.parquet"
        cmd = copy_command(client, key, path, upload, tmp)
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        start = time.perf_counter()
        cp = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            timeout=300)
        elapsed = time.perf_counter() - start
        if cp.returncode:
            raise RuntimeError(cp.stdout[-1600:])
        # Verify the exact remote length and both clients' downloads outside the timer.
        sync = ""
        if not upload:
            start = time.perf_counter()
            with path.open("rb+") as f:
                os.fdatasync(f.fileno())
            sync = f"{time.perf_counter() - start:.6f}"
            subprocess.run(["cmp", "--silent", SOURCE, path], check=True)
        head = s3.head_object(Bucket=BUCKET, Key=key)
        if head["ContentLength"] != size:
            raise ValueError(f"{key} has wrong size: {head['ContentLength']}")
        return [now, client, "upload" if upload else "download", owner, size,
                f"{elapsed:.6f}", f"{size / 2**20 / elapsed:.3f}", sync,
                head["ETag"].strip('"'), "HEAD" if upload else "HEAD+cmp"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--output", type=Path, default=ROOT / "results/transfers.csv")
    args = parser.parse_args()
    if args.rounds < 2 or args.rounds % 2:
        parser.error("Use an even number of measured rounds for balanced ordering.")
    size = SOURCE.stat().st_size
    dataset = json.loads((REFERENCE / "dataset.json").read_text())
    if size != dataset["bytes"] or dataset["rows"] != 50_000_000:
        raise ValueError("Check input dataset")
    s3 = s3_client()
    s3.head_bucket(Bucket=BUCKET)
    with args.output.open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(COLUMNS)
        for i in range(args.rounds + 1):  # Exclude warm-up round 0 from the summary.
            clients = CLIENTS if i % 2 else CLIENTS[::-1]
            plan = [(c, c, True) for c in clients]
            for owner in clients:
                readers = CLIENTS if (i + CLIENTS.index(owner)) % 2 else CLIENTS[::-1]
                plan.extend((reader, owner, False) for reader in readers)
            for order, task in enumerate(plan, 1):
                row = [i, order, *transfer(s3, *task, size)]
                writer.writerow(row)
                out.flush()
                print(*row[:10], flush=True)


if __name__ == "__main__":
    main()
