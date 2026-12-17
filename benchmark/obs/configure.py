"""Configure isolated clients for the benchmark MinIO instance."""
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT.parents[1] / "docs/obs/results"
STATE = ROOT / ".state"
PORT = int((STATE / "port").read_text()) if (STATE / "port").exists() else 19000
ENDPOINT = f"http://localhost:{PORT}"
BUCKET = "lineitem"


def configure():
    os.umask(0o077)
    for name in ("logs", "checkpoints", "tmp", "mc"):
        (STATE / name).mkdir(exist_ok=True)
    env = dict(line.split("=", 1) for line in (STATE / "credentials.env").read_text().splitlines())
    ak, sk = env["MINIO_ROOT_USER"], env["MINIO_ROOT_PASSWORD"]
    mc = [ROOT / "bin/mc", "-C", STATE / "mc"]
    creds = dict(url=ENDPOINT, accessKey=ak, secretKey=sk, api="s3v4", path="off")
    subprocess.run([*mc, "alias", "import", "bench"], input=json.dumps(creds),
                   text=True, check=True)
    subprocess.run([*mc, "mb", "--ignore-existing", f"bench/{BUCKET}"], check=True)
    settings = dict(endpoint=ENDPOINT, ak=ak, sk=sk, signature="obs",
                    sdkLogPath=STATE / "logs/obssdk.log", utilLogPath=STATE / "logs/obsutil.log",
                    defaultTempFileDir=STATE / "tmp", defaultOutputDirectory=STATE / "logs",
                    showProgressBar="false")
    (STATE / "obsutilconfig").write_text("".join(f"{k}={v}\n" for k, v in settings.items()))


if __name__ == "__main__":
    configure()
