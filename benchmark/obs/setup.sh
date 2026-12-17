#!/usr/bin/env bash
# Build the benchmark tools next to these scripts. Run from any directory.
set -euo pipefail
cd "$(dirname "$0")"
here=$PWD
if [[ $(uname -s)-$(uname -m) != Linux-x86_64 ]]; then
    echo "The pinned obsutil binary requires Linux x86-64." >&2
    exit 1
fi
for tool in go cargo python3 curl sha256sum tar cmp openssl flock; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. See docs/obs/README.md." >&2; exit 1; }
done
mkdir -p bin tools results
archive=tools/obsutil_linux_amd64.tar.gz
sha=1f9111dde3fd9e894978b3281159d385f13bfd24beaad34a9bfb959f10013905
if [[ ! -f $archive ]]; then
    curl -fsSL --retry 3 -o "$archive.part" \
        https://obs-community.obs.cn-north-1.myhuaweicloud.com/obsutil/current/obsutil_linux_amd64.tar.gz
    mv "$archive.part" "$archive"
fi
if ! echo "$sha  $archive" | sha256sum -c -; then
    echo "Expected Huawei obsutil 5.8.9. Put the verified release archive in $archive." >&2
    exit 1
fi
tar -xOf "$archive" obsutil_linux_amd64_5.8.9/obsutil >bin/obsutil.new
chmod 755 bin/obsutil.new
mv bin/obsutil.new bin/obsutil
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
export CGO_ENABLED=0
(cd ../.. && go build -tags kqueue -o "$here/bin/minio" .)
GOBIN="$here/bin" go install github.com/minio/mc@v0.0.0-20250813083541-7394ce0dd2a8
cargo build --manifest-path generator/Cargo.toml --release --locked --target-dir generator/target
install -m 755 generator/target/release/generate-lineitem bin/generate-lineitem
echo "Setup complete. Run ./start.sh from benchmark/obs/."
