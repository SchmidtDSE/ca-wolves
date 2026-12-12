#!/usr/bin/env python3
"""When each CDFW wolf cell was reported, for the animated map.

Reads the published history of the CDFW wolf-bins file (every distinct version
seen since 10 April 2026) and writes animation/data/wolf-cells.csv, one row per
interval in which a cell held at least one collar's reported location:

    cell,start,end

`cell` is the H3 resolution-6 cell CDFW published (about 37 km2). `start` is
the first version that listed it and `end` the first later version that did
not, both in UTC. A cell still listed in the latest version ends at that
version's time.

The rows carry no wolf, collar or pack identity. The animation shows where
cells were reported, not who was in them, so nothing finer than what CDFW
publishes, and no link between cells, enters the map.

Usage:
    build_wolf_cells.py HISTORY.parquet [--out animation/data/wolf-cells.csv]

HISTORY.parquet is the collection's `history` asset:
    https://rustfs.nrp-nautilus.io/public-ca-wolves/wolf_bins_history.parquet
"""
import argparse
from pathlib import Path

import duckdb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("history")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "wolf-cells.csv"))
    args = ap.parse_args()

    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial; INSTALL h3 FROM community; LOAD h3")
    rows = con.execute(
        """
        WITH v AS (   -- every published version, in order
          SELECT snapshot_ts, row_number() OVER (ORDER BY snapshot_ts) AS k
          FROM (SELECT DISTINCT snapshot_ts FROM read_parquet(?))
        ),
        occ AS (      -- cells listed in each version
          SELECT DISTINCT v.k,
                 h3_h3_to_string(h3_latlng_to_cell(ST_Y(ST_Centroid(h.geometry)), ST_X(ST_Centroid(h.geometry)), 6)) AS cell
          FROM read_parquet(?) h JOIN v USING (snapshot_ts)
        ),
        runs AS (     -- consecutive versions listing the same cell share a group
          SELECT cell, k, k - row_number() OVER (PARTITION BY cell ORDER BY k) AS g FROM occ
        ),
        spans AS (SELECT cell, min(k) AS k0, max(k) AS k1 FROM runs GROUP BY cell, g)
        SELECT s.cell,
               strftime(a.snapshot_ts, '%Y-%m-%dT%H:%M:%SZ') AS start,
               strftime(coalesce(b.snapshot_ts, e.snapshot_ts), '%Y-%m-%dT%H:%M:%SZ') AS "end"
        FROM spans s
        JOIN v a ON a.k = s.k0
        LEFT JOIN v b ON b.k = s.k1 + 1
        JOIN v e ON e.k = s.k1
        ORDER BY start, cell
        """,
        [args.history, args.history],
    ).fetchall()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("cell,start,end\n" + "".join(f"{c},{s},{e}\n" for c, s, e in rows))
    cells = {r[0] for r in rows}
    print(f"{len(rows)} intervals in {len(cells)} cells, {rows[0][1]} to {max(r[2] for r in rows)} -> {out}")


if __name__ == "__main__":
    main()
