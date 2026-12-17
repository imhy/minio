#!/usr/bin/env bash
# Keep generated files here and compare them with the checked-in reference.
set -euo pipefail
cd "$(dirname "$0")"
mode=${1:-all}
case "$mode" in
    all|baseline|downloads|options|data) ;;
    *) echo "Usage: ./reproduce.sh [all|baseline|downloads|options|data]" >&2; exit 2 ;;
esac
py=./.venv/bin/python
mkdir -p data results
exec 8>data/.benchmark.lock
flock -n 8 || { echo "A benchmark is already running here" >&2; exit 1; }
run="results/$(date -u +%Y%m%dT%H%M%SZ)-$$"
if [[ ! -e data/lineitem.parquet ]]; then
    ./bin/generate-lineitem data/lineitem.parquet 2>&1 | tee "$run-generation.log"
fi
"$py" verify.py >"$run-dataset.json"
cmp ../../docs/obs/results/dataset.json "$run-dataset.json" || {
    echo "The file differs from the saved DuckDB and SHA-256 reference" >&2
    exit 1
}
echo "Input verified. Results prefix: $run"
if [[ $mode == data ]]; then exit 0; fi
if [[ $mode == all || $mode == baseline ]]; then
    rounds=${BASELINE_ROUNDS:-6}
    "$py" run.py --rounds "$rounds" --output "$run-transfers.csv"
    "$py" summarize.py "$run-transfers.csv" --rounds "$rounds" | tee "$run-transfers.md"
fi
if [[ $mode == all || $mode == downloads ]]; then
    "$py" diagnose_download.py "$run-downloads.csv" --rounds "${DOWNLOAD_ROUNDS:-4}"
    "$py" summarize_downloads.py "$run-downloads.csv" | tee "$run-downloads.md"
fi
if [[ $mode == all || $mode == options ]]; then
    "$py" diagnose_download.py "$run-options.csv" --rounds 1 \
        --cases progress obs v2 mc parallel8 part64 buffer1 direct batch record
    "$py" summarize_downloads.py "$run-options.csv" | tee "$run-options.md"
fi
