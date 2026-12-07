-- 08  Plain-language questions and the SQL that answers them.
-- Use these to check answers from any natural-language tool (see the README's
-- Toolbelt section). "Now" is the end of the loaded data, not the wall clock.

-- Q1  Which tracks were seen by 3 or more sensors in the last 10 minutes?
SELECT f.radar_track_id, MAX(f.sensor_count) AS max_sensors, MAX(f.classification) AS classification,
       MAX(f.uas_id) AS uas_id, MAX(f.icao24) AS icao24, MAX(f.emitter_id) AS emitter_id, MAX(f.ts) AS last_seen
FROM track_fusion.fused_blind f
WHERE f.ts > TIMESTAMPADD(MINUTE, -10, (SELECT MAX(ts) FROM track_fusion.fused_blind))
GROUP BY f.radar_track_id
HAVING MAX(f.sensor_count) >= 3
ORDER BY max_sensors DESC, f.radar_track_id;

-- Q2  Which tracks entered a restricted or no-fly zone, and when?
SELECT event_time, radar_track_id, zone_name, zone_type, severity, classification, auth_status,
       uas_id, callsign
FROM track_fusion.alert_zone_events
WHERE event = 'enter' AND zone_type IN ('restricted', 'no_fly')
ORDER BY event_time;

-- Q3  Which drones that are not authorised came within 3 km of the airfield?
SELECT i.radar_track_id, i.classification, i.auth_status, i.uas_id, i.emitter_id,
       MIN(GEODIST(r.lon, r.lat, s.lon, s.lat)) AS closest_m,
       ARG_MIN(GEODIST(r.lon, r.lat, s.lon, s.lat), r.ts_c) AS closest_at
FROM track_fusion.track_identity i
JOIN track_fusion.v_radar r ON r.radar_track_id = i.radar_track_id
JOIN track_fusion.sensors s ON s.sensor_id = 'RID-1'          -- airfield centre
WHERE i.confirmed
  AND i.classification IN ('uas', 'cooperative_uas')
  AND i.auth_status IN ('non_cooperative', 'unauthorised_cooperative')
GROUP BY i.radar_track_id, i.classification, i.auth_status, i.uas_id, i.emitter_id
HAVING MIN(GEODIST(r.lon, r.lat, s.lon, s.lat)) < 3000
ORDER BY closest_m;

-- Q4  What was the closest any drone came to a manned aircraft?
--     (updates less than 1 s apart; horizontal and vertical separation)
WITH ac AS (
    SELECT r.* FROM track_fusion.v_radar r
    JOIN track_fusion.track_identity i ON i.radar_track_id = r.radar_track_id
    WHERE i.classification = 'manned_aircraft'
),
uas AS (
    SELECT r.radar_track_id, r.t_sec + d.d AS b, r.t_ms, r.ts_c, r.lat, r.lon, r.alt_m
    FROM track_fusion.v_radar r
    JOIN track_fusion.track_identity i ON i.radar_track_id = r.radar_track_id
    CROSS JOIN (SELECT -1 AS d UNION ALL SELECT 0 UNION ALL SELECT 1) d
    WHERE i.confirmed AND i.classification IN ('uas', 'cooperative_uas')
),
pairs AS (
    SELECT ac.radar_track_id AS aircraft_track, uas.radar_track_id AS drone_track, ac.ts_c,
           GEODIST(ac.lon, ac.lat, uas.lon, uas.lat) AS horiz_m, ABS(ac.alt_m - uas.alt_m) AS vert_m
    FROM ac JOIN uas ON uas.b = ac.t_sec
    WHERE ABS(ac.t_ms - uas.t_ms) < 1000
)
SELECT p.aircraft_track, ia.callsign, p.drone_track, idr.classification AS drone_class, idr.auth_status,
       MIN(p.horiz_m) AS min_horiz_m, ARG_MIN(p.horiz_m, p.vert_m) AS vert_m_at_min,
       ARG_MIN(p.horiz_m, p.ts_c) AS at_time
FROM pairs p
JOIN track_fusion.track_identity ia ON ia.radar_track_id = p.aircraft_track
JOIN track_fusion.track_identity idr ON idr.radar_track_id = p.drone_track
GROUP BY p.aircraft_track, ia.callsign, p.drone_track, idr.classification, idr.auth_status
ORDER BY min_horiz_m
LIMIT 5;

-- Q5  Which drone stopped broadcasting Remote ID, for how long, and did radar keep tracking it?
SELECT track_id AS uas_id, lost_at, resumed_at, gap_s, normal_interval_s,
       fused_radar_track, radar_updates_during_gap
FROM track_fusion.alert_signal_loss
WHERE source = 'remoteid'
ORDER BY gap_s DESC;
