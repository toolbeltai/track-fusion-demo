-- 05  Fusion approach B: blind association (no shared id)
--
-- corr_id is NOT used anywhere in this file except to carry it through for
-- scoring in 07_checks.sql. Radar tracks are the anchor; every other sensor
-- track (RF emitter, EO/IR track, Remote ID serial, ADS-B address) is
-- associated to a radar track in four steps:
--
--   1. Candidates (time gate + loose space gate). Each sensor report is paired
--      with radar tracks that have an update within +/-1 s of it (equi-join on
--      corrected whole seconds, radar side widened to t-1..t+1) and that sit
--      roughly in the right place (3x the gate).
--   2. Align, then score. ASOF picks, for each candidate pair, the radar update
--      at or just before the sensor report (window [-1.5 s, 0], MAX). The radar
--      position is dead-reckoned forward by its own velocity to the exact
--      report time, then compared:
--        Remote ID, ADS-B   distance / gate_m
--        RF (bearing only)  bearing difference / gate_deg
--        EO/IR              sqrt((bearing diff / gate_deg)^2 + (range diff / 15% of range)^2)
--      Pairs with score > 1 are outside the gate and dropped.
--   3. Best match per report: lowest score wins.
--   4. Track-level vote: per sensor track and 60 s window, the radar track
--      that won most reports gets the association if it won at least 3 reports
--      and at least half of the reports that matched any radar track (reports
--      outside radar cover, e.g. ADS-B beyond radar range, don't count).
--      Voting over a window is what separates the crossing pair: at closest
--      approach single reports are ambiguous, but the window majority isn't.

CREATE OR REPLACE MATERIALIZED VIEW track_fusion.fusion_candidates
REFRESH EVERY 10 SECONDS AS
WITH rb AS (            -- radar updates, each copied into t-1, t, t+1 second buckets
    SELECT r.radar_track_id, r.t_sec + d.d AS b, r.lat, r.lon
    FROM track_fusion.v_radar r
    CROSS JOIN (SELECT -1 AS d UNION ALL SELECT 0 UNION ALL SELECT 1) d
),
c_rid AS (
    SELECT DISTINCT s.seq, rb.radar_track_id
    FROM track_fusion.v_remoteid s JOIN rb ON rb.b = s.t_sec
    WHERE GEODIST(s.lon, s.lat, rb.lon, rb.lat) < 3 * s.gate_m
),
c_adsb AS (
    SELECT DISTINCT s.seq, rb.radar_track_id
    FROM track_fusion.v_adsb s JOIN rb ON rb.b = s.t_sec
    WHERE GEODIST(s.lon, s.lat, rb.lon, rb.lat) < 3 * s.gate_m
),
c_rf AS (
    SELECT DISTINCT s.seq, rb.radar_track_id
    FROM track_fusion.v_rf s JOIN rb ON rb.b = s.t_sec
    WHERE s.classification <> 'wifi'          -- attribute gate: only drone links
      AND 180 - ABS(MOD(DEGREES(ATAN2((rb.lon - s.sensor_lon) * COS(RADIANS(s.sensor_lat)),
                                       rb.lat - s.sensor_lat)) - s.bearing_deg + 720, 360) - 180) < 3 * s.gate_deg
),
c_eo AS (
    SELECT DISTINCT s.seq, rb.radar_track_id
    FROM track_fusion.v_eoir s JOIN rb ON rb.b = s.t_sec
    WHERE 180 - ABS(MOD(DEGREES(ATAN2((rb.lon - s.sensor_lon) * COS(RADIANS(s.sensor_lat)),
                                       rb.lat - s.sensor_lat)) - s.bearing_deg + 720, 360) - 180) < 3 * s.gate_deg
),
-- step 2: ASOF-align each candidate to the radar update at/before the report,
-- dead-reckon that update to the report time (p_lat, p_lon)
a_rid AS (
    SELECT 'remoteid' AS sensor_type, s.uas_id AS sensor_track_id, s.seq, s.t_ms, s.ts_c,
           c.radar_track_id, s.lat, s.lon, s.gate_m, s.corr_id,
           r.lat + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * COS(RADIANS(r.heading_deg)) / 111132.0 AS p_lat,
           r.lon + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * SIN(RADIANS(r.heading_deg))
                   / (111320.0 * COS(RADIANS(r.lat))) AS p_lon
    FROM c_rid c
    JOIN track_fusion.v_remoteid s ON s.seq = c.seq
    JOIN track_fusion.v_radar r ON r.radar_track_id = c.radar_track_id
     AND ASOF(s.ts_c, r.ts_c, INTERVAL '-1.5' SECOND, INTERVAL '0' SECOND, MAX)
),
a_adsb AS (
    SELECT 'adsb' AS sensor_type, s.icao24 AS sensor_track_id, s.seq, s.t_ms, s.ts_c,
           c.radar_track_id, s.lat, s.lon, s.gate_m, s.corr_id,
           r.lat + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * COS(RADIANS(r.heading_deg)) / 111132.0 AS p_lat,
           r.lon + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * SIN(RADIANS(r.heading_deg))
                   / (111320.0 * COS(RADIANS(r.lat))) AS p_lon
    FROM c_adsb c
    JOIN track_fusion.v_adsb s ON s.seq = c.seq
    JOIN track_fusion.v_radar r ON r.radar_track_id = c.radar_track_id
     AND ASOF(s.ts_c, r.ts_c, INTERVAL '-1.5' SECOND, INTERVAL '0' SECOND, MAX)
),
a_rf AS (
    SELECT 'rf' AS sensor_type, s.emitter_id AS sensor_track_id, s.seq, s.t_ms, s.ts_c,
           c.radar_track_id, s.bearing_deg, s.sensor_lat, s.sensor_lon, s.gate_deg, s.corr_id,
           r.lat + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * COS(RADIANS(r.heading_deg)) / 111132.0 AS p_lat,
           r.lon + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * SIN(RADIANS(r.heading_deg))
                   / (111320.0 * COS(RADIANS(r.lat))) AS p_lon
    FROM c_rf c
    JOIN track_fusion.v_rf s ON s.seq = c.seq
    JOIN track_fusion.v_radar r ON r.radar_track_id = c.radar_track_id
     AND ASOF(s.ts_c, r.ts_c, INTERVAL '-1.5' SECOND, INTERVAL '0' SECOND, MAX)
),
a_eo AS (
    SELECT 'eoir' AS sensor_type, s.eoir_track_id AS sensor_track_id, s.seq, s.t_ms, s.ts_c,
           c.radar_track_id, s.bearing_deg, s.est_range_m, s.sensor_lat, s.sensor_lon, s.gate_deg, s.corr_id,
           r.lat + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * COS(RADIANS(r.heading_deg)) / 111132.0 AS p_lat,
           r.lon + r.speed_mps * (s.t_ms - r.t_ms) / 1000.0 * SIN(RADIANS(r.heading_deg))
                   / (111320.0 * COS(RADIANS(r.lat))) AS p_lon
    FROM c_eo c
    JOIN track_fusion.v_eoir s ON s.seq = c.seq
    JOIN track_fusion.v_radar r ON r.radar_track_id = c.radar_track_id
     AND ASOF(s.ts_c, r.ts_c, INTERVAL '-1.5' SECOND, INTERVAL '0' SECOND, MAX)
)
SELECT sensor_type, sensor_track_id, seq, t_ms, ts_c, radar_track_id, corr_id,
       GEODIST(lon, lat, p_lon, p_lat) / gate_m AS score
FROM a_rid
UNION ALL
SELECT sensor_type, sensor_track_id, seq, t_ms, ts_c, radar_track_id, corr_id,
       GEODIST(lon, lat, p_lon, p_lat) / gate_m AS score
FROM a_adsb
UNION ALL
SELECT sensor_type, sensor_track_id, seq, t_ms, ts_c, radar_track_id, corr_id,
       (180 - ABS(MOD(DEGREES(ATAN2((p_lon - sensor_lon) * COS(RADIANS(sensor_lat)), p_lat - sensor_lat))
                      - bearing_deg + 720, 360) - 180)) / gate_deg AS score
FROM a_rf
UNION ALL
SELECT sensor_type, sensor_track_id, seq, t_ms, ts_c, radar_track_id, corr_id,
       SQRT(POWER((180 - ABS(MOD(DEGREES(ATAN2((p_lon - sensor_lon) * COS(RADIANS(sensor_lat)), p_lat - sensor_lat))
                                 - bearing_deg + 720, 360) - 180)) / gate_deg, 2)
          + POWER((GEODIST(sensor_lon, sensor_lat, p_lon, p_lat) - est_range_m)
                  / (0.15 * GEODIST(sensor_lon, sensor_lat, p_lon, p_lat)), 2)) AS score
FROM a_eo;

-- Steps 3 + 4: best match per report, then a majority vote per sensor track
-- and 60 s window. win = whole minutes since the epoch (corrected time).
CREATE OR REPLACE MATERIALIZED VIEW track_fusion.fusion_assoc
REFRESH EVERY 10 SECONDS AS
WITH best AS (
    SELECT sensor_type, sensor_track_id, seq, t_ms, radar_track_id, score,
           ROW_NUMBER() OVER (PARTITION BY sensor_type, seq ORDER BY score) AS rn
    FROM track_fusion.fusion_candidates
    WHERE score <= 1
),
votes AS (
    SELECT sensor_type, sensor_track_id, FLOOR(t_ms / 60000) AS win, radar_track_id,
           COUNT(*) AS votes, AVG(score) AS avg_score
    FROM best
    WHERE rn = 1
    GROUP BY sensor_type, sensor_track_id, FLOOR(t_ms / 60000), radar_track_id
),
ranked AS (
    SELECT v.*,
           ROW_NUMBER() OVER (PARTITION BY sensor_type, sensor_track_id, win ORDER BY votes DESC, avg_score) AS vr,
           SUM(votes) OVER (PARTITION BY sensor_type, sensor_track_id, win) AS gated
    FROM votes v
),
reports AS (            -- every report per sensor track and window, matched or not (for context)
    SELECT 'remoteid' AS sensor_type, uas_id AS sensor_track_id, FLOOR(t_ms / 60000) AS win, COUNT(*) AS n
    FROM track_fusion.v_remoteid GROUP BY uas_id, FLOOR(t_ms / 60000)
    UNION ALL
    SELECT 'adsb', icao24, FLOOR(t_ms / 60000), COUNT(*)
    FROM track_fusion.v_adsb GROUP BY icao24, FLOOR(t_ms / 60000)
    UNION ALL
    SELECT 'rf', emitter_id, FLOOR(t_ms / 60000), COUNT(*)
    FROM track_fusion.v_rf GROUP BY emitter_id, FLOOR(t_ms / 60000)
    UNION ALL
    SELECT 'eoir', eoir_track_id, FLOOR(t_ms / 60000), COUNT(*)
    FROM track_fusion.v_eoir GROUP BY eoir_track_id, FLOOR(t_ms / 60000)
)
SELECT k.sensor_type, k.sensor_track_id, k.win, k.radar_track_id,
       k.votes, k.gated, p.n AS reports, k.votes * 1.0 / k.gated AS vote_share, k.avg_score
FROM ranked k
JOIN reports p ON p.sensor_type = k.sensor_type AND p.sensor_track_id = k.sensor_track_id AND p.win = k.win
WHERE k.vr = 1 AND k.votes >= 3 AND k.votes >= 0.5 * k.gated;

-- Per radar track: what the other sensors say about it (whole track life).
CREATE OR REPLACE MATERIALIZED VIEW track_fusion.track_identity
REFRESH EVERY 10 SECONDS AS
WITH rt AS (
    SELECT radar_track_id, MIN(ts_c) AS first_seen, MAX(ts_c) AS last_seen, COUNT(*) AS updates,
           AVG(rcs_dbsm) AS avg_rcs_dbsm
    FROM track_fusion.v_radar GROUP BY radar_track_id
),
tv AS (                 -- total votes per (radar track, sensor track)
    SELECT radar_track_id, sensor_type, sensor_track_id, SUM(votes) AS votes
    FROM track_fusion.fusion_assoc GROUP BY radar_track_id, sensor_type, sensor_track_id
),
tr AS (                 -- if several tracks of one sensor type matched, keep the strongest
    SELECT tv.*, ROW_NUMBER() OVER (PARTITION BY radar_track_id, sensor_type ORDER BY votes DESC) AS rk
    FROM tv
),
a AS (
    SELECT radar_track_id,
           MAX(CASE WHEN sensor_type = 'remoteid' AND rk = 1 THEN sensor_track_id END) AS uas_id,
           MAX(CASE WHEN sensor_type = 'adsb'     AND rk = 1 THEN sensor_track_id END) AS icao24,
           MAX(CASE WHEN sensor_type = 'rf'       AND rk = 1 THEN sensor_track_id END) AS emitter_id,
           SUM(CASE WHEN sensor_type = 'eoir' THEN 1 ELSE 0 END) AS eoir_tracks
    FROM tr GROUP BY radar_track_id
),
eo AS (                 -- EO/IR class votes from associated EO/IR reports
    SELECT f.radar_track_id,
           AVG(CASE WHEN e.object_class IN ('small_uas', 'fixed_wing_uas') THEN 1.0 ELSE 0.0 END) AS uas_share,
           AVG(CASE WHEN e.object_class = 'fixed_wing_uas' THEN 1.0 ELSE 0.0 END) AS fixed_wing_share,
           AVG(CASE WHEN e.object_class = 'bird' THEN 1.0 ELSE 0.0 END) AS bird_share,
           AVG(CASE WHEN e.object_class = 'aircraft' THEN 1.0 ELSE 0.0 END) AS aircraft_share
    FROM track_fusion.fusion_assoc f
    JOIN track_fusion.v_eoir e ON f.sensor_type = 'eoir' AND e.eoir_track_id = f.sensor_track_id
                              AND FLOOR(e.t_ms / 60000) = f.win
    GROUP BY f.radar_track_id
)
SELECT rt.radar_track_id, rt.first_seen, rt.last_seen, rt.updates, rt.avg_rcs_dbsm,
       rt.updates >= 15 AS confirmed,
       a.uas_id, a.icao24, ad.callsign, a.emitter_id, COALESCE(a.eoir_tracks, 0) AS eoir_tracks,
       eo.uas_share, eo.bird_share,
       CASE
           WHEN a.icao24 IS NOT NULL                    THEN 'manned_aircraft'
           WHEN a.uas_id IS NOT NULL                    THEN 'cooperative_uas'
           WHEN a.emitter_id IS NOT NULL                THEN 'uas'
           WHEN eo.uas_share >= 0.5                     THEN 'uas'
           WHEN eo.aircraft_share >= 0.5                THEN 'aircraft_no_adsb'
           WHEN eo.bird_share >= 0.5                    THEN 'bird'
           ELSE 'unknown'
       END AS classification,
       CASE
           WHEN a.icao24 IS NOT NULL                    THEN 'cooperative_manned'
           WHEN reg.uas_id IS NOT NULL                  THEN 'authorised'
           WHEN a.uas_id IS NOT NULL                    THEN 'unauthorised_cooperative'
           ELSE 'non_cooperative'
       END AS auth_status
FROM rt
LEFT JOIN a ON a.radar_track_id = rt.radar_track_id
LEFT JOIN eo ON eo.radar_track_id = rt.radar_track_id
LEFT JOIN (SELECT icao24, MAX(callsign) AS callsign FROM track_fusion.v_adsb GROUP BY icao24) ad
       ON ad.icao24 = a.icao24
LEFT JOIN track_fusion.uas_registry reg
       ON reg.uas_id = a.uas_id AND rt.first_seen BETWEEN reg.valid_from AND reg.valid_to;

-- Fused picture: one row per radar update with whatever is associated to that
-- radar track in the same minute. This is the blind counterpart of fused_by_id.
CREATE OR REPLACE MATERIALIZED VIEW track_fusion.fused_blind
REFRESH EVERY 10 SECONDS AS
SELECT r.radar_track_id, r.ts_c AS ts, r.lat, r.lon, r.alt_m, r.speed_mps, r.heading_deg, r.rcs_dbsm,
       MAX(CASE WHEN f.sensor_type = 'rf'       THEN f.sensor_track_id END) AS emitter_id,
       MAX(CASE WHEN f.sensor_type = 'eoir'     THEN f.sensor_track_id END) AS eoir_track_id,
       MAX(CASE WHEN f.sensor_type = 'remoteid' THEN f.sensor_track_id END) AS uas_id,
       MAX(CASE WHEN f.sensor_type = 'adsb'     THEN f.sensor_track_id END) AS icao24,
       1 + COUNT(DISTINCT f.sensor_type) AS sensor_count,
       MAX(i.classification) AS classification,
       MAX(i.auth_status) AS auth_status
FROM track_fusion.v_radar r
LEFT JOIN track_fusion.fusion_assoc f
       ON f.radar_track_id = r.radar_track_id AND f.win = FLOOR(r.t_ms / 60000)
LEFT JOIN track_fusion.track_identity i ON i.radar_track_id = r.radar_track_id
GROUP BY r.radar_track_id, r.ts_c, r.lat, r.lon, r.alt_m, r.speed_mps, r.heading_deg, r.rcs_dbsm;
