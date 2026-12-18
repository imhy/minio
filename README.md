> [!NOTE]
> **THIS REPOSITORY IS NO LONGER MAINTAINED.**
>
> **Alternatives:**
> - **[AIStor Free](https://min.io/download)** — Full-featured, standalone edition for community use (free license)
> - **[AIStor Enterprise](https://min.io/pricing)** — Distributed edition with commercial support

---

# MinIO Quickstart Guide

**Huawei OBS support** · [Docker Compose with Toxiproxy](#docker-compose-with-toxiproxy) · [Start MinIO and try both clients](docs/obs/README.md) · [Benchmark results](docs/obs/README.md#saved-results) · [Optimized OBS download](docs/obs/README.md#try-the-faster-obs-download) · [Reproduce the benchmark](docs/obs/REPRODUCE.md)

[![Slack](https://slack.min.io/slack?type=svg)](https://slack.min.io) [![Docker Pulls](https://img.shields.io/docker/pulls/minio/minio.svg?maxAge=604800)](https://hub.docker.com/r/minio/minio/) [![license](https://img.shields.io/badge/license-AGPL%20V3-blue)](https://github.com/minio/minio/blob/master/LICENSE)

[![MinIO](https://raw.githubusercontent.com/minio/minio/master/.github/logo.svg?sanitize=true)](https://min.io)

MinIO is a high-performance, S3-compatible object storage solution released under the GNU AGPL v3.0 license.
Designed for speed and scalability, it powers AI/ML, analytics, and data-intensive workloads with industry-leading performance.

- S3 API Compatible – Seamless integration with existing S3 tools
- Built for AI & Analytics – Optimized for large-scale data pipelines
- High Performance – Ideal for demanding storage workloads.

This README provides instructions for building MinIO from source and deploying onto baremetal hardware.
Use the [MinIO Documentation](https://github.com/minio/docs) project to build and host a local copy of the documentation.

## MinIO is Open Source Software

We designed MinIO as Open Source software for the Open Source software community. We encourage the community to remix, redesign, and reshare MinIO under the terms of the AGPLv3 license.

All usage of MinIO in your application stack requires validation against AGPLv3 obligations, which include but are not limited to the release of modified code to the community from which you have benefited. Any commercial/proprietary usage of the AGPLv3 software, including repackaging or reselling services/features, is done at your own risk.

The AGPLv3 provides no obligation by any party to support, maintain, or warranty the original or any modified work.
All support is provided on a best-effort basis through Github and our [Slack](https://slack.min.io) channel, and any member of the community is welcome to contribute and assist others in their usage of the software.

MinIO [AIStor](https://www.min.io/product/aistor) includes enterprise-grade support and licensing for workloads which require commercial or proprietary usage and production-level SLA/SLO-backed support. For more information, [reach out for a quote](https://min.io/pricing).

## Source-Only Distribution

**Important:** The MinIO community edition is now distributed as source code only. We will no longer provide pre-compiled binary releases for the community version.

### Installing Latest MinIO Community Edition

To use MinIO community edition, you have two options:

1. **Install from source** using `go install github.com/minio/minio@latest` (recommended)
2. **[Build a Docker image](#build-docker-image)** from this checkout

See the sections below for detailed instructions on each method.

### Legacy Binary Releases

Historical pre-compiled binary releases remain available for reference but are no longer maintained:

- GitHub Releases: https://github.com/minio/minio/releases
- Direct downloads: https://dl.min.io/server/minio/release/

**These legacy binaries will not receive updates.** We strongly recommend using source builds for access to the latest features, bug fixes, and security updates.

## Install from Source

Use the following commands to compile and run a standalone MinIO server from source.
If you do not have a working Golang environment, please follow [How to install Golang](https://golang.org/doc/install). Minimum version required is [go1.24](https://golang.org/dl/#stable)

```sh
go install github.com/minio/minio@latest
```

You can alternatively run `go build` and use the `GOOS` and `GOARCH` environment variables to control the OS and architecture target.
For example:

```
env GOOS=linux GOARCH=arm64 go build
```

Start MinIO by running `minio server PATH` where `PATH` is any empty folder on your local filesystem.

The MinIO deployment starts using default root credentials `minioadmin:minioadmin`.
You can test the deployment using the MinIO Console, an embedded web-based object browser built into MinIO Server.
Point a web browser running on the host machine to <http://127.0.0.1:9000> and log in with the root credentials.
You can use the Browser to create buckets, upload objects, and browse the contents of the MinIO server.

You can also connect using any S3-compatible tool, such as the MinIO Client `mc` commandline tool:

```sh
mc alias set local http://localhost:9000 minioadmin minioadmin
mc admin info local
```

See [Test using MinIO Client `mc`](#test-using-minio-client-mc) for more information on using the `mc` commandline tool.
For application developers, see <https://docs.min.io/enterprise/aistor-object-store/developers/sdk/> to view MinIO SDKs for supported languages.

> [!NOTE]
> Production environments using compiled-from-source MinIO binaries do so at their own risk.
> The AGPLv3 license provides no warranties nor liabilities for any such usage.

## Huawei OBS and S3 on the obs-mock branch

### Docker Compose with Toxiproxy

The [Compose example](examples/obs/toxiproxy/compose.yaml) builds `minio-obs:local` from this checkout, enables OBS signing with `MINIO_OBS_COMPAT=on` and routes both APIs through Toxiproxy. From the repository root, run these commands with Docker Compose v2 or newer.

```bash
cd examples/obs/toxiproxy
docker compose up -d --build --wait
```

Point OBS and S3 clients at `http://localhost:29000`. The default access key and secret key are both `minioadmin`. In the same shell, add 250 ms of delay to responses, time a request and remove the delay.

```bash
docker compose exec -T toxiproxy /toxiproxy-cli toxic add -n lag -t latency -a latency=250 -d minio
curl --noproxy '*' -fsS -o /dev/null -w '%{time_total} s\n' http://localhost:29000/minio/health/ready
docker compose exec -T toxiproxy /toxiproxy-cli toxic remove -n lag minio
```

After editing the Go source, rerun `docker compose up -d --build --wait`. Use `docker compose down` to stop both containers and keep the data volume. See [how the image is built](#build-docker-image) and [how to test transfers, bandwidth limits and outages](docs/obs/TOXIPROXY.md).

### Local benchmark tools

The [local setup](docs/obs/README.md) serves OBS and S3 from one MinIO instance. On Linux x86-64, run these commands from the root of your `obs-mock` checkout after installing the [prerequisites](docs/obs/README.md#1-build-the-tools).

```bash
cd benchmark/obs
./setup.sh
./start.sh
./bin/obsutil version
./bin/obsutil ls obs://lineitem/ -config="$PWD/.state/obsutilconfig"
./bin/mc -C .state/mc ls bench/lineitem/
```

### OBS benchmark service

[`./start.sh`](benchmark/obs/start.sh) uses `systemd-run --user` to create `minio-obs-benchmark.service` on demand. It runs [`serve.sh`](benchmark/obs/serve.sh) in the background and serves OBS and S3 on loopback at `http://localhost:19000` by default. Run `./reproduce.sh all` separately to [start the benchmark](docs/obs/README.md#5-reproduce-the-benchmark).

Use `BENCH_PORT=19100 ./start.sh` to select a different port on first start. The scripts keep credentials and client settings in `benchmark/obs/.state/` and objects in `benchmark/obs/minio-data/`. The service is temporary and does not start at boot. See [service creation and configuration](docs/obs/README.md#service-creation-and-configuration) and [how to inspect, stop or restart it](docs/obs/README.md#6-stop-or-restart-minio).

### OBS and S3 download performance

In [four runs per mode](docs/obs/results/download-rerun.csv) on local HTTP loopback, all three commands downloaded the same 1.75 GiB Parquet object.

| Download mode | Median MiB/s | Median time |
|---|---:|---:|
| obsutil, standard | 846.7 | 2.113 s |
| **obsutil, filtered batch** | **1,630.7** | **1.097 s** |
| mc, S3 V4 | 1,208.6 | 1.480 s |

The [filtered batch command](docs/obs/README.md#try-the-faster-obs-download) avoided a one-second wait in obsutil 5.8.9. It requires permission to list the prefix. These times cover CLI launch through exit. See [results including disk flush](docs/obs/README.md#saved-results), [Python examples](examples/obs/) and [OBS signing and permissions](docs/obs/COMPATIBILITY.md).

## Build Docker Image

The [OBS example Dockerfile](examples/obs/toxiproxy/Dockerfile) builds MinIO in two stages. The [Compose example](#docker-compose-with-toxiproxy) runs this build automatically.

1. `golang:1.24.13-alpine` compiles the local Go source, including OBS support, into `/out/minio`. Docker caches Go modules and build outputs for subsequent builds.
2. `alpine:3.23` receives the binary and license files. It runs `/usr/local/bin/minio` as the unprivileged user `minio` (UID 10001) with data in `/data`.

To build just the image, run this from the repository root. The final `.` supplies the source tree. Use `-f` to select the example because the [root Dockerfile](Dockerfile) expects prebuilt release artifacts.

```sh
docker build -f examples/obs/toxiproxy/Dockerfile -t minio-obs:local .
```

To run MinIO directly without Toxiproxy, enable OBS at startup and publish the API on `http://localhost:9000` and the console on `http://localhost:9001`.

```sh
docker run --rm -p 127.0.0.1:9000:9000 -p 127.0.0.1:9001:9001 \
  -e MINIO_OBS_COMPAT=on -e MINIO_DOMAIN=localhost -v minio-obs-data:/data \
  minio-obs:local server --address :9000 --console-address :9001 /data
```

Press Ctrl+C to stop the server. The `minio-obs-data` volume persists independently of the Compose stack.

See the [MinIO Container](https://docs.min.io/community/minio-object-store/operations/deployments/baremetal-deploy-minio-as-a-container.html#deploy-minio-container) documentation for more guidance on running MinIO within a Container image.

## Install using Helm Charts

There are two paths for installing MinIO onto Kubernetes infrastructure:

- Use the [MinIO Operator](https://github.com/minio/operator)
- Use the community-maintained [Helm charts](https://github.com/minio/minio/tree/master/helm/minio)

See the [MinIO Documentation](https://docs.min.io/community/minio-object-store/operations/deployments/kubernetes.html) for guidance on deploying using the Operator.
The Community Helm chart has instructions in the folder-level README.

## Test MinIO Connectivity

### Test using MinIO Console

MinIO Server comes with an embedded web based object browser.
Point your web browser to <http://127.0.0.1:9000> to ensure your server has started successfully.

> [!NOTE]
> MinIO runs console on random port by default, if you wish to choose a specific port use `--console-address` to pick a specific interface and port.

### Test using MinIO Client `mc`

`mc` provides a modern alternative to UNIX commands like ls, cat, cp, mirror, diff etc. It supports filesystems and Amazon S3 compatible cloud storage services.

The following commands set a local alias, validate the server information, create a bucket, copy data to that bucket, and list the contents of the bucket.

```sh
mc alias set local http://localhost:9000 minioadmin minioadmin
mc admin info
mc mb data
mc cp ~/Downloads/mydata data/
mc ls data/
```

Follow the MinIO Client [Quickstart Guide](https://docs.min.io/community/minio-object-store/reference/minio-mc.html#quickstart) for further instructions.

## Explore Further

- [The MinIO documentation website](https://docs.min.io/community/minio-object-store/index.html)
- [MinIO Erasure Code Overview](https://docs.min.io/community/minio-object-store/operations/concepts/erasure-coding.html)
- [Use `mc` with MinIO Server](https://docs.min.io/community/minio-object-store/reference/minio-mc.html)
- [Use `minio-go` SDK with MinIO Server](https://docs.min.io/enterprise/aistor-object-store/developers/sdk/go/)

## Contribute to MinIO Project

Please follow MinIO [Contributor's Guide](https://github.com/minio/minio/blob/master/CONTRIBUTING.md) for guidance on making new contributions to the repository.

## License

- MinIO source is licensed under the [GNU AGPLv3](https://github.com/minio/minio/blob/master/LICENSE).
- MinIO [documentation](https://github.com/minio/minio/tree/master/docs) is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- [License Compliance](https://github.com/minio/minio/blob/master/COMPLIANCE.md)
