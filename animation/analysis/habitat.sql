-- Habitat statistics for the film (analysis/cwhr-*.csv), run on the duckdb-geo
-- MCP server on 12 December 2026. Habitat is CWHR (CAL FIRE FVEG 2022, about 60
-- classes) as fractional res-10 H3 cover. "Conserved" means GAP 1 or 2 in the
-- 2025 CA 30x30 terrestrial conserved areas, the share California counts toward
-- 30x30. The 2021 fires are the twelve CAL FIRE perimeters of 1,000 acres or more
-- from 2021 whose cells average north of 39.3 degrees (calfire-2021-north.csv).
-- The region is the seven counties Siskiyou, Modoc, Shasta, Lassen, Plumas,
-- Tehama and Trinity, by each conserved unit's county.

-- 1. Statewide area and GAP 1-2 area of each habitat type (cwhr-statewide.csv).
WITH ca AS (SELECT DISTINCT h8, h0 FROM read_parquet('https://s3-west.nrp-nautilus.io/public-census/census-2024/state/hex/h0=*/data_0.parquet') WHERE STUSPS = 'CA'),
a AS (SELECT c.whrnum, c.h10, c.h0, c.frac FROM read_parquet('https://s3-west.nrp-nautilus.io/public-ca30x30/cwhr/hex-fractions/h0=*/data_0.parquet', hive_partitioning = true) c SEMI JOIN ca USING (h8, h0)),
b AS (SELECT h10, h0, w1 + w2 AS f FROM read_parquet('https://s3-west.nrp-nautilus.io/public-ca30x30/conserved-areas-terrestrial-2025/hex-weights/h0=*/data_0.parquet', hive_partitioning = true))
SELECT a.whrnum, round(SUM(a.frac * h3_cell_area(a.h10, 'km^2')) * 247.105)::BIGINT AS ca_acres,
       round(SUM(a.frac * COALESCE(b.f, 0) * h3_cell_area(a.h10, 'km^2')) * 247.105)::BIGINT AS gap12_acres
FROM a LEFT JOIN b USING (h10, h0) GROUP BY 1 ORDER BY 1;

-- 2. Habitat burned in the 2021 northern fires (cwhr-burned-2021.csv).
WITH f AS (SELECT DISTINCT h10, h8, h0 FROM read_parquet('s3://public-fire/calfire-2025/firep/hex/h0=*/data_0.parquet')
  WHERE _cng_fid IN (1667,1668,1670,1671,1672,1673,1675,1679,1681,1682,1685,1691)),
a AS (SELECT c.whrnum, c.h10, c.frac FROM read_parquet('https://s3-west.nrp-nautilus.io/public-ca30x30/cwhr/hex-fractions/h0=*/data_0.parquet', hive_partitioning = true) c SEMI JOIN f USING (h10, h0))
SELECT whrnum, round(SUM(frac * h3_cell_area(h10, 'km^2')) * 247.105)::BIGINT AS burned_acres FROM a GROUP BY 1 ORDER BY 2 DESC;

-- 3. Habitat on GAP 1-2 lands in the region, owned outright or under easement
--    (cwhr-conserved-region.csv).
WITH u AS (SELECT h10, h0, max(Easement) AS ease FROM read_parquet('s3://public-ca30x30/conserved-areas-terrestrial-2025/hex/h0=*/data_0.parquet', hive_partitioning = true)
   WHERE CA_Count_1 IN ('Siskiyou','Modoc','Shasta','Lassen','Plumas','Tehama','Trinity') AND reGAP IN (1, 2) GROUP BY 1, 2),
a AS (SELECT c.whrnum, c.h10, c.h0, c.frac FROM read_parquet('https://s3-west.nrp-nautilus.io/public-ca30x30/cwhr/hex-fractions/h0=*/data_0.parquet', hive_partitioning = true) c SEMI JOIN u USING (h10, h0))
SELECT a.whrnum, round(SUM(a.frac * h3_cell_area(a.h10,'km^2') * (u.ease = 0)::INT) * 247.105)::BIGINT AS fee_acres,
       round(SUM(a.frac * h3_cell_area(a.h10,'km^2') * (u.ease = 1)::INT) * 247.105)::BIGINT AS easement_acres
FROM a JOIN u USING (h10, h0) GROUP BY 1;

-- 4. The res-9 habitat hex map drawn in the film: register_hex_tiles (agg MAX,
--    min_res 5) on this query. Each cell carries its dominant habitat type, whether
--    it burned in 2021 and whether it is conserved (1 owned, 2 easement).
--    Tiles: https://duckdb-mcp.nrp-nautilus.io/tiles/hex/8db3aaf8086bae5d/{z}/{x}/{y}.pbf
WITH f AS (SELECT DISTINCT h10, h0, 1 AS burned, 0 AS cons FROM read_parquet('s3://public-fire/calfire-2025/firep/hex/h0=*/data_0.parquet', hive_partitioning = true)
  WHERE _cng_fid IN (1667,1668,1670,1671,1672,1673,1675,1679,1681,1682,1685,1691)),
u AS (SELECT h10, h0, 0 AS burned, 1 + max(Easement) AS cons FROM read_parquet('s3://public-ca30x30/conserved-areas-terrestrial-2025/hex/h0=*/data_0.parquet', hive_partitioning = true)
   WHERE CA_Count_1 IN ('Siskiyou','Modoc','Shasta','Lassen','Plumas','Tehama','Trinity') AND reGAP IN (1, 2) GROUP BY 1, 2),
m AS (SELECT h10, h0, max(burned) AS burned, max(cons) AS cons FROM (SELECT * FROM f UNION ALL SELECT * FROM u) GROUP BY 1, 2),
c AS (SELECT c.h9, c.h10, c.h0, c.whrnum FROM read_parquet('https://s3-west.nrp-nautilus.io/public-ca30x30/cwhr/hex/h0=*/data_0.parquet', hive_partitioning = true) c SEMI JOIN m USING (h10, h0))
SELECT c.h9, MODE(c.whrnum)::INT AS whrnum, max(m.burned) AS burned, max(m.cons) AS cons
FROM c JOIN m USING (h10, h0) WHERE c.whrnum > 0 GROUP BY c.h9;
