# Reading and writing MinIO objects with OBS clients

See [OBS and S3 setup](README.md) for a local server, cross-client examples and the [50-million-row Parquet benchmark](REPRODUCE.md).

Configure each client with the MinIO **API endpoint** and credentials issued by MinIO. The URI `obs://bucket/my_data` selects bucket `bucket` and key `my_data`. S3 clients using the same endpoint see the same object immediately. All data stays in MinIO.

| Client mode | Server setting | Addressing |
| --- | --- | --- |
| Phase 1, S3 Signature V2 | Default | Path style, including IP endpoints |
| Phase 2, native `Authorization: OBS` | `MINIO_OBS_COMPAT=on` | Path style or bucket subdomains. The Huawei Python SDK requires subdomains for native signing. |

## Phase 1 — Run locally

Run these commands from the MinIO repository root with Go 1.24 on your PATH. The example uses a temporary data directory and binds to loopback. Use HTTPS and a separate, least-privilege MinIO access key for remote clients.

```sh
go build -tags kqueue -o ./minio .
data_dir=$(mktemp -d)
./minio server --address 127.0.0.1:9000 --console-address 127.0.0.1:9001 "$data_dir"
```

In a second terminal at the repository root, install the Huawei SDK in a Python 3.10+ virtual environment. The [URI helper](../../examples/obs/obs_client.py) reads its endpoint and credentials from the environment.

```sh
venv=$(mktemp -d)
python3 -m venv "$venv"
. "$venv/bin/activate"
python -m pip install esdk-obs-python==3.26.6
export MINIO_ENDPOINT=http://127.0.0.1:9000
# Local MinIO defaults only. Replace both values for a configured server.
export MINIO_ACCESS_KEY=minioadmin MINIO_SECRET_KEY=minioadmin
python examples/obs/obs_client.py mb obs://bucket
printf 'hello from OBS\n' > sample.txt
python examples/obs/obs_client.py put obs://bucket/my_data sample.txt
python examples/obs/obs_client.py ls 'obs://bucket/*'
python examples/obs/obs_client.py get obs://bucket/my_data downloaded.txt
cmp sample.txt downloaded.txt
```

The helper accepts `MINIO_SESSION_TOKEN` for temporary credentials. Uploading replaces the named object. Downloads require a new local file. Use `ls obs://bucket/folder/` to list a prefix. The helper treats a final `/*` as a prefix for listing only. Escape literal `*`, `?`, and `#` in keys as `%2A`, `%3F`, and `%23`.

For [Huawei obsutil](https://support.huaweicloud.com/intl/en-us/utiltg-obs/obs_11_0005.html), use a separate configuration file. Enter the MinIO credentials and endpoint when prompted. Use a trailing slash for listing because obsutil treats `*` literally.

```sh
cfg=$(mktemp)
obsutil config -interactive -config="$cfg"
obsutil ls obs://bucket/ -config="$cfg"
obsutil cp obs://bucket/my_data from-obsutil.txt -config="$cfg"
obsutil cp sample.txt obs://bucket/another -config="$cfg"
```

## Phase 2 — Enable native OBS signing

Set `MINIO_OBS_COMPAT=on` on each server and restart with the same storage directory. For virtual-host clients, also set `MINIO_DOMAIN=storage.example.com`. Point both `storage.example.com` and `*.storage.example.com` at the API endpoint. Cover both names with TLS certificates. Proxies must preserve the host, escaped path, query and signed headers.

For local testing, resolve `obs.test` and `bucket.obs.test` to `127.0.0.1`. The integration tests below do this inside the test process. Stop the Phase 1 server and restart it in the first terminal.

```sh
MINIO_OBS_COMPAT=on MINIO_DOMAIN=obs.test ./minio server \
  --address 127.0.0.1:9000 --console-address 127.0.0.1:9001 "$data_dir"
```

In the second terminal, keep the same credentials and change the endpoint.

```sh
export MINIO_ENDPOINT=http://obs.test:9000
python examples/obs/obs_client.py --native put obs://bucket/my_data sample.txt
python examples/obs/obs_client.py --native get obs://bucket/my_data native.txt
cmp sample.txt native.txt
```

The Python SDK selects V2 when given an IP address or `path_style=True`. The helper checks for this fallback in native mode. To negotiate automatically, use a DNS endpoint and the SDK's default settings. With native support enabled, an unsigned service or bucket `HEAD ?apiversion` reports `x-obs-api: 3.0` without returning bucket data.

The [MinIO middleware](../../cmd/obs-middleware.go) uses the [OBS signing and header rules](../../internal/obs/) to verify [OBS header signatures](https://support.huaweicloud.com/intl/en-us/api-obs/obs_04_0010.html) before mapping headers and dispatching to the S3 handlers. IAM conditions treat native signatures as V2 header authentication. Existing permissions for listing, reading, writing and deleting still apply.

## Coverage and limits

The tested operations include bucket creation, listing, object PUT, GET, HEAD, range reads, metadata, copying, deletion and multipart transfers. The native implementation supports header authentication. OBS presigned URLs, Huawei IAM, parallel file systems, archive tiers and provider-specific encryption options are outside this scope. The Python SDK's separate `signature="v4"` mode returned `MalformedDate` in testing. Standard S3 SigV4 clients continue to work.

## Run the tests

Use the Go toolchain and virtual environment above. The Python suite starts temporary MinIO servers, uses loopback DNS, and compares results with an S3 client. It requires no cloud credentials or external storage.

```sh
go test ./internal/obs
go test -tags kqueue,dev ./cmd -run '^TestOBS'
python -m pip install boto3 requests
python tests/obs/test_interop.py -v
```

If you ran [benchmark setup](README.md#1-build-the-tools), use its binary and virtual environment directly from the repository root.

```sh
MINIO_TEST_BINARY="$PWD/benchmark/obs/bin/minio" \
  benchmark/obs/.venv/bin/python tests/obs/test_interop.py -v
```
