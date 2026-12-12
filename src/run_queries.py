"""Run the Cypher queries in queries/ and save each result as CSV in results/.

Usage (from the repository root, Neo4j running):
    python -m src.run_queries            # every queries/*.cypher file, in name order
    python -m src.run_queries q0         # only files whose name starts with q0
"""
from __future__ import annotations

import csv
import sys

from src import config as C
from src.db import get_driver


def main(prefix: str = "") -> None:
    C.RESULTS.mkdir(exist_ok=True)
    driver = get_driver()
    try:
        for path in sorted(C.QUERIES.glob(f"{prefix}*.cypher")):
            query = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines()
                              if not l.strip().startswith("//")).strip().rstrip(";")
            records, summary, keys = driver.execute_query(query, database_=C.NEO4J_DATABASE)
            out = C.RESULTS / f"{path.stem}.csv"
            with out.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(keys)
                w.writerows([r[k] for k in keys] for r in records)
            print(f"\n== {path.name}  ({len(records)} rows -> {out.relative_to(C.ROOT)})")
            print(" | ".join(keys))
            for r in records:
                print(" | ".join(str(r[k]) for k in keys))
    finally:
        driver.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
