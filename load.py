#!/usr/bin/env python3
"""Create the schema, load generated data into Kinetica and build the views.

    python3 load.py                 # tables + reference data + data/*.jsonl + views
    python3 load.py --reset         # drop the schema first (CASCADE)
    python3 load.py --tables-only   # just 01 + 02 (e.g. before streaming via Kafka)

Uses only the Kinetica REST API (/execute/sql, /insert/records/json), so it
needs nothing beyond the Python standard library. Connection settings: see
kinetica.py.
"""

import argparse
import csv
import glob
import json
import os
import sys
import time

import kinetica
from run_sql import run_file

HERE = os.path.dirname(os.path.abspath(__file__))
SQL = os.path.join(HERE, "sql")
SENSORS = ["radar", "rf", "eoir", "remoteid", "adsb"]
BATCH = 10000


def batches(rows, n=BATCH):
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


def load_jsonl(table, path):
    with open(path) as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return sum(kinetica.insert_json(table, b) for b in batches(rows))


def load_csv(table, path, types):
    with open(path, newline="") as f:
        rows = []
        for r in csv.DictReader(f):
            for k, v in list(r.items()):
                if v == "":
                    r[k] = None
                elif types.get(k) == float:
                    r[k] = float(v)
                elif types.get(k) == bool:
                    r[k] = v == "True"
            rows.append(r)
    return sum(kinetica.insert_json(table, b) for b in batches(rows))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=os.path.join(HERE, "data"))
    p.add_argument("--reset", action="store_true", help="DROP SCHEMA ... CASCADE before loading")
    p.add_argument("--tables-only", action="store_true", help="create tables and reference data only")
    p.add_argument("--adsb-view", help="SQL file that redefines v_adsb over your own ADS-B table "
                   "(run after 03_views.sql), e.g. sql/optional/adsb_from_your_table.sql")
    a = p.parse_args()
    print(f"Kinetica {kinetica.URL}  schema {kinetica.SCHEMA}")

    if a.reset:
        kinetica.sql("DROP SCHEMA IF EXISTS track_fusion CASCADE")
        print(f"dropped schema {kinetica.SCHEMA}")

    ok = run_file(os.path.join(SQL, "01_tables.sql"), quiet=True) and \
        run_file(os.path.join(SQL, "02_reference.sql"), quiet=True)
    if not ok:
        sys.exit(1)
    if a.tables_only:
        return

    for s in SENSORS:
        path = os.path.join(a.data, f"{s}.jsonl")
        if not os.path.exists(path):
            sys.exit(f"missing {path}: run generate.py first (JSON output)")
        kinetica.sql(f"DELETE FROM track_fusion.raw_{s} WHERE 1 = 1")
        t0 = time.time()
        n = load_jsonl(f"raw_{s}", path)
        print(f"  raw_{s:9s} {n:7d} rows  ({time.time() - t0:.1f}s)")
    kinetica.sql("DELETE FROM track_fusion.truth_objects WHERE 1 = 1")
    kinetica.sql("DELETE FROM track_fusion.truth_positions WHERE 1 = 1")
    n = load_csv("truth_objects", os.path.join(a.data, "truth_objects.csv"), {"registered": bool})
    m = load_csv("truth_positions", os.path.join(a.data, "truth_positions.csv"),
                 {"lat": float, "lon": float, "alt_m": float})
    print(f"  truth_objects {n} rows, truth_positions {m} rows")

    for path in sorted(glob.glob(os.path.join(SQL, "0[3-6]_*.sql"))):
        if not run_file(path, quiet=True):
            sys.exit(1)
        if a.adsb_view and os.path.basename(path).startswith("03_"):
            if not run_file(a.adsb_view, quiet=True):
                sys.exit(1)
    print("done. Next: python3 run_sql.py sql/07_checks.sql")


if __name__ == "__main__":
    main()
