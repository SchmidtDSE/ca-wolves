#!/usr/bin/env python3
"""Each collared wolf's sequence of reported cells, for the animated map.

Reads the published history of the CDFW wolf-bins file and writes
animation/data/wolf-paths.json:

    {"origin": "2000-01-01", "wolves": [[[cell, start, end], ...], ...]}

One list per wolf, in time order. `cell` is the H3 resolution-6 cell CDFW
published (about 37 km2), and `start` and `end` are days since 1 January 2000
(UTC): the first version that listed the wolf in that cell, and the first later
version that listed it elsewhere or not at all. The page draws a dot moving
between cell centres and tints the cell itself, so the path is a label for a
sequence of cells, not an observed route.

Wolves are numbered in order of first report. No label, collar id or pack is
written. CDFW renamed its collars on 1 July 2026 (for example "Whaleback 1"
became "CA039 (previously Whaleback 1)"), and the tracker's labels carry both
forms; the "(previously ...)" text joins the two halves of a wolf's record.
Labels that are not collar ids (person names, one-off "Z..." entries seen in a
single version, and "GRI01M - B") are dropped.

Usage:
    build_wolf_paths.py HISTORY.parquet [--out animation/data/wolf-paths.json]
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import duckdb

ORIGIN = "2000-01-01"
NEW = re.compile(r"^(CA\d{3})")
OLD = re.compile(r"previously ([^)]+)\)")
OLD_FORM = re.compile(r"^(Whaleback|Harvey|Yowlumni|Grizzly|Lassen|Ice Cave|Diamond|Beyem Seyo)\b")


def wolf_id(label, origin, crosswalk):
    label = (label or "").strip()
    m = NEW.match(label)
    if m:
        return m.group(1)
    if label in crosswalk:
        return crosswalk[label]
    # "Grizzly" appears once with the new id in pack_origin, the fields swapped.
    if origin and NEW.match(origin):
        return NEW.match(origin).group(1)
    if OLD_FORM.match(label):
        return label        # an old-form id with no published new id
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("history")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "wolf-paths.json"))
    args = ap.parse_args()

    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial; INSTALL h3 FROM community; LOAD h3")
    rows = con.execute(
        f"""
        SELECT date_diff('second', TIMESTAMP '{ORIGIN}', snapshot_ts) / 86400.0 AS t, pack, pack_origin,
               h3_h3_to_string(h3_latlng_to_cell(ST_Y(ST_Centroid(geometry)), ST_X(ST_Centroid(geometry)), 6)) AS cell
        FROM read_parquet(?) ORDER BY t
        """, [args.history]).fetchall()
    versions = sorted({r[0] for r in rows})
    nxt = {a: b for a, b in zip(versions, versions[1:])}

    crosswalk = {}
    for _, label, _, _ in rows:
        m, o = NEW.match(label or ""), OLD.search(label or "")
        if m and o:
            crosswalk[o.group(1).strip()] = m.group(1)

    # cell held by each wolf in each version
    seen = defaultdict(dict)
    dropped = set()
    for t, label, origin, cell in rows:
        w = wolf_id(label, origin, crosswalk)
        if w is None:
            dropped.add(label)
            continue
        seen[w][t] = cell

    wolves = []
    for w, by_t in seen.items():
        runs = []
        for t in sorted(by_t):
            cell = by_t[t]
            if runs and runs[-1][0] == cell and runs[-1][3] == t:
                runs[-1][3] = nxt.get(t, t)
            else:
                runs.append([cell, t, t, nxt.get(t, t)])
        if len(runs) < 2:
            continue
        wolves.append([[c, round(s, 4), round(e, 4)] for c, s, _, e in runs])
    wolves.sort(key=lambda r: r[0][1])

    out = Path(args.out)
    out.write_text(json.dumps({"origin": ORIGIN, "wolves": wolves}, separators=(",", ":")))
    print(f"{len(wolves)} wolves, {sum(len(w) for w in wolves)} cell visits -> {out}")
    print("dropped labels:", sorted(dropped))


if __name__ == "__main__":
    main()
