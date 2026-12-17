"""Use the Huawei OBS Python SDK with MinIO. See docs/obs/COMPATIBILITY.md."""

import argparse
import os
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from obs import ObsClient


def connect(native=False):
    client = ObsClient(
        server=os.environ["MINIO_ENDPOINT"],
        access_key_id=os.environ["MINIO_ACCESS_KEY"],
        secret_access_key=os.environ["MINIO_SECRET_KEY"],
        security_token=os.getenv("MINIO_SESSION_TOKEN"),
        signature="obs" if native else "v2",
        path_style=not native,
        is_signature_negotiation=False,
        ssl_verify=True,
    )
    if native and client.signature != "obs":
        client.close()
        raise ValueError("Native OBS needs a DNS endpoint with bucket subdomains")
    if client.is_secure:
        # This SDK creates an empty CA store and disables hostname checking.
        client.context.load_default_certs()
        client.context.check_hostname = True
    return client


def parse_uri(uri, listing=False, bucket_only=False):
    u = urlsplit(uri)
    if (u.scheme != "obs" or not u.hostname or u.netloc != u.hostname
            or "?" in uri or "#" in uri or ":" in u.netloc):
        raise ValueError("Expected obs://bucket/key")
    path = u.path.removeprefix("/")
    if bucket_only:
        if path:
            raise ValueError("mb expects obs://bucket")
        return u.hostname, ""
    if listing and (path == "*" or path.endswith("/*")):
        path = path[:-1]
    if "*" in path or (not listing and not path):
        raise ValueError("Use a concrete key for get/put, or a prefix for ls")
    return u.hostname, unquote(path, errors="strict")


def check(result):
    if not 200 <= result.status < 300:
        raise RuntimeError(f"{result.status} {result.errorCode} {result.errorMessage}")
    return result.body


def list_keys(client, bucket, prefix):
    marker = None
    while True:
        page = check(client.listObjects(bucket, prefix=prefix, marker=marker))
        for item in page.contents:
            yield item.key
        if not page.is_truncated:
            return
        marker = page.next_marker or page.contents[-1].key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="require native OBS signing")
    parser.add_argument("operation", choices=("mb", "ls", "get", "put"))
    parser.add_argument("uri")
    parser.add_argument("file", type=Path, nargs="?")
    args = parser.parse_args()
    if (args.operation in ("put", "get")) != (args.file is not None):
        parser.error("get and put require a local file, mb and ls take only a URI")
    bucket, key = parse_uri(args.uri, listing=args.operation == "ls", bucket_only=args.operation == "mb")
    with closing(connect(args.native)) as client:
        if args.operation == "mb":
            check(client.createBucket(bucket))
        elif args.operation == "ls":
            for name in list_keys(client, bucket, key):
                print(f"obs://{bucket}/{quote(name)}")
        elif args.operation == "put":
            if not args.file.is_file():
                parser.error("expected a regular file")
            check(client.putFile(bucket, key, str(args.file)))
        else:
            result = check(client.getObject(bucket, key))
            with closing(result.response) as stream:
                dest = args.file.open("xb")
                try:
                    with dest:
                        while chunk := stream.read(1024 * 1024):
                            dest.write(chunk)
                except BaseException:
                    args.file.unlink(missing_ok=True)
                    raise


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
