FROM golang:1.24.13-alpine AS build
WORKDIR /src
COPY go.mod go.sum main.go ./
COPY cmd/ cmd/
COPY internal/ internal/
RUN --mount=type=cache,target=/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -mod=readonly -tags kqueue -trimpath -ldflags="-s -w" -o /out/minio .

FROM alpine:3.23
RUN addgroup -S -g 10001 minio && adduser -S -D -u 10001 -G minio minio \
    && mkdir /data && chown minio:minio /data
COPY --from=build /out/minio /usr/local/bin/minio
COPY LICENSE NOTICE /usr/share/licenses/minio/
USER minio
EXPOSE 9000
ENTRYPOINT ["/usr/local/bin/minio"]
CMD ["server", "--address", ":9000", "/data"]
