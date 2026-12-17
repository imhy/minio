"""Local integration tests with the real Huawei OBS SDK and S3 clients."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import boto3
import requests
from botocore.config import Config
from obs import GetObjectHeader, ObsClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "examples/obs"))
import obs_client


@contextmanager
def server(native):
    binary = Path(os.getenv("MINIO_TEST_BINARY", ROOT / "minio"))
    with tempfile.TemporaryDirectory() as home:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        host = f"127.0.0.1:{port}"
        ak, sk = secrets.token_hex(10), secrets.token_hex(24)
        env = dict(HOME=home, PATH=os.environ["PATH"], MINIO_BROWSER="off",
                   MINIO_ROOT_USER=ak, MINIO_ROOT_PASSWORD=sk, MINIO_DOMAIN="obs.test")
        if native:
            env["MINIO_OBS_COMPAT"] = "on"
        proc = subprocess.Popen(
            [str(binary.resolve()), "server", "--address", host, str(Path(home) / "data")],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            with requests.Session() as session:
                session.trust_env = False
                for _ in range(150):
                    if proc.poll() is not None:
                        raise RuntimeError(f"MinIO exited with status {proc.returncode}")
                    try:
                        if session.get(f"http://{host}/minio/health/ready", timeout=1).ok:
                            break
                    except requests.RequestException:
                        pass
                    time.sleep(0.1)
                else:
                    raise TimeoutError("MinIO did not become ready")

            # Resolve virtual-host buckets locally without modifying /etc/hosts.
            resolve = socket.getaddrinfo

            def local_dns(name, *args, **kwargs):
                if name == "obs.test" or name.endswith(".obs.test"):
                    name = "127.0.0.1"
                if name != "127.0.0.1":
                    raise ValueError(f"Unexpected test destination {name}")
                return resolve(name, *args, **kwargs)

            with patch("socket.getaddrinfo", local_dns), patch.dict(
                os.environ, MINIO_ACCESS_KEY=ak, MINIO_SECRET_KEY=sk,
                MINIO_ENDPOINT=f"http://obs.test:{port}", MINIO_SESSION_TOKEN="",
            ):
                os.environ.pop("MINIO_SESSION_TOKEN")
                yield Path(home), dict(endpoint_url="http://" + host, aws_access_key_id=ak,
                                       aws_secret_access_key=sk, region_name="us-east-1")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


class TestInterop(unittest.TestCase):
    def test_compatibility_default(self):
        with server(False), closing(obs_client.connect()) as client:
            self.assertEqual(client.createBucket("bucket").status, 200)
            bucket, key = obs_client.parse_uri("obs://bucket/my_data")
            self.assertEqual(client.putContent(bucket, key, b"example").status, 200)
            result = client.getObject(bucket, key, loadStreamInMemory=True)
            self.assertEqual(obs_client.check(result).buffer, b"example")
            args = obs_client.parse_uri("obs://bucket/*", listing=True)
            self.assertEqual(list(obs_client.list_keys(client, *args)), [key])
            with closing(obs_client.connect(native=True)) as native:
                self.assertEqual(native.getObjectMetadata(bucket, key).status, 400)

    def test_native_and_s3(self):
        with server(True) as (home, auth), closing(obs_client.connect(native=True)) as client:
            self.assertEqual(client.signature, "obs")
            bucket = "bucket"
            self.assertEqual(client.createBucket(bucket).status, 200)
            config = Config(signature_version="s3v4", s3={"addressing_style": "path"}, proxies={})
            s3 = boto3.client("s3", config=config, **auth)
            self.addCleanup(s3.close)
            key = "data/space + 猫%2F"
            metadata = {"a": "one", "a-long": "two"}
            payload = b"hello from obs"
            obs_client.check(client.putContent(bucket, key, payload, metadata=metadata))
            obj = s3.get_object(Bucket=bucket, Key=key)
            with closing(obj["Body"]) as body:
                self.assertEqual(body.read(), payload)
            self.assertEqual(obj["Metadata"], metadata)
            s3.put_object(Bucket=bucket, Key="other", Body=b"hello from s3", Metadata=metadata)
            head = client.getObjectMetadata(bucket, "other")
            self.assertTrue(head.requestId)
            self.assertEqual(dict(head.header)["a-long"], "two")
            part = client.getObject(bucket, "other", headers=GetObjectHeader(range="1-3"),
                                    loadStreamInMemory=True)
            self.assertEqual(part.status, 206)
            self.assertEqual(part.body.buffer, b"ell")
            obs_client.check(client.copyObject(bucket, "other", bucket, "copy"))
            self.assertEqual(set(obs_client.list_keys(client, bucket, "")), {key, "other", "copy"})
            obs_client.check(client.deleteObject(bucket, "copy"))
            self.assertEqual(client.getObjectMetadata(bucket, "copy").status, 404)

            # A default virtual-host client should select OBS on its own.
            with closing(ObsClient(auth["aws_access_key_id"], auth["aws_secret_access_key"],
                                   server=os.environ["MINIO_ENDPOINT"])) as auto:
                self.assertEqual(auto._getApiVersion(bucket)[0], "obs")
                self.assertEqual(auto.getObjectMetadata(bucket, key).status, 200)

            source = home / "binary"
            source.write_bytes(os.urandom(6 * 1024 * 1024))
            obs_client.check(client.uploadFile(bucket, "large", str(source),
                                               partSize=5 * 1024 * 1024, taskNum=2))
            with closing(obs_client.connect()) as v2:
                obs_client.check(v2.downloadFile(bucket, "large", str(home / "copy"),
                                                 partSize=5 * 1024 * 1024, taskNum=2))
            self.assertEqual((home / "copy").read_bytes(), source.read_bytes())

    def test_temporary_credentials_and_policy(self):
        with server(True) as (_, auth), closing(obs_client.connect()) as admin:
            obs_client.check(admin.createBucket("bucket"))
            obs_client.check(admin.putContent("bucket", "allowed", b"protected"))
            sts = boto3.client("sts", config=Config(signature_version="v4", proxies={}), **auth)
            self.addCleanup(sts.close)
            policy = {"Version": "2012-10-17", "Statement": [{
                "Effect": "Allow", "Action": ["s3:GetObject"],
                "Resource": ["arn:aws:s3:::bucket/allowed"],
            }]}
            cred = sts.assume_role(RoleArn="arn:aws:iam::123456789012:role/observer",
                                   RoleSessionName="observer", Policy=json.dumps(policy))["Credentials"]
            with patch.dict(os.environ, MINIO_ACCESS_KEY=cred["AccessKeyId"],
                            MINIO_SECRET_KEY=cred["SecretAccessKey"],
                            MINIO_SESSION_TOKEN=cred["SessionToken"]), closing(obs_client.connect(True)) as c:
                self.assertEqual(c.getObjectMetadata("bucket", "allowed").status, 200)
                self.assertEqual(c.getObjectMetadata("bucket", "other").status, 403)
                self.assertEqual(c.listObjects("bucket").status, 403)
                self.assertEqual(c.putContent("bucket", "allowed", b"changed").status, 403)
                self.assertEqual(c.deleteObject("bucket", "allowed").status, 403)
            with patch.dict(os.environ, MINIO_SECRET_KEY="wrong-secret"), closing(obs_client.connect(True)) as c:
                self.assertEqual(c.putContent("bucket", "allowed", b"bad").errorCode, "SignatureDoesNotMatch")
            stored = admin.getObject("bucket", "allowed", loadStreamInMemory=True)
            self.assertEqual(obs_client.check(stored).buffer, b"protected")


if __name__ == "__main__":
    unittest.main()
