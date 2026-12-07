#!/usr/bin/env python3
"""Run one or more .sql files against Kinetica and print query results.

    python3 run_sql.py sql/07_checks.sql
    python3 run_sql.py sql/03_views.sql sql/04_fusion_by_id.sql --quiet
    python3 run_sql.py my_query.sql --csv out.csv   # last query's rows to CSV

Connection settings: see kinetica.py (KINETICA_URL, KINETICA_USER,
KINETICA_PASSWORD, TFD_SCHEMA).
"""

import argparse
import csv
import sys
import time

import kinetica


def run_file(path, quiet=False, max_rows=60, csv_path=None):
    with open(path) as f:
        stmts = kinetica.split_statements(f.read())
    print(f"== {path} ({len(stmts)} statements)")
    for comment, stmt in stmts:
        first = " ".join(stmt.split())[:90]
        t0 = time.time()
        try:
            headers, result = kinetica.sql(stmt)
        except kinetica.KineticaError as e:
            print(f"FAILED: {first}\n  {e}")
            return False
        dt = time.time() - t0
        if headers is None:
            if not quiet:
                print(f"  ok ({dt:.1f}s)  {first}")
        else:
            if csv_path:
                with open(csv_path, "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(headers)
                    w.writerows(result)
                print(f"  wrote {len(result)} rows to {csv_path}")
                continue
            title = comment.splitlines()[0] if comment else first
            print(f"\n-- {title}  [{len(result)} rows, {dt:.1f}s]")
            print(kinetica.format_table(headers, result, max_rows))
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+")
    p.add_argument("--quiet", action="store_true", help="don't echo DDL statements")
    p.add_argument("--max-rows", type=int, default=60)
    p.add_argument("--csv", help="write query results to this CSV file instead of printing them")
    a = p.parse_args()
    print(f"Kinetica {kinetica.URL}  schema {kinetica.SCHEMA}")
    for path in a.files:
        if not run_file(path, a.quiet, a.max_rows, a.csv):
            sys.exit(1)


if __name__ == "__main__":
    main()
