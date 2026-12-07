-- Use your real ADS-B feed instead of the generated one.
--
-- Everything downstream (both fusion approaches, track identity, alerts)
-- reads track_fusion.v_adsb, never raw_adsb. Point that view at your own
-- table and real aircraft flow through fusion next to the synthetic sensors.
--
-- 1. Replace my_feed.adsb_positions with your table.
-- 2. Map your column names on the left. The names below follow the common
--    readsb/dump1090 JSON fields; OpenSky-style feeds use icao24, callsign,
--    time_position, latitude, longitude, baro_altitude (m), velocity (m/s),
--    true_track, vertical_rate (m/s): adjust the unit conversions too.
-- 3. Run it after 03_views.sql and before 04-06:
--        python3 load.py --adsb-view sql/optional/adsb_from_your_table.sql
--
-- Your timestamps must be UTC. ADS-B time is GNSS-derived, so the clock offset
-- for ADSB-1 in the sensors table stays 0. corr_id is 'ADSB-<icao24>', which
-- matches the object ids generate.py --adsb-csv gives your aircraft, so the
-- accuracy query in 07_checks.sql also scores real aircraft.

CREATE OR REPLACE VIEW track_fusion.v_adsb AS
SELECT ROW_NUMBER() OVER (ORDER BY a.seen_at, a.hex, a.lat, a.lon) AS seq,
       LOWER(a.hex)                                AS icao24,
       TRIM(a.flight)                              AS callsign,
       a.seen_at                                   AS ts,
       CAST(TIMESTAMPADD(MILLISECOND, -s.clock_offset_ms, a.seen_at) AS DATETIME) AS ts_c,
       CAST(a.seen_at AS BIGINT) - s.clock_offset_ms AS t_ms,
       FLOOR((CAST(a.seen_at AS BIGINT) - s.clock_offset_ms) / 1000) AS t_sec,
       a.lat, a.lon,
       a.alt_baro * 0.3048                         AS alt_m,        -- feet -> metres
       a.gs * 0.514444                             AS speed_mps,    -- knots -> m/s
       a.track                                     AS heading_deg,
       s.gate_m,
       CONCAT('ADSB-', LOWER(a.hex))               AS corr_id
FROM my_feed.adsb_positions a
JOIN track_fusion.sensors s ON s.sensor_type = 'adsb'
WHERE a.lat IS NOT NULL AND a.lon IS NOT NULL
  AND GEODIST(a.lon, a.lat, s.lon, s.lat) < s.range_m                -- only what the site would hear
  AND a.seen_at BETWEEN (SELECT MIN(ts) FROM track_fusion.raw_radar)   -- only the window you are fusing
                    AND (SELECT MAX(ts) FROM track_fusion.raw_radar);
