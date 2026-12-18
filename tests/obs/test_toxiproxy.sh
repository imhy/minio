#!/usr/bin/env bash
# Test the Compose example using a separate project, volume and random loopback port.
set -euo pipefail
cd "$(dirname "$0")/../.."
export COMPOSE_FILE="$PWD/examples/obs/toxiproxy/compose.yaml"
export COMPOSE_PROJECT_NAME="obs-proxy-test-$$-$RANDOM"
export OBS_PROXY_PORT=0
export OBS_LAB_USER=proxytest
export OBS_LAB_PASSWORD="test-$$-$RANDOM-$RANDOM"

proxy_ctl() {
    docker compose exec -T toxiproxy /toxiproxy-cli "$@"
}

probe() {
    curl --noproxy '*' -fsS --max-time 4 -o /dev/null -w '%{time_total}' \
        "$endpoint/minio/health/ready"
}

python3 -c 'import boto3, obs'
trap 'docker compose down --volumes' EXIT
docker compose up --build -d --wait --wait-timeout 60
address=$(docker compose port toxiproxy 9000)
[[ $address == 127.0.0.1:* ]]
endpoint="http://$address"

# Native OBS needs a DNS endpoint for virtual-hosted bucket requests.
headers=$(curl --noproxy '*' -fsSI --max-time 4 "$endpoint/?apiversion")
grep -qi '^x-obs-api: 3\.0' <<<"$headers"
export MINIO_ENDPOINT="http://localhost:${address##*:}"
export MINIO_ACCESS_KEY="$OBS_LAB_USER" MINIO_SECRET_KEY="$OBS_LAB_PASSWORD"
export MINIO_BUCKET=lineitem
unset MINIO_SESSION_TOKEN
python3 examples/obs/obs_client.py --native mb obs://lineitem

proxy_ctl toxic add -n delay -t latency -a latency=250 -d minio
elapsed=$(probe)
LC_ALL=C awk -v elapsed="$elapsed" 'BEGIN {exit !(elapsed >= 0.20)}'
proxy_ctl toxic remove -n delay minio

proxy_ctl toggle minio
if probe >/dev/null 2>&1; then
    echo "The client still reached MinIO with the proxy disabled" >&2
    exit 1
fi
proxy_ctl toggle minio
python3 examples/obs/sdk_example.py
echo "Signed OBS and S3 transfers, latency and outage recovery passed."
