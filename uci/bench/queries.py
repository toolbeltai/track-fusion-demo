"""Time the COP queries in sql/04_queries.sql.

    python3 queries.py SCHEMA [--runs 5]

Runs each query --runs times (after one warm-up run) and prints the median and
max wall time per query, as seen by a client over REST, plus the row count.
"""
import argparse
import json
import os
import re
import statistics

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from kin import scalar, sql

ap = argparse.ArgumentParser()
ap.add_argument("schema")
ap.add_argument("--runs", type=int, default=5)
ap.add_argument("--file", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql", "04_queries.sql"))
a = ap.parse_args()

text = open(a.file).read().replace("uci_cop", a.schema)
eid = scalar(f"SELECT entity_id FROM {a.schema}.live_picture WHERE kind = 'ENTITY' ORDER BY entity_id LIMIT 1")
text = text.replace("00000000-0000-0000-0000-000000000000", str(eid))
blocks = re.split(r"\n(?=-- Q\d)", text)
for b in blocks:
    m = re.match(r"-- (Q\w+)[ ]*([^\n]*)\n(.*)", b.strip(), re.S)
    if not m:
        continue
    q, title, stmt = m.group(1), m.group(2), m.group(3).strip().rstrip(";")
    rows, _ = sql(stmt)  # warm-up
    times = []
    for _ in range(a.runs):
        rows, dt = sql(stmt)
        times.append(dt)
    print(json.dumps({"query": q, "title": title, "rows": len(rows),
                      "median_ms": round(statistics.median(times) * 1000), "max_ms": round(max(times) * 1000)}))
