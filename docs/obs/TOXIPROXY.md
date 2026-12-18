# Test OBS and S3 network failures with Toxiproxy

Run this example on a local Docker host with Bash, curl and a recent Docker Compose plugin. The [Dockerfile](../../examples/obs/toxiproxy/Dockerfile) compiles the current checkout with Go 1.24 and runs MinIO as an unprivileged user on Alpine. No host Go installation or systemd service is required.

```text
obsutil, mc or Python SDKs
          |
   localhost:29000
          |
  Toxiproxy :9000  ---->  MinIO :9000  ---->  volume mounted at /data
```

## Start the stack

From the repository root, run these commands in one shell.

```bash
cd examples/obs/toxiproxy
docker compose up -d --build --wait
docker compose ps
export MINIO_ENDPOINT="http://localhost:${OBS_PROXY_PORT:-29000}"
export MINIO_ACCESS_KEY="${OBS_LAB_USER:-minioadmin}"
export MINIO_SECRET_KEY="${OBS_LAB_PASSWORD:-minioadmin}"
unset MINIO_SESSION_TOKEN
```

The [Compose file](../../examples/obs/toxiproxy/compose.yaml) publishes only the proxy on IPv4 loopback. Use disposable data. The local defaults are `minioadmin` for both keys. To override them, export `OBS_LAB_USER` and `OBS_LAB_PASSWORD` before starting the stack. Set `OBS_PROXY_PORT` to choose another host port.

MinIO runs with `MINIO_OBS_COMPAT=on` and `MINIO_DOMAIN=localhost`. The [proxy configuration](../../examples/obs/toxiproxy/proxies.json) forwards TCP traffic to `minio:9000` on the Compose network. Toxiproxy's control API listens on `127.0.0.1:8474` inside its container. Use the bundled CLI below. The host [benchmark service](README.md#service-creation-and-configuration) and its stored objects are independent.

## Add a delay and measure it

Define these functions once in the same shell.

```bash
obs_proxy_ctl() {
    docker compose exec -T toxiproxy /toxiproxy-cli "$@"
}
obs_probe() {
    curl --noproxy '*' -fsS --max-time 5 -o /dev/null -w 'HTTP %{http_code} in %{time_total} s\n' \
        "$MINIO_ENDPOINT/minio/health/ready"
}

obs_probe
obs_proxy_ctl toxic add -n lag -t latency -a latency=250 -d minio
obs_probe
obs_proxy_ctl inspect minio
obs_proxy_ctl toxic remove -n lag minio
obs_probe
```

The second probe should take about 250 ms longer. The same rule affects OBS and S3 clients using this endpoint. For variable delay, add `-a jitter=50` to the latency command. Toxiproxy affects TCP connections, so it cannot independently delay two protocols on this shared listener.

## Test real transfers

Use `localhost` as the SDK endpoint. For native OBS signing, make sure `lineitem.localhost` resolves to `127.0.0.1` on the client. If needed, add `127.0.0.1 lineitem.localhost` to the client's hosts file. An IP endpoint can cause the Huawei SDK to select S3 V2 signing.

### Python

With `esdk-obs-python` and `boto3` installed, create the bucket once and run the [cross-client example](../../examples/obs/sdk_example.py). It writes with each client and verifies the object with the other.

```bash
export MINIO_BUCKET=lineitem
python3 ../obs_client.py --native mb obs://lineitem
python3 ../sdk_example.py
```

### obsutil and mc

If you ran [benchmark setup](README.md#1-build-the-tools), the tools are in `../../../benchmark/obs/bin` from this directory. Use an isolated client configuration so tests go through port 29000.

```bash
export PATH="$PWD/../../../benchmark/obs/bin:$PATH"
client=$(mktemp -d)
cfg="$client/obsutilconfig"
obsutil version
printf 'endpoint=%s\nak=%s\nsk=%s\nsignature=obs\n' \
    "$MINIO_ENDPOINT" "$MINIO_ACCESS_KEY" "$MINIO_SECRET_KEY" >"$cfg"
mc -C "$client/mc" alias set lab "$MINIO_ENDPOINT" "$MINIO_ACCESS_KEY" "$MINIO_SECRET_KEY" --api S3v4 --path off
mc -C "$client/mc" mb --ignore-existing lab/lineitem
dd if=/dev/urandom of="$client/input" bs=1048576 count=2

obs_proxy_ctl toxic add -n slow-upload -t bandwidth -a rate=1024 -u minio
time obsutil cp "$client/input" obs://lineitem/test-upload -config="$cfg" -cpd="$client/parts"
obs_proxy_ctl toxic remove -n slow-upload minio
mc -C "$client/mc" cp lab/lineitem/test-upload "$client/output"
cmp "$client/input" "$client/output"
```

This replaces the `test-upload` key. A 2 MiB upload should take roughly two seconds with this limit. Keep the temporary directory private and remove it when finished because it holds client credentials.

## Try other network problems

Each [Toxiproxy rule](https://github.com/Shopify/toxiproxy/blob/v2.13.0/README.md#toxics) stays active until removed or the proxy restarts. Apply one at a time, repeat a transfer, then remove the rule with `obs_proxy_ctl toxic remove -n NAME minio`.

| Scenario | Command |
|---|---|
| Limit downloads to 1,024 KB/s per connection | `obs_proxy_ctl toxic add -n slow-read -t bandwidth -a rate=1024 -d minio` |
| Stall responses and close after 2 seconds | `obs_proxy_ctl toxic add -n stall -t timeout -a timeout=2000 -d minio` |
| Reset connections immediately | `obs_proxy_ctl toxic add -n disconnect -t reset_peer -a timeout=0 -d minio` |
| Disable the proxy or enable it again | `obs_proxy_ctl toggle minio` |
| Check whether the proxy is enabled | `obs_proxy_ctl list` |

`-u` applies to client-to-server traffic and `-d` applies to server-to-client traffic. Parallel multipart connections can exceed a single connection's bandwidth limit. SDK retries can extend the observed failure time. Use `obs_probe` for a single request with a five-second deadline.

## Reset and stop

To clear all rules and re-enable the listener, recreate just Toxiproxy. This interrupts active connections and leaves MinIO running.

```bash
docker compose up -d --force-recreate --no-deps --wait toxiproxy
obs_probe
```

Run `docker compose down` to stop both containers and retain the data volume. Use `docker compose down --volumes` only to delete the test objects as well.

## Automated test

From the repository root with the Python SDK dependencies active, run [`./tests/obs/test_toxiproxy.sh`](../../tests/obs/test_toxiproxy.sh). It uses a separate Compose project and random loopback port, checks latency and outage recovery, verifies signed OBS and S3 transfers, then removes its own volume.
