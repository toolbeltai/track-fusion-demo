"""Simulate UCI traffic, flatten it, and publish flat JSON rows to Kafka.

    python3 uci_produce.py --brokers HOST:9092 --messages 1000000 --workers 4
    python3 uci_produce.py --brokers HOST:9092 --rate 5000 --seconds 120 --live

--layout fanout (default): every row goes to its own topic, one per table:
    uci.msg_raw, uci.track_point, uci.entity_current, uci.entity_lost,
    uci.system_current, uci.subsystem_current
--layout raw: only uci.msg_raw (normalized tables are then built in Kinetica).

Rows are keyed by subject ID so all messages about one entity stay in order on
one partition (needed for last-write-wins upserts).
--live stamps messages with the current wall-clock time instead of a fixed
2026-12-01 epoch, so "last N minutes" views see them.
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import uci_sim  # noqa: E402
from uci_flatten import flatten  # noqa: E402

TABLES = ["msg_raw", "track_point", "entity_current", "entity_lost", "system_current", "subsystem_current"]


def worker(i, a, q):
    from confluent_kafka import Producer
    if a.live:
        uci_sim.EPOCH = datetime.now(timezone.utc).replace(microsecond=0)
    p = Producer({"bootstrap.servers": a.brokers, "linger.ms": 20, "batch.num.messages": 10000,
                  "queue.buffering.max.messages": 500000, "compression.type": a.compression,
                  "enable.idempotence": False, "acks": "1"})
    sim = uci_sim.Sim(platforms=a.platforms, tracks=a.tracks, seed=a.seed + i, mode="SIMULATION")
    enc = uci_sim.to_xml if a.format == "xml" else uci_sim.to_json
    sim.t = a.start_offset
    per_worker = a.messages // a.workers if a.messages else None
    rate = a.rate / a.workers if a.rate else 0
    deadline = time.time() + a.seconds if a.seconds else None
    n = rows = 0
    t0 = time.time()
    done = False
    while not done:
        if a.live:  # keep simulated time in step with the wall clock
            sim.t = time.time() - uci_sim.EPOCH.timestamp() - 1
        for name, model in sim.tick(1.0):
            raw = enc(name, uci_sim._drop_empty(model))
            out = flatten(raw, produced_ms=int(time.time() * 1000))
            if a.layout == "raw":
                out = {"msg_raw": out["msg_raw"]}
            key = (out["msg_raw"]["subject_id"] or out["msg_raw"]["system_id"] or "").encode()
            for table, row in out.items():
                while True:
                    try:
                        p.produce(f"{a.topic_prefix}.{table}", json.dumps(row, separators=(",", ":")).encode(), key)
                        break
                    except BufferError:
                        p.poll(0.05)
                rows += 1
            n += 1
            if n % 2000 == 0:
                p.poll(0)
            if rate and n % 200 == 0:
                ahead = n / rate - (time.time() - t0)
                if ahead > 0:
                    time.sleep(ahead)
            if (per_worker and n >= per_worker) or (deadline and time.time() >= deadline):
                done = True
                break
    p.flush(120)
    q.put((n, rows, time.time() - t0))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brokers", required=True)
    ap.add_argument("--layout", choices=["fanout", "raw"], default="fanout")
    ap.add_argument("--format", choices=["xml", "json"], default="xml", help="UCI encoding of the simulated source messages")
    ap.add_argument("--messages", type=int, default=0, help="total UCI messages to send (0 = use --seconds)")
    ap.add_argument("--seconds", type=float, default=0, help="run for this many seconds")
    ap.add_argument("--rate", type=float, default=0, help="target UCI messages/s across all workers (0 = as fast as possible)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--platforms", type=int, default=50, help="platforms per worker")
    ap.add_argument("--tracks", type=int, default=2000, help="tracks per worker")
    ap.add_argument("--topic-prefix", default="uci")
    ap.add_argument("--compression", default="lz4")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--seed", type=int, default=1000, help="worker i uses seed+i (change it to get new IDs)")
    ap.add_argument("--start-offset", type=float, default=0, help="seconds after the fixed epoch to start simulated time")
    a = ap.parse_args()
    if not a.messages and not a.seconds:
        ap.error("give --messages or --seconds")
    q = mp.Queue()
    procs = [mp.Process(target=worker, args=(i, a, q)) for i in range(a.workers)]
    t0 = time.time()
    for pr in procs:
        pr.start()
    res = [q.get() for _ in procs]
    for pr in procs:
        pr.join()
    el = time.time() - t0
    n = sum(r[0] for r in res)
    rows = sum(r[1] for r in res)
    print(json.dumps({"uci_messages": n, "kafka_rows": rows, "seconds": round(el, 1),
                      "msgs_per_s": round(n / el), "workers": a.workers, "layout": a.layout, "format": a.format}))


if __name__ == "__main__":
    main()
