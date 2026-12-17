"""Check the generated file independently with DuckDB."""
import hashlib
import json
from pathlib import Path
import duckdb

path = Path(__file__).resolve().parent / "data/lineitem.parquet"
with duckdb.connect() as db:
    db.execute("SET threads=4")
    table = db.read_parquet(str(path))
    metrics = table.aggregate("count(*) AS rows, min(l_orderkey) AS first_order, "
                              "max(l_orderkey) AS last_order, sum(l_quantity) AS total_quantity, "
                              "count(l_comment) AS comments").fetchone()
    info = dict(zip(("rows", "first_order", "last_order", "total_quantity", "comments"), metrics))
    info["schema"] = dict(zip(table.columns, map(str, table.types)))
    info["row_groups"], info["compression"] = db.execute(
        "SELECT count(DISTINCT row_group_id), list(DISTINCT compression) FROM parquet_metadata(?)",
        [str(path)]).fetchone()
if info["rows"] != 50_000_000 or len(info["schema"]) != 16:
    raise ValueError(info)
info["bytes"] = path.stat().st_size
with path.open("rb") as stream:
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    info["sha256"] = digest.hexdigest()
print(json.dumps(info, indent=2, default=str))
