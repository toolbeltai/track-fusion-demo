"""Time manual refreshes of existing materialized views (run while data arrives).

    python3 refresh_timer.py SCHEMA view1 [view2 ...] [--n 10]
"""
import argparse
import json
import os as _os
import statistics
import sys as _sys
import time

_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from kin import scalar, sql  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("schema")
ap.add_argument("views", nargs="+")
ap.add_argument("--n", type=int, default=10)
ap.add_argument("--pause", type=float, default=1.0)
a = ap.parse_args()
for v in a.views:
    ts = []
    for _ in range(a.n):
        time.sleep(a.pause)
        _, dt = sql(f"REFRESH MATERIALIZED VIEW {a.schema}.{v}")
        ts.append(dt)
    print(json.dumps({"view": v, "rows": scalar(f"SELECT COUNT(*) FROM {a.schema}.{v}"),
                      "refresh_median_s": round(statistics.median(ts), 3), "refresh_max_s": round(max(ts), 3)}))
