# Use Huawei OBS and S3 with MinIO

The `obs-mock` branch serves both APIs from one local MinIO instance. An object written as `obs://lineitem/my_data` is immediately available as `s3://lineitem/my_data`. The MinIO Client calls it `bench/lineitem/my_data`.

[Docker example](#docker-example) · [Start the host benchmark](#1-build-the-tools) · [Configure AK/SK](#2-choose-test-credentials) · [Service configuration](#service-creation-and-configuration) · [Try both clients](#4-test-both-clients) · [Run the benchmark](#5-reproduce-the-benchmark) · [Optimized download](#try-the-faster-obs-download) · [Stop MinIO](#6-stop-or-restart-minio)

## Docker example

From the repository root, build this checkout and start MinIO behind Toxiproxy with Docker Compose. Repeat the command after changing Go code.

```bash
docker compose -f examples/obs/toxiproxy/compose.yaml up -d --build --wait
```

Use `http://localhost:29000` for both clients. The local AK and SK default to `minioadmin`. See the [Alpine image build](TOXIPROXY.md#how-the-image-is-built) and [network test guide](TOXIPROXY.md#start-the-stack) for custom credentials, transfers, latency, bandwidth limits and outages.

Run `docker compose -f examples/obs/toxiproxy/compose.yaml down` to stop the stack and keep its volume. The host benchmark below uses port 19000, separate credentials and its own data directory.

## Where to find the files

| Location | Contents |
|---|---|
| [benchmark/obs](../../benchmark/obs/) | Setup, startup, Rust data generator and benchmark scripts |
| [examples/obs](../../examples/obs/) | Python URI helper and OBS/S3 read-write example |
| [examples/obs/toxiproxy](../../examples/obs/toxiproxy/) | Alpine Dockerfile, Compose stack and proxy configuration |
| [tests/obs](../../tests/obs/) | Interoperability and network fault tests |
| [internal/obs](../../internal/obs/) | Signing rules, header translation and Go unit tests |
| [cmd/obs-middleware.go](../../cmd/obs-middleware.go) | MinIO authentication and request handling |
| [docs/obs/results](results/) | Reference configuration, measurements and checksums |

## Saved results

### Standard and optimized downloads

The [December 17, 2026 rerun](results/download-rerun.csv) compared four downloads per mode of the same **50,000,000-row TPC-H lineitem Parquet object** (1.75 GiB, Snappy). Clients and MinIO ran on the same host over HTTP loopback with Linux caching enabled. Every download matched the source byte for byte.

| Mode | Time to first GET | CLI time | MiB/s | MiB/s with disk flush |
|---|---:|---:|---:|---:|
| obsutil, standard | 1.153 s | 2.113 s | 846.7 | 416.7 |
| **obsutil, filtered batch** | **0.153 s** | **1.097 s** | **1,630.7** | **515.1** |
| mc, S3 V4 | 0.023 s | 1.480 s | 1,208.6 | 462.0 |

Values are medians. CLI time runs from launch to exit. The last column also includes the time to flush each download to disk with `fdatasync`.

The [filtered batch command](#try-the-faster-obs-download) delivered **92.6% higher throughput** than standard obsutil before disk flush. Both OBS modes issued 199 range GETs. Standard obsutil 5.8.9 waited about one second between HEAD and the first GET. Batch mode listed the prefix and avoided that wait. This changes how the CLI downloads the file. MinIO settings and Python SDK behavior stay the same.

### Original upload and download baseline

The [original baseline](results/report.md) used the same file in six measured rounds. Each client uploaded its own copy and downloaded both copies using standard commands. All 24 measured downloads matched the input byte for byte.

| Operation | obsutil median MiB/s | mc median MiB/s |
|---|---:|---:|
| Upload | 404.1 | 327.5 |
| Download | 826.0 | 1,175.8 |
| Download including local disk flush | 400.9 | 475.9 |

- [Raw transfers](results/transfers.csv) · [Original download analysis](results/download-analysis.md) · [Original paired timings](results/download-analysis.csv) · [Option checks](results/download-options.csv)
- [Saved configuration](results/configuration.json) · [Dataset and SHA-256](results/dataset.json) · [Test methodology](REPRODUCE.md)

## 1. Build the tools

Use Bash on Linux x86-64. The reference build used Go 1.24.13, Rust 1.98.1 with Cargo and Python 3.10 with venv and development headers. Install a C compiler, curl, OpenSSL, tar, util-linux and GNU diffutils. Setup downloads dependencies.

From a new checkout, run the following commands. If you already have this branch, start with `cd benchmark/obs` from the repository root.

```bash
git clone --branch obs-mock https://github.com/imhy/minio.git
cd minio/benchmark/obs
./setup.sh
```

Run all remaining commands from **`benchmark/obs/`**. [setup.sh](../../benchmark/obs/setup.sh) builds the server from this checkout, builds mc and the Rust generator, verifies the Huawei obsutil archive and installs Python dependencies into `.venv/`. Executables are in `bin/`.

## 2. Choose test credentials

**For a quick test, skip to step 3.** First startup generates an access key (AK) and secret key (SK) in `.state/credentials.env`. Both CLIs use this pair automatically. Step 4 shows how to pass it to the Python SDKs.

MinIO verifies signed requests even in mock mode. You can choose a test pair on the server. Clients cannot supply arbitrary credentials. These responses were verified on both APIs for a private bucket.

| Client credentials | Result |
|---|---|
| Configured AK and matching SK with listing permission | HTTP 200 |
| Unknown AK | HTTP 403 `InvalidAccessKeyId` |
| Recognized AK and wrong SK | HTTP 403 `SignatureDoesNotMatch` |

**Optional custom pair, before first startup only.** This example sets the AK to `obsdemo` and generates a random SK. It refuses to overwrite an existing credentials file. To use an existing test pair, set `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` in that private file before startup. Use plain alphanumeric values for this shell-based example.

```bash
(
  umask 077
  mkdir -p .state
  set -o noclobber
  printf 'MINIO_ROOT_USER=obsdemo\nMINIO_ROOT_PASSWORD=%s\n' \
    "$(openssl rand -hex 24)" > .state/credentials.env
)
```

Keep `.state/` private. The benchmark uses local administrator credentials for bucket creation and request tracing. Give applications scoped MinIO credentials. Never commit secrets.

## 3. Start MinIO and verify the endpoint

```bash
./start.sh
./bin/obsutil version
```

Expect `MinIO ready at http://localhost:19000` and obsutil version 5.8.9. Running `obsutil version` once initializes its default configuration and avoids a first-use credentials warning. The examples still pass the benchmark configuration explicitly.

### Service creation and configuration

`minio-obs-benchmark.service` runs the local MinIO server for OBS and S3 clients. It stays in the background while your user session is active. Start the [benchmark workload](#5-reproduce-the-benchmark) separately.

1. [`start.sh`](../../benchmark/obs/start.sh) checks whether the unit is already active. If needed, it calls `systemd-run --user` with `--collect` and `--property=Type=exec`. It sets the working directory to `benchmark/obs/`, passes `BENCH_PORT` and launches [`serve.sh`](../../benchmark/obs/serve.sh). The unit is temporary and does not start at boot.
2. `serve.sh` loads or generates credentials, saves the port and process ID, and starts `./bin/minio server --address "127.0.0.1:$port" "$PWD/minio-data"`.
3. `start.sh` checks the process ID, working directory, readiness and OBS version response. On first startup, [`configure.py`](../../benchmark/obs/configure.py) creates the `lineitem` bucket and configures both clients.

| Setting | Source and behavior |
|---|---|
| Address and port | Loopback only. `BENCH_PORT` overrides `.state/port`. The first run defaults to `19000`. |
| Credentials | `.state/credentials.env` supplies `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD`. Keep this file private. |
| OBS and DNS | `serve.sh` sets `MINIO_OBS_COMPAT=on` and `MINIO_DOMAIN=localhost` for native signing and bucket subdomains. |
| Console and updates | `serve.sh` sets `MINIO_BROWSER=off` and `MINIO_UPDATE=off`. |
| Clients | `.state/obsutilconfig` uses OBS signing. `.state/mc/` stores the S3 V4 alias `bench`. |
| Storage | `minio-data/` holds objects. `.state/serve.lock` prevents two servers from using this directory at once. |

To choose a different port, run `BENCH_PORT=19100 ./start.sh`. [Stop the current instance](#6-stop-or-restart-minio) first if it uses the same working directory. Subsequent starts reuse the saved port.

Without a systemd user session, run `./serve.sh` in one terminal. In a second terminal, run the checks below and then `./.venv/bin/python configure.py`.

### Verify the endpoint

```bash
port=$(cat .state/port)
getent ahostsv4 lineitem.localhost
curl --noproxy '*' -fsSI "http://127.0.0.1:$port/minio/health/ready"
curl --noproxy '*' -fsSI "http://lineitem.localhost:$port/?apiversion"
```

Look for `127.0.0.1`, HTTP 200 and `X-Obs-Api: 3.0`. If bucket DNS fails, map `lineitem.localhost` to `127.0.0.1` in your local resolver. Give the Huawei SDK the DNS endpoint `http://localhost:19000`, adjusted to your port. It can fall back to S3 V2 when given an IP address.

## 4. Test both clients

### Python SDKs

Load the generated credentials in a subshell so they stay local to the example.

```bash
(
  source .state/credentials.env
  export MINIO_ENDPOINT="http://localhost:$(cat .state/port)"
  export MINIO_ACCESS_KEY="$MINIO_ROOT_USER" MINIO_SECRET_KEY="$MINIO_ROOT_PASSWORD"
  export MINIO_BUCKET=lineitem
  unset MINIO_SESSION_TOKEN
  ./.venv/bin/python ../../examples/obs/sdk_example.py
  ./.venv/bin/python ../../examples/obs/obs_client.py --native ls 'obs://lineitem/*'
)
```

Expect `S3 verified` and `OBS verified`. The [example](../../examples/obs/sdk_example.py) writes with the Huawei SDK, reads with boto3, then reverses direction and removes its temporary object. The [URI helper](../../examples/obs/obs_client.py) prints nothing for an empty bucket. See the [protocol guide](COMPATIBILITY.md) for put, get, listing and authentication tests.

### Upload with OBS and download with S3

Run both CLI examples in the same shell. Each uses a fresh key. `cmp` prints nothing when the files match.

```bash
cfg="$PWD/.state/obsutilconfig"
demo=$(mktemp -d "$PWD/.state/tmp/demo.XXXXXXXX")
key=$(basename "$demo")
printf 'hello from OBS\n' >"$demo/input.txt"
./bin/obsutil cp "$demo/input.txt" "obs://lineitem/$key-obs.txt" \
    -config="$cfg" -cpd="$demo/parts"
./bin/mc -C .state/mc cp "bench/lineitem/$key-obs.txt" "$demo/from-obs.txt"
cmp "$demo/input.txt" "$demo/from-obs.txt"
```

### Upload with S3 and download with OBS

```bash
printf 'hello from S3\n' >"$demo/s3.txt"
./bin/mc -C .state/mc cp "$demo/s3.txt" "bench/lineitem/$key-s3.txt"
./bin/obsutil cp "obs://lineitem/$key-s3.txt" "$demo/from-s3.txt" \
    -config="$cfg" -cpd="$demo/parts"
cmp "$demo/s3.txt" "$demo/from-s3.txt"
```

Both lists should show both keys. For obsutil, list a prefix with a trailing slash. It treats `*` literally.

```bash
./bin/obsutil ls obs://lineitem/ -config="$PWD/.state/obsutilconfig"
./bin/mc -C .state/mc ls --recursive bench/lineitem/
```

Optionally remove just the two example objects in the same shell.

```bash
./bin/mc -C .state/mc rm "bench/lineitem/${key:?}-obs.txt" "bench/lineitem/$key-s3.txt"
```

## 5. Reproduce the benchmark

Allow about **35 GiB free disk space**. This command generates and verifies the 50-million-row file, runs the baseline, traces downloads and tests client options. It replaces the two benchmark keys `obsutil/lineitem.parquet` and `mc/lineitem.parquet` in `lineitem`.

```bash
./reproduce.sh all
```

New CSV and Markdown reports appear in `benchmark/obs/results/` with a UTC timestamp. The [saved results](results/) stay in `docs/obs/results/`. For a shorter run use `BASELINE_ROUNDS=2 ./reproduce.sh baseline`. To generate only the input use `./reproduce.sh data`. See [REPRODUCE.md](REPRODUCE.md) for all modes.

### Try the faster OBS download

Run these examples from `benchmark/obs/` after `./reproduce.sh baseline` or `./reproduce.sh all`. Both download the same object and use `cmp` to verify its contents. To repeat the four-round comparison with timings, run `./reproduce.sh downloads`.

**Standard download** reads one key directly. Use it when you only have permission to read the object.

```bash
dest=$(mktemp -d "$PWD/data/standard.XXXXXXXX")
./bin/obsutil cp obs://lineitem/obsutil/lineitem.parquet "$dest/lineitem.parquet" \
    -config="$PWD/.state/obsutilconfig" -cpd="$dest/checkpoints"
cmp "$dest/lineitem.parquet" data/lineitem.parquet
```

**Optimized download** uses [batch mode](https://support.huaweicloud.com/intl/en-us/utiltg-obs/obs_11_0018.html) and also requires permission to list the prefix. Give `cp` the prefix ending in `/`. The `-r` flag lists recursively and `-include` selects the full object key. The `-flat` flag writes the file directly into the destination. Use a fresh directory because `-f` suppresses prompts.

```bash
dest=$(mktemp -d "$PWD/data/obs.XXXXXX")
./bin/obsutil cp obs://lineitem/obsutil/ "$dest/" -r -f -flat \
    -include=obsutil/lineitem.parquet -config="$PWD/.state/obsutilconfig" \
    -cpd="$dest/checkpoints" -tempFileDir="$dest" -o="$dest/logs"
cmp "$dest/lineitem.parquet" data/lineitem.parquet
```

## 6. Stop or restart MinIO

The default unit is `minio-obs-benchmark.service` on port 19000. Other ports appear in the unit name, for example `minio-obs-benchmark-19100.service`. The commands below select the unit for the port saved by `./start.sh`.

```bash
port=$(cat .state/port)
unit=minio-obs-benchmark.service
if [[ "$port" != 19000 ]]; then unit="minio-obs-benchmark-$port.service"; fi
systemctl --user show "$unit" -p WorkingDirectory -p MainPID -p Transient -p FragmentPath
systemctl --user status "$unit" --no-pager
journalctl --user -u "$unit" -n 40 --no-pager
```

While the service runs, `FragmentPath` shows the temporary unit file that systemd generated. Check that `WorkingDirectory` matches the benchmark directory you intend to stop. To stop the default service directly, run `systemctl --user stop minio-obs-benchmark.service`. For a custom port, use `systemctl --user stop "$unit"` in the same shell. In foreground mode, press Ctrl+C.

After MinIO stops, systemd unloads the temporary unit, so `status` may report that it cannot find the service. Run `./start.sh` to recreate it. Objects in `minio-data/` and credentials in `.state/` persist across restarts.

If you change the server credentials, restart and run `./.venv/bin/python configure.py` to update both client configurations.
