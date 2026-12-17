# MinIO transfer benchmark

1,876,064,154 bytes per transfer. 6 measured rounds after one warm-up. All 24 measured downloads matched the input byte for byte.

| Operation | Client | Runs | Median seconds | Median MiB/s | Min–max MiB/s |
|---|---|---:|---:|---:|---:|
| Upload | obsutil | 6 | 4.428 | 404.1 | 399.8–407.4 |
| Upload | mc | 6 | 5.463 | 327.5 | 318.7–337.6 |
| Download | obsutil | 12 | 2.166 | 826.0 | 746.0–844.5 |
| Download | mc | 12 | 1.522 | 1,175.8 | 878.0–1,209.4 |
| Download + local flush | obsutil | 12 | 4.462 | 400.9 | 388.5–442.0 |
| Download + local flush | mc | 12 | 3.760 | 475.9 | 416.5–505.2 |

- **Upload** — obsutil had 23.4% higher median throughput than mc.
- **Download** — mc had 42.3% higher median throughput than obsutil.
- **Download + local flush** — mc had 18.7% higher median throughput than obsutil.

## Median download throughput by object

| Uploaded by | Upload parts | obsutil MiB/s | mc MiB/s |
|---|---:|---:|---:|
| obsutil | 199 | 832.8 | 1,152.5 |
| mc | 112 | 825.2 | 1,185.2 |

Timings cover CLI launch through exit on local HTTP loopback. The flush row adds the measured fdatasync time to each download before computing medians. Verification is excluded. Transfers are sequential and client order alternates. Linux caches remain enabled. Results reflect both client defaults and local storage.

See the [method and commands](../README.md) and [raw timings](transfers.csv).
