"""Build and refresh comparison materialized views; time both.

    python3 refresh.py SCHEMA [--refreshes 5] [--keep]

Views compared (all REFRESH OFF, refreshed by hand so each refresh is timed):
  hist_latest  latest position per track computed from track_point history
  raw_latest   latest position per subject computed from msg_raw (raw-only layout)
  raw_track    track points filtered out of msg_raw (raw-only layout)
Run while data is arriving so each refresh has new rows to process.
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
ap.add_argument("--refreshes", type=int, default=5)
ap.add_argument("--pause", type=float, default=1.0)
ap.add_argument("--keep", action="store_true")
ap.add_argument("--only", default="")
a = ap.parse_args()
S = a.schema
VIEWS = {
    "hist_latest": f"""SELECT TRACKID, MAX("TIMESTAMP") AS last_ts, ARG_MAX("TIMESTAMP", x) AS x,
                       ARG_MAX("TIMESTAMP", y) AS y FROM {S}.track_point GROUP BY TRACKID""",
    "raw_latest": f"""SELECT subject_id, MAX(msg_ts) AS last_ts, ARG_MAX(msg_ts, x) AS x, ARG_MAX(msg_ts, y) AS y
                      FROM {S}.msg_raw WHERE x IS NOT NULL GROUP BY subject_id""",
    "raw_track": f"""SELECT subject_id AS TRACKID, msg_ts AS "TIMESTAMP", x, y, alt_m, msg_type, system_id
                     FROM {S}.msg_raw WHERE msg_type IN ('Entity', 'PositionReport') AND x IS NOT NULL""",
}
if a.only:
    VIEWS = {k: v for k, v in VIEWS.items() if k in a.only.split(",")}
for name, q in VIEWS.items():
    sql(f"DROP MATERIALIZED VIEW IF EXISTS {S}.{name}")
    _, build = sql(f"CREATE MATERIALIZED VIEW {S}.{name} REFRESH OFF AS {q}", timeout=1800)
    times = []
    for _ in range(a.refreshes):
        time.sleep(a.pause)
        _, dt = sql(f"REFRESH MATERIALIZED VIEW {S}.{name}", timeout=1800)
        times.append(dt)
    rows = scalar(f"SELECT COUNT(*) FROM {S}.{name}")
    src = "track_point" if name.startswith("hist") else "msg_raw"
    print(json.dumps({"view": name, "source_rows": scalar(f"SELECT COUNT(*) FROM {S}.{src}"), "view_rows": rows,
                      "build_s": round(build, 2), "refresh_median_s": round(statistics.median(times), 2),
                      "refresh_max_s": round(max(times), 2)}))
    if not a.keep:
        sql(f"DROP MATERIALIZED VIEW {S}.{name}")
