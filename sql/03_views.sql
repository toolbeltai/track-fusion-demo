-- 03  Normalised sensor views
--
-- One view per sensor that
--   * corrects the sensor clock: ts_c = ts - sensors.clock_offset_ms
--   * converts to common units (metres, m/s, degrees true)
--   * adds t_ms / t_sec: the corrected time as epoch milliseconds / whole
--     seconds (used for time differences and candidate bucketing)
-- ts_c is CAST to DATETIME explicitly: ASOF needs a DATETIME or numeric
-- argument, and TIMESTAMPADD with a column offset doesn't type as one.
-- Everything after this file reads these views, never the raw tables.

CREATE OR REPLACE VIEW track_fusion.v_radar AS
SELECT r.seq, r.radar_track_id, r.ts,
       CAST(TIMESTAMPADD(MILLISECOND, -s.clock_offset_ms, r.ts) AS DATETIME) AS ts_c,
       CAST(r.ts AS BIGINT) - s.clock_offset_ms AS t_ms,
       FLOOR((CAST(r.ts AS BIGINT) - s.clock_offset_ms) / 1000) AS t_sec,
       r.lat, r.lon, r.alt_m, r.speed_mps, r.heading_deg, r.vz_mps, r.rcs_dbsm, r.quality, r.corr_id
FROM track_fusion.raw_radar r
JOIN track_fusion.sensors s ON s.sensor_id = r.sensor_id;

CREATE OR REPLACE VIEW track_fusion.v_rf AS
SELECT r.seq, r.emitter_id, r.ts,
       CAST(TIMESTAMPADD(MILLISECOND, -s.clock_offset_ms, r.ts) AS DATETIME) AS ts_c,
       CAST(r.ts AS BIGINT) - s.clock_offset_ms AS t_ms,
       FLOOR((CAST(r.ts AS BIGINT) - s.clock_offset_ms) / 1000) AS t_sec,
       r.protocol, r.classification, r.freq_mhz, r.rssi_dbm, r.bearing_deg,
       s.lat AS sensor_lat, s.lon AS sensor_lon, s.gate_deg, r.corr_id
FROM track_fusion.raw_rf r
JOIN track_fusion.sensors s ON s.sensor_id = r.sensor_id;

CREATE OR REPLACE VIEW track_fusion.v_eoir AS
SELECT r.seq, r.eoir_track_id, r.ts,
       CAST(TIMESTAMPADD(MILLISECOND, -s.clock_offset_ms, r.ts) AS DATETIME) AS ts_c,
       CAST(r.ts AS BIGINT) - s.clock_offset_ms AS t_ms,
       FLOOR((CAST(r.ts AS BIGINT) - s.clock_offset_ms) / 1000) AS t_sec,
       r.object_class, r.class_conf, r.bearing_deg, r.elevation_deg, r.est_range_m,
       r.est_lat AS lat, r.est_lon AS lon, r.est_alt_m AS alt_m,
       s.lat AS sensor_lat, s.lon AS sensor_lon, s.gate_deg, r.corr_id
FROM track_fusion.raw_eoir r
JOIN track_fusion.sensors s ON s.sensor_id = r.sensor_id;

CREATE OR REPLACE VIEW track_fusion.v_remoteid AS
SELECT r.seq, r.uas_id, r.ts,
       CAST(TIMESTAMPADD(MILLISECOND, -s.clock_offset_ms, r.ts) AS DATETIME) AS ts_c,
       CAST(r.ts AS BIGINT) - s.clock_offset_ms AS t_ms,
       FLOOR((CAST(r.ts AS BIGINT) - s.clock_offset_ms) / 1000) AS t_sec,
       r.lat, r.lon, r.alt_m, r.speed_mps, r.heading_deg, r.operator_lat, r.operator_lon,
       s.gate_m, r.corr_id
FROM track_fusion.raw_remoteid r
JOIN track_fusion.sensors s ON s.sensor_id = r.sensor_id;

CREATE OR REPLACE VIEW track_fusion.v_adsb AS
SELECT r.seq, r.icao24, r.callsign, r.ts,
       CAST(TIMESTAMPADD(MILLISECOND, -s.clock_offset_ms, r.ts) AS DATETIME) AS ts_c,
       CAST(r.ts AS BIGINT) - s.clock_offset_ms AS t_ms,
       FLOOR((CAST(r.ts AS BIGINT) - s.clock_offset_ms) / 1000) AS t_sec,
       r.lat, r.lon,
       r.alt_ft * 0.3048 AS alt_m,
       r.gs_kts * 0.514444 AS speed_mps,
       r.track_deg AS heading_deg,
       s.gate_m, r.corr_id
FROM track_fusion.raw_adsb r
JOIN track_fusion.sensors s ON s.sensor_id = r.sensor_id;

-- Track-shaped view of the radar tracks. Kinetica treats any table or view
-- with TRACKID, x, y and TIMESTAMP columns as tracks: the WMS service can draw
-- them as lines server-side (STYLES=raster, DOTRACKS=true) and the ST_TRACK*
-- functions take them directly.
CREATE OR REPLACE VIEW track_fusion.v_radar_tracks AS
SELECT radar_track_id AS TRACKID,
       lon AS x,
       lat AS y,
       ts_c AS "TIMESTAMP",
       alt_m, speed_mps, heading_deg, rcs_dbsm
FROM track_fusion.v_radar;
