#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
saved_port=19000
if [[ -f .state/port ]]; then saved_port=$(<.state/port); fi
port=${BENCH_PORT:-$saved_port}
[[ $port =~ ^[1-9][0-9]{0,4}$ && $port -le 65535 ]] || { echo "Invalid BENCH_PORT" >&2; exit 1; }
mkdir -p .state minio-data
exec 8>.state/serve.lock
flock -n 8 || { echo "Benchmark server already running" >&2; exit 1; }
if [[ ! -e .state/credentials.env ]]; then
    ( set -o noclobber
      printf 'MINIO_ROOT_USER=bench%s\nMINIO_ROOT_PASSWORD=%s\n' \
        "$(openssl rand -hex 8)" "$(openssl rand -hex 24)" > .state/credentials.env )
fi
source .state/credentials.env
export MINIO_ROOT_USER MINIO_ROOT_PASSWORD
export MINIO_BROWSER=off MINIO_UPDATE=off MINIO_OBS_COMPAT=on MINIO_DOMAIN=localhost
echo "$port" >.state/port
echo "$$" >.state/minio.pid
exec ./bin/minio server --address "127.0.0.1:$port" "$PWD/minio-data"
