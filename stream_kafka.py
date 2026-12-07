#!/usr/bin/env python3
"""Replay generated sensor data into Kafka, one topic per sensor.

    pip install confluent-kafka      # the only non-stdlib dependency here
    python3 stream_kafka.py --bootstrap localhost:9092 --speedup 10

Messages are the JSON lines from data/<sensor>.jsonl, interleaved by
timestamp and sent at (real time / speedup). With --retime (default) each
record's ts is shifted so the replay starts now, which makes the data look
live to anything windowed on the current time. Topics: <prefix>.radar,
<prefix>.rf, <prefix>.eoir, <prefix>.remoteid, <prefix>.adsb.

On the Kinetica side, sql/optional/kafka_ingest.sql creates the data
sources and subscriptions that load these topics into the raw tables.
"""

import argparse
import heapq
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

SENSORS = ["radar", "rf", "eoir", "remoteid", "adsb"]
FMT = "%Y-%m-%d %H:%M:%S.%f"


def parse(ts):
    return datetime.strptime(ts if "." in ts else ts + ".000", FMT)


def records(path, sensor):
    with open(path) as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                yield parse(r["ts"]), sensor, r


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bootstrap", default=os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092"))
    p.add_argument("--data", default="data")
    p.add_argument("--prefix", default="tfd")
    p.add_argument("--speedup", type=float, default=1.0, help="10 = a 30 min run in 3 min")
    p.add_argument("--no-retime", action="store_true", help="send the original timestamps")
    p.add_argument("--max-records", type=int, default=0, help="stop after N records (0 = all)")
    a = p.parse_args()

    try:
        from confluent_kafka import Producer
    except ImportError:
        sys.exit("needs confluent-kafka: pip install confluent-kafka")

    producer = Producer({"bootstrap.servers": a.bootstrap, "linger.ms": 20})
    streams = [records(os.path.join(a.data, f"{s}.jsonl"), s) for s in SENSORS
               if os.path.exists(os.path.join(a.data, f"{s}.jsonl"))]
    merged = heapq.merge(*streams, key=lambda x: x[0])

    first = None
    wall0 = time.time()
    shift = timedelta(0)
    sent = {s: 0 for s in SENSORS}
    errors = []

    def report(err, msg):
        if err is not None:
            errors.append(str(err))

    for n, (ts, sensor, rec) in enumerate(merged, start=1):
        if first is None:
            first = ts
            if not a.no_retime:
                shift = datetime.now(timezone.utc).replace(tzinfo=None) - first
        due = (ts - first).total_seconds() / a.speedup
        wait = due - (time.time() - wall0)
        if wait > 0:
            producer.poll(0)
            time.sleep(wait)
        if shift:
            rec["ts"] = (ts + shift).strftime(FMT)[:-3]
        key = str(rec.get("radar_track_id") or rec.get("emitter_id") or rec.get("eoir_track_id")
                  or rec.get("uas_id") or rec.get("icao24") or "")
        producer.produce(f"{a.prefix}.{sensor}", key=key, value=json.dumps(rec), callback=report)
        producer.poll(0)
        sent[sensor] += 1
        if n % 5000 == 0:
            print(f"  {n} records, data time {ts}, {dict(sent)}", flush=True)
        if a.max_records and n >= a.max_records:
            break
    producer.flush(30)
    print(f"sent {sum(sent.values())} records: {sent}")
    if errors:
        sys.exit(f"{len(errors)} delivery errors, first: {errors[0]}")


if __name__ == "__main__":
    main()
