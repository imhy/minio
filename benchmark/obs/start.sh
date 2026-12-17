#!/usr/bin/env bash
# Start a transient user service and configure the local clients on first use.
set -euo pipefail
cd "$(dirname "$0")"
saved_port=19000
if [[ -f .state/port ]]; then saved_port=$(<.state/port); fi
port=${BENCH_PORT:-$saved_port}
[[ $port =~ ^[1-9][0-9]{0,4}$ && $port -le 65535 ]] || { echo "Invalid BENCH_PORT" >&2; exit 1; }
unit=minio-obs-benchmark
if [[ $port != 19000 ]]; then unit="minio-obs-benchmark-$port"; fi
for program in ./bin/minio ./bin/mc ./bin/obsutil ./.venv/bin/python; do
    [[ -x $program ]] || { echo "Missing $program. Run ./setup.sh from benchmark/obs/." >&2; exit 1; }
done
if ! systemctl --user is-active --quiet "$unit.service"; then
    systemd-run --user --unit="$unit" --collect --property=Type=exec \
        --setenv="BENCH_PORT=$port" --working-directory="$PWD" "$PWD/serve.sh"
fi
for attempt in {1..30}; do
    if curl --noproxy '*' -fsI --max-time 2 "http://127.0.0.1:$port/minio/health/ready" >/dev/null; then
        break
    fi
    sleep 1
done
pid=$(systemctl --user show "$unit.service" --property=MainPID --value)
if [[ $pid == 0 || ! -f .state/minio.pid || $(<.state/minio.pid) != "$pid" ||
      $(readlink "/proc/$pid/cwd") != "$PWD" ]]; then
    echo "Expected $unit.service in $PWD. Check journalctl --user -u $unit.service" >&2
    exit 1
fi
curl --noproxy '*' -fsSI --max-time 3 "http://127.0.0.1:$port/minio/health/ready" >/dev/null
if ! curl --noproxy '*' -fsSI --max-time 3 "http://lineitem.localhost:$port/?apiversion" |
        grep -qi '^x-obs-api: 3\.0'; then
    echo "Check lineitem.localhost resolution and MINIO_OBS_COMPAT=on." >&2
    exit 1
fi
if [[ ! -s .state/mc/config.json ]] ||
   ! grep -qsFx "endpoint=http://localhost:$port" .state/obsutilconfig; then
    ./.venv/bin/python configure.py
fi
echo "MinIO ready at http://localhost:$port ($unit.service)"
