-- Export aircraft from your ADS-B table for generate.py --adsb-csv, so the
-- synthetic radar and EO/IR "see" your real aircraft. Edit the table, column
-- names, time window and the site position/radius (metres), then:
--     python3 run_sql.py sql/optional/export_adsb_for_generator.sql --csv adsb_export.csv
SELECT LOWER(hex) AS icao24, TRIM(flight) AS callsign, seen_at AS ts, lat, lon, alt_baro AS alt_ft
FROM my_feed.adsb_positions
WHERE seen_at BETWEEN '2026-01-15 16:00:00' AND '2026-01-15 16:30:00'
  AND lat IS NOT NULL AND lon IS NOT NULL
  AND GEODIST(lon, lat, -98.4000, 38.6000) < 15000
ORDER BY seen_at;
