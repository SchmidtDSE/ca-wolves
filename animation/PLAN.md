# Animated wolves, migrations and fire

This folder holds a MapLibre animation of collared wolves, ungulate migrations and wildfire
in California, served at https://ca-wolves-migrations.nrp-nautilus.io/, and the tools that
record it as a film. It is adapted from the Wyoming prototype in
boettiger-lab/wyoming-public-demo (`animation/`), whose PLAN.md describes the rendering method.

## Data

**Every layer comes from a published dataset or a query on the duckdb-geo MCP server.**

- `data/tracks.json.gz` comes from `scripts/build_tracks.py --state CA`. It holds 4,204 USGS
  migration tracks in 28 herds, collared from 1999 to 2024.
- `data/wolf-paths.json` comes from `scripts/build_wolf_paths.py` and the CDFW history asset.
  It lists the cells CDFW reported for each of 20 collared wolves since 10 April 2026, with
  anonymous ids. The script joins each wolf's labels from before and after CDFW's renaming on
  1 July 2026.
- `analysis/calfire-fires.csv` holds 245 CAL FIRE perimeters of 1,000 acres or more from 2000
  on that touch a dated route or a wolf cell (`calfire-fires.sql`).
  `analysis/calfire-2021-north.csv` holds the twelve 2021 fires of that size in northern
  California.
- `analysis/habitat.sql` gives the habitat figures:
  - `cwhr-statewide.csv` has each CWHR type's statewide area and its GAP 1–2 share.
  - `cwhr-burned-2021.csv` has the habitat burned in the twelve 2021 fires.
  - `cwhr-conserved-region.csv` has the habitat on GAP 1–2 land in seven northern counties.
  - The res-9 habitat hex map is served as vector tiles by the MCP server.

**Wolves are drawn as paths between cell centres, with the cell itself tinted.** CDFW
publishes only resolution-6 cells (about 37 km²). The dot moves between centres during the
last half day before the next report. A move of more than three cells is drawn as a jump with
no line. The page and the film both say that the route between cells was not observed.

## Clocks

- **Years:** the live page's default plays 2000 to December 2026 in calendar order. The clock
  slows when the wolf record starts.
- **Season:** everything folds onto one year from 1 January. That covers migrations from every
  year, the 2026 wolves and the 2021 northern fires. The datasets do not overlap in time, and
  the film's first caption says so.

## Film

`storyboards/fire-season.json` is rendered by `render/record.py`. A shot can set or fade the
page's film state through `window.anim.setState`. The film runs in this order:

1. A globe opens and the camera descends to Mount Shasta in July.
2. The camera holds on the mountain in 3D as the Antelope fire starts.
3. It pulls back over northern California as the twelve fires burn.
4. A caption explains what the wolf paths mean.
5. The camera zooms through the nested H3 grid, resolutions 6 to 10, and back out.
6. Habitat appears inside the 2021 fires, with a statistics panel.
7. Habitat appears on 30x30 conserved land and easements, with a second panel.

The panels compare each habitat type with its statewide representation. Of 45 natural CWHR
types, 26 have less than 30% of their statewide area on GAP 1–2 land.

## Progress

- 2026-12-12: Deployed the years animation with wolf cells (PR #97).
- 2026-12-12: Added the season clock from 1 January, wolf paths, the 2021 fires in season mode,
  film layers, habitat analysis and the storyboard. The preview render is in progress.

## Full-size render on cirrus

The 1080p film is rendered by one Armada job on cirrus (`animation/render/cirrus/`).
`job.py REF` writes the job file; the job clones ca-wolves at REF, renders with 16
workers, copies frames to the cirrus RustFS (https://s3.carlboettiger.info) every 5 minutes so an evicted job resumes, and
uploads `film.mp4` to the `ca-wolves-film` bucket. The job needs the Secret
`ca-wolves-minio` in `armada-jobs`, holding a key scoped to that bucket.
