# Reproduce the OBS and S3 benchmark

Run from [benchmark/obs/](../../benchmark/obs/) after [starting MinIO and configuring both clients](README.md). The [machine-readable configuration](results/configuration.json) records the local server, tools, dataset and test cases.

## Reference measurements

The original transfer benchmark used one warm-up and six measured rounds on loopback. The download investigation used four separate traced rounds against one object. Keep these two samples separate.

| Measurement | obsutil MiB/s | mc MiB/s | Evidence |
|---|---:|---:|---|
| Upload | 404.1 | 327.5 | [Report](results/report.md) · [42 transfers including warm-up](results/transfers.csv) |
| Download | 826.0 | 1,175.8 | [Original transfers](results/transfers.csv) |
| Download with local flush | 400.9 | 475.9 | [Report](results/report.md) |
| Traced download, normal command | 839.3 | 1,199.7 | [20 downloads](results/download-analysis.csv) |
| Traced download, filtered OBS batch | 1,580.9 | 1,199.7 | [Explanation](results/download-analysis.md) |

On this host obsutil 5.8.9 took about a second between HEAD and its first range GET in the normal command. Switching to S3 V2 signing kept the delay. Filtered batch mode transferred the same 199 ranges without the pause. The comparison reflects the clients, cache and storage on this host. Other systems can give different rates.

## One-command reproduction

**Run in a dedicated bucket.** The baseline repeatedly replaces `obs://lineitem/obsutil/lineitem.parquet` and `s3://lineitem/mc/lineitem.parquet` on the local endpoint. The original reports and raw data stay intact. To preserve other objects at either key, use a separate clone and port.

Allow roughly 35 GiB of free space for the source, stored copies, scratch download and delayed cleanup of overwritten parts. The exact peak depends on cleanup timing. A full run transfers about 126 GiB over loopback including warm-ups and additional checks. Close competing jobs if you need comparable measurements.

```bash
./start.sh
./reproduce.sh all
```

The [benchmark script](../../benchmark/obs/reproduce.sh) generates missing data and verifies the row count, schema and SHA-256 against [dataset.json](results/dataset.json). It stops if an existing file differs. New files go under `benchmark/obs/results/` with a UTC timestamp and process ID. Each transfer group produces a raw CSV and a Markdown table. The original generator [log](results/generation.log) and [post-restart verification](results/restart-verification.txt) are also preserved.

| Command | Work performed |
|---|---|
| `./reproduce.sh data` | Generate missing input and check the file locally |
| `./reproduce.sh baseline` | Warm up, alternate upload order and cross-read both objects |
| `./reproduce.sh downloads` | Trace four rounds against the existing OBS upload |
| `./reproduce.sh options` | Run the ten individual option checks once |
| `BASELINE_ROUNDS=2 DOWNLOAD_ROUNDS=1 ./reproduce.sh all` | Short validation with the same full-size file |

Use an even baseline round count of at least two. The download tests require the baseline object, permission for `mc admin trace` and no unrelated files under `obsutil/`. Keep other readers of that object idle during tracing. The test scripts use a separate process for each CLI call.

## Check the saved results without transferring data

```bash
saved=../../docs/obs/results
./.venv/bin/python summarize.py "$saved/transfers.csv"
./.venv/bin/python summarize_downloads.py "$saved/download-analysis.csv"
./.venv/bin/python summarize_downloads.py "$saved/download-options.csv"
```

[run.py](../../benchmark/obs/run.py) times each copy from launch to successful exit using a monotonic clock. For every round each CLI uploads once, then both CLIs read both objects. Each download has a fresh path. Each object length is checked using S3 HEAD. Every download is flushed with `fdatasync` and compared byte for byte with `cmp` outside the CLI timer. The flush column adds that elapsed time per download. Multipart ETags can differ for identical data. No system caches are cleared.

Throughput is `bytes / 1048576 / seconds`. The reports take the median of the individual rates. `mc` uses `--quiet cp` with default multipart settings. OBS uses `cp` with automatic part size, five workers and progress disabled. The original upload part counts were 112 with mc and 199 with obsutil.

## Download case settings

[diagnose_download.py](../../benchmark/obs/diagnose_download.py) reads `obs://lineitem/obsutil/lineitem.parquet` and records request counts and timing fields from MinIO. The GET interval spans the first request to the last response, counting overlapping work once. A blank HEAD field is expected when batch listing supplies object metadata. The test order reverses in alternate rounds.

| CSV case | Change from the native OBS single-file command |
|---|---|
| `obs` | `signature=obs`, no transfer overrides |
| `batch` | Prefix `obs://lineitem/obsutil/` with `-r -f -flat -include=obsutil/lineitem.parquet` |
| `v2` | Same obsutil binary with `signature=v2` |
| `direct` | `-threshold=2147483648` gives one GET for this file, without resumable transfer |
| `mc` | MinIO Client with `bench/lineitem/obsutil/lineitem.parquet`, S3 V4 |
| `progress` | `showProgressBar=true` |
| `parallel8` | `-p=8` |
| `part64` | `-ps=67108864` |
| `buffer1` | `writeBufferIoSize=1048576` |
| `record` | `-fr` for a result file |

See the [individual checks](results/download-options.csv) and [Huawei download parameters](https://support.huaweicloud.com/intl/en-us/utiltg-obs/obs_11_0018.html). To repeat only selected cases, choose a new CSV name.

```bash
out="results/selected-$(date +%s).csv"
./.venv/bin/python diagnose_download.py "$out" --rounds 4 --cases obs batch mc
./.venv/bin/python summarize_downloads.py "$out"
```

## Reference inputs and tool versions

The [Rust generator](../../benchmark/obs/generator/src/main.rs) reads the first 50,000,000 lineitem rows from one TPC-H scale-factor-10 stream. It writes one 1,876,064,154-byte Snappy Parquet file with 16 columns and 100 row groups. The benchmark measures file transfers. It runs no TPC-H queries.

Verify the checked-in results and generator inputs without running the server. Then generate the data locally and check it against the reference. The second command needs [setup.sh](../../benchmark/obs/setup.sh) first.

```bash
(cd ../../docs/obs && sha256sum --quiet -c results/SHA256SUMS)
./reproduce.sh data
```

The generator refuses to replace an existing file. To compare a second generation, use a fresh path.

```bash
scratch=$(mktemp -d "$PWD/data/rebuild.XXXXXXXX")
./bin/generate-lineitem "$scratch/lineitem.parquet"
cmp data/lineitem.parquet "$scratch/lineitem.parquet"
```

The original benchmark used the first OBS implementation (`3cd686b9d`) on top of upstream `7aac2a2c5`. The current setup builds the server from your checkout. Build flags, client versions and original binary hashes are in [configuration.json](results/configuration.json). Build paths and Git metadata can affect executable hashes.

- [setup.sh](../../benchmark/obs/setup.sh) builds MinIO with `CGO_ENABLED=0` and `-tags kqueue` and pins [mc](https://github.com/minio/mc/releases/tag/RELEASE.2025-08-13T08-35-41Z) to revision `7394ce0dd2a8`.
- [Huawei's download](https://support.huaweicloud.com/utiltg-obs/obs_11_0003.html) uses a moving `current` URL. If its digest changes, put the original verified 5.8.9 Linux AMD64 archive at `tools/obsutil_linux_amd64.tar.gz` and rerun setup. The script checks SHA-256 before extraction.
- Cargo uses [Cargo.lock](../../benchmark/obs/generator/Cargo.lock) and Python uses [requirements.txt](../../benchmark/obs/requirements.txt). The generated client configurations, test storage, input file and timestamped results stay local.
