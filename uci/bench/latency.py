"""End-to-end freshness while a live producer runs (uci_produce.py --live).

    python3 latency.py SCHEMA --seconds 60

Every --interval seconds, for each target, reads the newest producer timestamp
that is visible (MAX(produced_ms)) and records now - that. With a producer
sending continuously this is the produced -> visible lag, plus at most one
producer gap. Targets: the live_picture view (Kafka -> upsert table -> view),
track_point and msg_raw (Kafka -> table). Run on the same host as the producer
or with synced clocks.
"""
import argparse
import json
import os as _os
import sys as _sys
import time

_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from kin import scalar  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("schema")
ap.add_argument("--seconds", type=float, default=60)
ap.add_argument("--interval", type=float, default=0.5)
ap.add_argument("--targets", default="live_picture,track_point,msg_raw")
a = ap.parse_args()
targets = a.targets.split(",")
lags = {t: [] for t in targets}
end = time.time() + a.seconds
while time.time() < end:
    for t in targets:
        v = scalar(f"SELECT MAX(produced_ms) FROM {a.schema}.{t}")
        if v:
            lags[t].append(time.time() * 1000 - v)
    time.sleep(a.interval)


def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(p / 100 * len(xs)))]) if xs else None


for t in targets:
    xs = lags[t]
    print(json.dumps({"target": t, "samples": len(xs), "p50_ms": pct(xs, 50), "p95_ms": pct(xs, 95),
                      "max_ms": round(max(xs)) if xs else None}))
