-- 07  Checks: what did fusion get right, and did every scenario raise its alert?
-- Read-only. Run with: python3 run_sql.py sql/07_checks.sql

-- Rows per raw table
SELECT 'raw_radar' AS tbl, COUNT(*) AS n FROM track_fusion.raw_radar
UNION ALL SELECT 'raw_rf', COUNT(*) FROM track_fusion.raw_rf
UNION ALL SELECT 'raw_eoir', COUNT(*) FROM track_fusion.raw_eoir
UNION ALL SELECT 'raw_remoteid', COUNT(*) FROM track_fusion.raw_remoteid
UNION ALL SELECT 'raw_adsb', COUNT(*) FROM track_fusion.raw_adsb;

-- Approach A (shared id): per object, how many sensors back each radar update
SELECT entity_id, COUNT(*) AS radar_updates, AVG(sensor_count) AS avg_sensors,
       MAX(uas_id) AS uas_id, MAX(callsign) AS callsign, MAX(emitter_id) AS emitter_id,
       SUM(CASE WHEN eoir_class IS NOT NULL THEN 1 ELSE 0 END) AS with_eoir
FROM track_fusion.fused_by_id
GROUP BY entity_id
ORDER BY entity_id;

-- Approach B (blind): identity of each confirmed radar track, next to the truth
SELECT i.radar_track_id, t.truth_id, i.classification, i.auth_status, i.uas_id, i.callsign,
       i.emitter_id, i.eoir_tracks, i.updates
FROM track_fusion.track_identity i
JOIN (SELECT radar_track_id, MAX(corr_id) AS truth_id FROM track_fusion.v_radar GROUP BY radar_track_id) t
  ON t.radar_track_id = i.radar_track_id
WHERE i.confirmed
ORDER BY i.radar_track_id;

-- Blind fusion accuracy per sensor, scored against ground truth.
-- A report is "matchable" when its object has a radar track in the same minute.
--   correct   its sensor track was associated to the right radar track
--   wrong     associated to another object's radar track
--   missed    matchable but not associated
--   false_assoc  a false-alarm report (no truth object) that got associated
WITH rt AS (
    SELECT radar_track_id, MAX(corr_id) AS truth_id FROM track_fusion.v_radar GROUP BY radar_track_id
),
radar_win AS (
    SELECT DISTINCT corr_id, FLOOR(t_ms / 60000) AS win FROM track_fusion.v_radar WHERE corr_id IS NOT NULL
),
reports AS (
    SELECT 'rf' AS sensor_type, emitter_id AS sensor_track_id, FLOOR(t_ms / 60000) AS win, corr_id
    FROM track_fusion.v_rf
    UNION ALL SELECT 'eoir', eoir_track_id, FLOOR(t_ms / 60000), corr_id FROM track_fusion.v_eoir
    UNION ALL SELECT 'remoteid', uas_id, FLOOR(t_ms / 60000), corr_id FROM track_fusion.v_remoteid
    UNION ALL SELECT 'adsb', icao24, FLOOR(t_ms / 60000), corr_id FROM track_fusion.v_adsb
),
scored AS (
    SELECT p.sensor_type,
           CASE
               WHEN p.corr_id IS NULL AND a.radar_track_id IS NOT NULL THEN 'false_assoc'
               WHEN p.corr_id IS NULL                                  THEN 'false_alarm_rejected'
               WHEN a.radar_track_id IS NOT NULL AND rt.truth_id = p.corr_id THEN 'correct'
               WHEN a.radar_track_id IS NOT NULL                       THEN 'wrong'
               WHEN w.corr_id IS NOT NULL                              THEN 'missed'
               ELSE 'not_matchable'
           END AS outcome
    FROM reports p
    LEFT JOIN track_fusion.fusion_assoc a
           ON a.sensor_type = p.sensor_type AND a.sensor_track_id = p.sensor_track_id AND a.win = p.win
    LEFT JOIN rt ON rt.radar_track_id = a.radar_track_id
    LEFT JOIN radar_win w ON w.corr_id = p.corr_id AND w.win = p.win
)
SELECT sensor_type,
       SUM(CASE WHEN outcome = 'correct' THEN 1 ELSE 0 END) AS correct,
       SUM(CASE WHEN outcome = 'wrong' THEN 1 ELSE 0 END) AS wrong,
       SUM(CASE WHEN outcome = 'missed' THEN 1 ELSE 0 END) AS missed,
       SUM(CASE WHEN outcome = 'not_matchable' THEN 1 ELSE 0 END) AS not_matchable,
       SUM(CASE WHEN outcome = 'false_alarm_rejected' THEN 1 ELSE 0 END) AS fa_rejected,
       SUM(CASE WHEN outcome = 'false_assoc' THEN 1 ELSE 0 END) AS false_assoc,
       ROUND(100.0 * SUM(CASE WHEN outcome = 'correct' THEN 1 ELSE 0 END)
             / SUM(CASE WHEN outcome IN ('correct', 'wrong', 'missed') THEN 1 ELSE 0 END), 2) AS accuracy_pct
FROM scored
GROUP BY ROLLUP(sensor_type)
ORDER BY sensor_type;

-- Crossing pair: reports within 20 s of closest approach. Single-report
-- matching (best score) vs. the 60 s track-level vote.
WITH ca AS (
    SELECT ARG_MIN(GEODIST(a.lon, a.lat, b.lon, b.lat), CAST(a.ts AS BIGINT)) AS t_ms,
           MIN(GEODIST(a.lon, a.lat, b.lon, b.lat)) AS min_sep_m
    FROM track_fusion.truth_positions a
    JOIN track_fusion.truth_positions b ON a.ts = b.ts AND b.object_id = 'OBJ-X2'
    WHERE a.object_id = 'OBJ-X1'
),
rt AS (
    SELECT radar_track_id, MAX(corr_id) AS truth_id FROM track_fusion.v_radar GROUP BY radar_track_id
),
best AS (
    SELECT c.sensor_type, c.sensor_track_id, c.seq, c.t_ms, c.radar_track_id, c.corr_id,
           ROW_NUMBER() OVER (PARTITION BY c.sensor_type, c.seq ORDER BY c.score) AS rn
    FROM track_fusion.fusion_candidates c
    WHERE c.score <= 1 AND c.corr_id IN ('OBJ-X1', 'OBJ-X2')
)
SELECT b.sensor_type, MAX(ca.min_sep_m) AS min_separation_m,
       COUNT(*) AS reports_near_crossing,
       SUM(CASE WHEN rt1.truth_id = b.corr_id THEN 1 ELSE 0 END) AS single_report_correct,
       SUM(CASE WHEN rt2.truth_id = b.corr_id THEN 1 ELSE 0 END) AS track_vote_correct
FROM best b
CROSS JOIN ca
JOIN rt rt1 ON rt1.radar_track_id = b.radar_track_id
LEFT JOIN track_fusion.fusion_assoc a
       ON a.sensor_type = b.sensor_type AND a.sensor_track_id = b.sensor_track_id AND a.win = FLOOR(b.t_ms / 60000)
LEFT JOIN rt rt2 ON rt2.radar_track_id = a.radar_track_id
WHERE b.rn = 1 AND ABS(b.t_ms - ca.t_ms) <= 20000
GROUP BY b.sensor_type
ORDER BY b.sensor_type;

-- Did each injected scenario raise its alert? (truth joined in for checking only)
WITH rt AS (
    SELECT radar_track_id, MAX(corr_id) AS truth_id FROM track_fusion.v_radar GROUP BY radar_track_id
)
SELECT 'no_fly_breach' AS scenario, 'OBJ-N2' AS object_id, 'zone enter, no_fly, critical' AS expected,
       COUNT(*) AS alerts
FROM track_fusion.alert_zone_events z JOIN rt ON rt.radar_track_id = z.radar_track_id
WHERE rt.truth_id = 'OBJ-N2' AND z.event = 'enter' AND z.zone_type = 'no_fly' AND z.severity = 'critical'
UNION ALL
SELECT 'loiter', 'OBJ-N1', 'anomalous flight: loiter', COUNT(*)
FROM track_fusion.alert_anomalous_flight f JOIN rt ON rt.radar_track_id = f.radar_track_id
WHERE rt.truth_id = 'OBJ-N1' AND f.anomaly = 'loiter'
UNION ALL
SELECT 'fast_transit', 'OBJ-N3', 'anomalous flight: fast_transit', COUNT(*)
FROM track_fusion.alert_anomalous_flight f JOIN rt ON rt.radar_track_id = f.radar_track_id
WHERE rt.truth_id = 'OBJ-N3' AND f.anomaly = 'fast_transit'
UNION ALL
SELECT 'fast_transit', 'OBJ-N3', 'zone enter, restricted, high', COUNT(*)
FROM track_fusion.alert_zone_events z JOIN rt ON rt.radar_track_id = z.radar_track_id
WHERE rt.truth_id = 'OBJ-N3' AND z.event = 'enter' AND z.zone_type = 'restricted' AND z.severity = 'high'
UNION ALL
SELECT 'signal_loss', 'OBJ-A2', 'Remote ID gap >= 60 s while radar keeps tracking', COUNT(*)
FROM track_fusion.alert_signal_loss s
JOIN track_fusion.truth_objects o ON o.uas_id = s.track_id
WHERE o.object_id = 'OBJ-A2' AND s.source = 'remoteid' AND s.gap_s >= 60 AND s.radar_updates_during_gap > 0
UNION ALL
SELECT 'unauthorised_coop', 'OBJ-U1', 'zone enter, auth unauthorised_cooperative', COUNT(*)
FROM track_fusion.alert_zone_events z JOIN rt ON rt.radar_track_id = z.radar_track_id
WHERE rt.truth_id = 'OBJ-U1' AND z.event = 'enter' AND z.auth_status = 'unauthorised_cooperative'
UNION ALL
SELECT 'crossing_pair', 'OBJ-X1+X2', 'both radar tracks carry their own RF emitter', COUNT(*)
FROM track_fusion.track_identity i JOIN rt ON rt.radar_track_id = i.radar_track_id
JOIN track_fusion.truth_objects o ON o.object_id = rt.truth_id
WHERE o.scenario = 'crossing_pair' AND i.emitter_id = o.emitter_id;

-- Every anomaly alert, with the object it really was (look for false positives)
SELECT f.anomaly, f.radar_track_id, rt.truth_id, o.scenario, f.window_start, f.window_end, f.metric, f.speed_mps
FROM track_fusion.alert_anomalous_flight f
JOIN (SELECT radar_track_id, MAX(corr_id) AS truth_id FROM track_fusion.v_radar GROUP BY radar_track_id) rt
  ON rt.radar_track_id = f.radar_track_id
LEFT JOIN track_fusion.truth_objects o ON o.object_id = rt.truth_id
ORDER BY f.window_start;

-- Zone alerts at medium severity or above
SELECT z.event_time, z.radar_track_id, z.zone_name, z.severity, z.classification, z.auth_status, z.uas_id
FROM track_fusion.alert_zone_events z
WHERE z.event = 'enter' AND z.severity IN ('medium', 'high', 'critical')
ORDER BY z.event_time;

-- ST_TRACK_DWITHIN: which radar tracks passed within 50 m of the cooperative
-- crossing drone's track? On the Kinetica 7.2.3 test server
-- SEARCH_TIME_DISTANCE did not change the result (we tried '5s' and '1ms'), so
-- this also lists a drone that crossed the same ground about a minute
-- earlier. Treat it as a path-proximity search; the next query adds the time gate.
SELECT *
FROM TABLE
(
    ST_TRACK_DWITHIN
    (
        TRACK_TABLE => INPUT_TABLE(SELECT TRACKID, x, y, "TIMESTAMP" FROM track_fusion.v_radar_tracks),
        TRACK_ID_COLUMN => 'TRACKID',
        TRACK_X_COLUMN => 'x',
        TRACK_Y_COLUMN => 'y',
        TRACK_ORDER_COLUMN => 'TIMESTAMP',
        SEARCH_TABLE => INPUT_TABLE
        (
            SELECT TRACKID, x, y, "TIMESTAMP" FROM track_fusion.v_radar_tracks
            WHERE TRACKID IN (SELECT radar_track_id FROM track_fusion.track_identity WHERE uas_id = 'TFD-UAS-0016')
        ),
        SEARCH_ID_COLUMN => 'TRACKID',
        SEARCH_X_COLUMN => 'x',
        SEARCH_Y_COLUMN => 'y',
        SEARCH_ORDER_COLUMN => 'TIMESTAMP',
        SEARCH_XY_DISTANCE => '50m',
        SEARCH_TIME_DISTANCE => '5s',
        SPATIAL_SOLUTION_TYPE => 1
    )
);

-- Close approaches with a time gate: pairs of confirmed radar tracks with
-- updates less than 2 s and 50 m apart. Time gate first (equi-join on the
-- corrected second, +/-1), distance second.
WITH c AS (
    SELECT v.* FROM track_fusion.v_radar v
    JOIN track_fusion.track_identity i ON i.radar_track_id = v.radar_track_id AND i.confirmed
),
cb AS (
    SELECT c.radar_track_id, c.t_sec + d.d AS b, c.t_ms, c.lat, c.lon
    FROM c CROSS JOIN (SELECT -1 AS d UNION ALL SELECT 0 UNION ALL SELECT 1) d
)
SELECT a.radar_track_id AS track_a, b.radar_track_id AS track_b,
       MIN(GEODIST(a.lon, a.lat, b.lon, b.lat)) AS min_separation_m,
       COUNT(*) AS close_pairs
FROM c a
JOIN cb b ON b.b = a.t_sec AND b.radar_track_id > a.radar_track_id
WHERE ABS(a.t_ms - b.t_ms) <= 2000 AND GEODIST(a.lon, a.lat, b.lon, b.lat) < 50
GROUP BY a.radar_track_id, b.radar_track_id
ORDER BY min_separation_m;

-- ST_TRACKINTERSECTS: which long radar tracks passed through which zones
-- (whole-track view, no state machine)
SELECT TRACKID AS radar_track_id, zone_name
FROM TABLE
(
    ST_TRACKINTERSECTS
    (
        TRACK_TABLE => INPUT_TABLE(
            SELECT TRACKID, x, y, "TIMESTAMP" FROM track_fusion.v_radar_tracks
            WHERE TRACKID IN (SELECT radar_track_id FROM track_fusion.track_identity WHERE confirmed)),
        TRACK_ID_COLUMN => 'TRACKID',
        TRACK_X_COLUMN => 'x',
        TRACK_Y_COLUMN => 'y',
        TRACK_ORDER_COLUMN => 'TIMESTAMP',
        GEOFENCE_TABLE => INPUT_TABLE(SELECT zone_name, zone_wkt FROM track_fusion.zones),
        GEOFENCE_ID_COLUMN => 'zone_name',
        GEOFENCE_WKT_COLUMN => 'zone_wkt'
    )
)
ORDER BY radar_track_id, zone_name;
