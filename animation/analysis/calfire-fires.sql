-- CAL FIRE perimeters (FRAP 2025 release) from 2000 on, of 1,000 acres or more,
-- that touch a dated California migration route or a cell CDFW has reported for
-- a collared wolf since 10 April 2026. Run on the duckdb-geo MCP server; the
-- result is calfire-fires.csv. "Touch" is a shared H3 resolution-8 cell.
-- Two fires with no alarm date carry 1 July of their year; five have no
-- containment date, and the page then gives them 30 days.
WITH w AS (
  SELECT DISTINCT h3_latlng_to_cell(ST_Y(ST_Centroid(geometry)), ST_X(ST_Centroid(geometry)), 6) AS h6
  FROM read_parquet('https://rustfs.nrp-nautilus.io/public-ca-wolves/wolf_bins_history.parquet')
),
ca AS (
  SELECT _cng_fid FROM read_parquet('https://s3-west.nrp-nautilus.io/public-usgs-ungulate-migration/ungulate-routes.parquet')
  WHERE list_contains(string_split(state, ','), 'CA') AND first_date IS NOT NULL
),
cells AS (
  SELECT DISTINCT h3_cell_to_parent(r.h10, 8) AS h8, r.h0
  FROM read_parquet('s3://public-usgs-ungulate-migration/ungulate-routes/hex/h0=*/data_0.parquet') r
  SEMI JOIN ca USING (_cng_fid)
  UNION
  SELECT DISTINCT c AS h8, h3_cell_to_parent(c, 0) AS h0 FROM (SELECT unnest(h3_cell_to_children(h6, 8)) AS c FROM w)
),
f AS (
  SELECT DISTINCT h._cng_fid
  FROM read_parquet('s3://public-fire/calfire-2025/firep/hex/h0=*/data_0.parquet') h
  SEMI JOIN cells USING (h8, h0)
)
SELECT _cng_fid AS id, replace(coalesce(FIRE_NAME, 'UNNAMED'), ',', ' ') AS name,
       coalesce(strftime(ALARM_DATE, '%Y-%m-%d'), YEAR_::VARCHAR || '-07-01') AS alarm_date,
       strftime(CONT_DATE, '%Y-%m-%d') AS cont_date, round(GIS_ACRES)::BIGINT AS acres
FROM read_parquet('https://s3-west.nrp-nautilus.io/public-fire/calfire-2025/firep.parquet')
SEMI JOIN f USING (_cng_fid)
WHERE YEAR_ >= 2000 AND GIS_ACRES >= 1000
ORDER BY alarm_date;
