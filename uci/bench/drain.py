"""Watch table row counts until they stop growing; report ingest rates.

    python3 drain.py SCHEMA table1 table2 ... [--target N] [--idle 15]

Prints one JSON line per table: rows loaded, seconds from first to last growth,
rows/s. Use with a Kafka backlog (paused subscription, produce, resume) to
measure Kinetica's drain rate, or alongside a live producer.
"""
import argparse
import json
import time

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from kin import scalar

ap = argparse.ArgumentParser()
ap.add_argument("schema")
ap.add_argument("tables", nargs="+")
ap.add_argument("--target", type=int, default=0, help="stop when the first table reaches this count")
ap.add_argument("--idle", type=float, default=15, help="stop after this many seconds with no growth")
ap.add_argument("--interval", type=float, default=1.0)
a = ap.parse_args()

start = {t: scalar(f"SELECT COUNT(*) FROM {a.schema}.{t}") for t in a.tables}
first = {t: None for t in a.tables}
last = {t: None for t in a.tables}
cur = dict(start)
t_idle = time.time()
samples = []
while True:
    time.sleep(a.interval)
    now = time.time()
    grew = False
    for t in a.tables:
        c = scalar(f"SELECT COUNT(*) FROM {a.schema}.{t}")
        if c != cur[t]:
            grew = True
            if first[t] is None:
                first[t] = now - a.interval / 2
            last[t] = now
            cur[t] = c
    samples.append((round(now, 1), dict(cur)))
    if grew:
        t_idle = now
    if a.target and cur[a.tables[0]] - start[a.tables[0]] >= a.target:
        break
    if now - t_idle > a.idle and any(first.values()):
        break
for t in a.tables:
    n = cur[t] - start[t]
    secs = (last[t] - first[t]) if first[t] else 0
    print(json.dumps({"table": t, "rows": n, "total": cur[t], "seconds": round(secs, 1),
                      "rows_per_s": round(n / secs) if secs else None}))
# peak 10-second window for the first table
t0 = a.tables[0]
best = 0
for i in range(len(samples)):
    for j in range(i + 1, len(samples)):
        if samples[j][0] - samples[i][0] >= 10:
            best = max(best, (samples[j][1][t0] - samples[i][1][t0]) / (samples[j][0] - samples[i][0]))
            break
print(json.dumps({"table": t0, "peak_10s_rows_per_s": round(best)}))
