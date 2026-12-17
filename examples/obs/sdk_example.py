"""Write with each Python SDK and read the same object with the other one."""
import os
from contextlib import closing
from uuid import uuid4

import boto3
from botocore.config import Config

from obs_client import check, connect


def main():
    bucket = os.getenv("MINIO_BUCKET", "lineitem")
    key = f"examples/{uuid4().hex}/my_data"
    s3 = boto3.client("s3", endpoint_url=os.environ["MINIO_ENDPOINT"], region_name="us-east-1",
                      aws_access_key_id=os.environ["MINIO_ACCESS_KEY"],
                      aws_secret_access_key=os.environ["MINIO_SECRET_KEY"],
                      aws_session_token=os.getenv("MINIO_SESSION_TOKEN"),
                      config=Config(signature_version="s3v4", proxies={},
                                    s3={"addressing_style": "virtual"}))
    with closing(s3), closing(connect(native=True)) as obs:
        check(obs.putContent(bucket, key, b"written by OBS"))
        try:
            with closing(s3.get_object(Bucket=bucket, Key=key)["Body"]) as body:
                if body.read() != b"written by OBS":
                    raise ValueError("S3 read mismatch")
            print(f"S3 verified obs://{bucket}/{key}")
            s3.put_object(Bucket=bucket, Key=key, Body=b"written by S3")
            obj = check(obs.getObject(bucket, key, loadStreamInMemory=True))
            if obj.buffer != b"written by S3":
                raise ValueError("OBS read mismatch")
            print(f"OBS verified s3://{bucket}/{key}")
        finally:
            s3.delete_object(Bucket=bucket, Key=key)


if __name__ == "__main__":
    main()
