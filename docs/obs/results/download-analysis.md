# Why obsutil took longer to download lineitem.parquet

**The main delay came from obsutil 5.8.9's single-file multipart download code.** The client spent about one second waiting after the metadata check, before requesting the first byte of object data. The same wait occurred when obsutil signed requests using S3 V2. The evidence supports changing the client invocation and keeping MinIO's OBS implementation and configuration as they are.

## Paired measurements

Each row shows the median of four downloads of the same 1,876,064,154-byte object. The order reversed each round. The [20 timed downloads](download-analysis.csv) all passed byte-for-byte comparison. This follow-up used one object and MinIO request tracing. The [original benchmark](report.md) used two objects.

| Client and mode | GETs | Launch to first GET | First GET to last response | Total CLI | MiB/s | MiB/s including local flush |
|---|---:|---:|---:|---:|---:|---:|
| obsutil, native OBS | 199 | 1.151 s | 0.970 s | 2.132 s | 839.3 | 423.8 |
| obsutil, S3 V2 | 199 | 1.154 s | 0.965 s | 2.127 s | 841.1 | 433.6 |
| obsutil, native OBS, filtered batch | 199 | 0.154 s | 0.970 s | 1.132 s | 1,580.9 | 556.8 |
| obsutil, native OBS, direct | 1 | 0.157 s | 1.679 s | 1.840 s | 972.4 | 458.2 |
| mc, S3 V4 | 1 | 0.023 s | 1.463 s | 1.491 s | 1,199.7 | 489.9 |

The GET interval measures parallel requests by elapsed time. The CLI timer includes startup and finalization. The final column adds `fdatasync` per download. All tests used HTTP on the same host with Linux caching enabled. The advantage of parallel reads can vary with hardware, object size and network conditions.

## Evidence

- MinIO answered native OBS `HEAD` in a median 0.45 ms. The next request arrived 1,002 ms later. Both OBS download modes then fetched 199 ranges, mostly 9 MiB each, in essentially the same time.
- In an isolated system call trace, sizing the temporary file with `ftruncate` took 22 microseconds. A separate Go stack sample during the pause showed `prepareDownloadFileCheckpoint` waiting in `HintV2.End` (`hint.go:63`). A helper in `hint.go:111` was sleeping. This points to a wait for a progress message to finish. These probes were separate from timed runs.
- In [individual option tests](download-options.csv), eight workers, 64 MiB parts, a 1 MiB write buffer, displaying the progress bar and forcing a result record all retained the pause. The 64 MiB setting reduced the GET count to 28. One preliminary ordinary OBS download skipped the wait, so it can vary. All four ordinary OBS trials in the paired test incurred it.
- A 2 GiB threshold bypassed multipart mode for this file. Direct downloads lose resumability. Filtered batch mode kept multipart transfers and skipped the pause in all four trials. It requires permission to list the prefix. See [Huawei's download options](https://support.huaweicloud.com/intl/en-us/utiltg-obs/obs_11_0018.html).

## Reproduce from benchmark/obs

After [running the baseline](../REPRODUCE.md), use a fresh destination and filter the prefix to the single object. The downloaded file is `$dest/lineitem.parquet`.

```bash
dest=$(mktemp -d "$PWD/data/obs.XXXXXX")
./bin/obsutil cp obs://lineitem/obsutil/ "$dest/" -r -f -flat \
    -include=obsutil/lineitem.parquet -config="$PWD/.state/obsutilconfig" \
    -cpd="$dest/checkpoints" -o="$dest/logs"
cmp "$dest/lineitem.parquet" data/lineitem.parquet
```

Run the [diagnostic script](../../../benchmark/obs/diagnose_download.py) with the local benchmark server running. The script uses `mc admin trace`, retains only request counts and timing fields, and deletes temporary downloads after comparison.

```bash
./.venv/bin/python diagnose_download.py "results/check-$(date +%s).csv"
```
