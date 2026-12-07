-- 06  Alerts
--
-- All alerts run on radar tracks plus the blind-fusion identity from 05, so a
-- drone's Remote ID / ADS-B / RF / EO-IR evidence changes how serious an alert
-- is. Only confirmed tracks (15+ radar updates) raise alerts: short-lived
-- clutter tracks never do.

-- Zone entry/exit events (state change, debounced).
--   inside    point is inside the polygon and between floor and ceiling
--   state_in  last 3 updates all inside;  state_out  last 3 all outside
--   enter     state_in becomes true and was not true in the previous 30 updates
--   exit      state_out becomes true after the track had been inside
-- The debounce stops position noise at a boundary from producing a burst of
-- enter/exit pairs.
CREATE OR REPLACE MATERIALIZED VIEW track_fusion.alert_zone_events
REFRESH EVERY 10 SECONDS AS
WITH pts AS (
    SELECT r.radar_track_id, r.ts_c, r.lat, r.lon, r.alt_m, r.speed_mps,
           z.zone_id, z.zone_name, z.zone_type,
           CASE WHEN ST_CONTAINS(z.zone_wkt, ST_MAKEPOINT(r.lon, r.lat)) = 1
                 AND r.alt_m BETWEEN z.floor_m AND z.ceiling_m THEN 1 ELSE 0 END AS inside
    FROM track_fusion.v_radar r
    JOIN track_fusion.track_identity i ON i.radar_track_id = r.radar_track_id AND i.confirmed
    CROSS JOIN track_fusion.zones z
),
st AS (
    SELECT p.*,
           MIN(inside) OVER (PARTITION BY radar_track_id, zone_id ORDER BY ts_c
                             ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS state_in,
           1 - MAX(inside) OVER (PARTITION BY radar_track_id, zone_id ORDER BY ts_c
                                 ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS state_out
    FROM pts p
),
hist AS (
    SELECT s.*,
           MAX(state_in)  OVER (PARTITION BY radar_track_id, zone_id ORDER BY ts_c
                                ROWS BETWEEN 30 PRECEDING AND 1 PRECEDING) AS was_in_30,
           MAX(state_out) OVER (PARTITION BY radar_track_id, zone_id ORDER BY ts_c
                                ROWS BETWEEN 30 PRECEDING AND 1 PRECEDING) AS was_out_30,
           MAX(state_in)  OVER (PARTITION BY radar_track_id, zone_id ORDER BY ts_c
                                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS was_ever_in
    FROM st s
)
SELECT h.radar_track_id, h.ts_c AS event_time,
       CASE WHEN h.state_in = 1 THEN 'enter' ELSE 'exit' END AS event,
       h.zone_id, h.zone_name, h.zone_type, h.lat, h.lon, h.alt_m, h.speed_mps,
       i.classification, i.auth_status, i.uas_id, i.callsign, i.emitter_id,
       CASE
           WHEN h.state_in = 0                         THEN 'info'
           WHEN i.auth_status = 'cooperative_manned'   THEN 'info'
           WHEN i.auth_status = 'authorised'           THEN 'low'
           WHEN h.zone_type = 'no_fly'                 THEN 'critical'
           WHEN h.zone_type = 'restricted'             THEN 'high'
           ELSE 'medium'
       END AS severity
FROM hist h
JOIN track_fusion.track_identity i ON i.radar_track_id = h.radar_track_id
WHERE (h.state_in = 1 AND COALESCE(h.was_in_30, 0) = 0)
   OR (h.state_out = 1 AND COALESCE(h.was_out_30, 1) = 0 AND h.was_ever_in = 1);

-- Signal loss: a gap much longer than the track's own normal update interval.
-- Threshold = max(5 x median interval, 5 s), per track, so a 1 Hz Remote ID
-- feed and a 1 Hz radar track are each judged against themselves. For Remote
-- ID gaps the radar column shows whether radar kept tracking the same object
-- (via blind fusion) while the broadcast was silent.
CREATE OR REPLACE MATERIALIZED VIEW track_fusion.alert_signal_loss
REFRESH EVERY 10 SECONDS AS
WITH u AS (
    SELECT 'radar' AS source, radar_track_id AS track_id, t_ms, ts_c FROM track_fusion.v_radar
    UNION ALL
    SELECT 'remoteid', uas_id, t_ms, ts_c FROM track_fusion.v_remoteid
    UNION ALL
    SELECT 'adsb', icao24, t_ms, ts_c FROM track_fusion.v_adsb
),
g AS (
    SELECT source, track_id, ts_c, t_ms,
           t_ms - LAG(t_ms) OVER (PARTITION BY source, track_id ORDER BY t_ms) AS gap_ms
    FROM u
),
m AS (
    SELECT source, track_id, APPROX_MEDIAN(gap_ms) AS median_ms, COUNT(*) AS updates
    FROM g WHERE gap_ms IS NOT NULL GROUP BY source, track_id
),
gaps AS (
    SELECT g.source, g.track_id, g.ts_c AS resumed_at, g.t_ms, g.gap_ms, m.median_ms
    FROM g JOIN m ON m.source = g.source AND m.track_id = g.track_id
    WHERE m.updates >= 15 AND g.gap_ms > GREATEST(5 * m.median_ms, 5000)
)
SELECT gaps.source, gaps.track_id,
       TIMESTAMPADD(MILLISECOND, -gaps.gap_ms, gaps.resumed_at) AS lost_at,
       gaps.resumed_at,
       gaps.gap_ms / 1000.0 AS gap_s,
       gaps.median_ms / 1000.0 AS normal_interval_s,
       i.radar_track_id AS fused_radar_track,
       (SELECT COUNT(*) FROM track_fusion.v_radar r
         WHERE r.radar_track_id = i.radar_track_id
           AND r.t_ms > gaps.t_ms - gaps.gap_ms AND r.t_ms < gaps.t_ms) AS radar_updates_during_gap,
       CASE WHEN gaps.source = 'remoteid' THEN 'cooperative broadcast lost'
            WHEN gaps.source = 'adsb'     THEN 'ADS-B lost'
            ELSE 'radar track coasting' END AS alert_type
FROM gaps
LEFT JOIN track_fusion.track_identity i
       ON (gaps.source = 'remoteid' AND i.uas_id = gaps.track_id)
       OR (gaps.source = 'adsb'     AND i.icao24 = gaps.track_id)
       OR (gaps.source = 'radar'    AND i.radar_track_id = gaps.track_id);

-- Anomalous flight, per confirmed radar track:
--   loiter        net heading change over the last 180 updates (~3 min) of
--                 540 deg or more. Circling adds up; the turns of a survey
--                 pattern cancel out. Turns are ignored below 3 m/s, where a
--                 radar heading is mostly noise (hover, take-off, landing).
--   fast_transit  median reported speed over a 60 s window above 30 m/s and
--                 net displacement speed above 25 m/s, for anything not
--                 identified as a manned aircraft. Displacement, not path
--                 length: summing noisy 1 Hz positions overstates speed.
CREATE OR REPLACE MATERIALIZED VIEW track_fusion.alert_anomalous_flight
REFRESH EVERY 10 SECONDS AS
WITH r AS (
    SELECT v.radar_track_id, v.ts_c, v.t_ms, v.lat, v.lon, v.speed_mps,
           CASE WHEN v.speed_mps < 3 THEN 0 ELSE
               MOD(v.heading_deg - LAG(v.heading_deg) OVER (PARTITION BY v.radar_track_id ORDER BY v.t_ms) + 540, 360)
                 - 180 END AS turn_deg
    FROM track_fusion.v_radar v
    JOIN track_fusion.track_identity i ON i.radar_track_id = v.radar_track_id AND i.confirmed
),
roll AS (
    SELECT r.*,
           SUM(turn_deg) OVER (PARTITION BY radar_track_id ORDER BY t_ms
                               ROWS BETWEEN 179 PRECEDING AND CURRENT ROW) AS net_turn_deg
    FROM r
),
loiter AS (
    SELECT radar_track_id, MIN(ts_c) AS window_start, MAX(ts_c) AS window_end,
           MAX(ABS(net_turn_deg)) AS max_net_turn_deg, AVG(speed_mps) AS avg_speed_mps,
           (MAX(t_ms) - MIN(t_ms)) / 1000.0 AS duration_s, AVG(lat) AS lat, AVG(lon) AS lon
    FROM roll
    WHERE ABS(net_turn_deg) >= 540
    GROUP BY radar_track_id
),
fast AS (
    SELECT radar_track_id, FLOOR(t_ms / 60000) AS win,
           MIN(ts_c) AS window_start, MAX(ts_c) AS window_end,
           APPROX_MEDIAN(speed_mps) AS median_speed_mps,
           FIRST(lon, t_ms) AS lon0, FIRST(lat, t_ms) AS lat0,
           LAST(lon, t_ms) AS lon1, LAST(lat, t_ms) AS lat1,
           (MAX(t_ms) - MIN(t_ms)) / 1000.0 AS duration_s,
           AVG(lat) AS lat, AVG(lon) AS lon
    FROM r GROUP BY radar_track_id, FLOOR(t_ms / 60000)
)
SELECT l.radar_track_id, 'loiter' AS anomaly, l.window_start, l.window_end,
       l.max_net_turn_deg AS metric, l.avg_speed_mps AS speed_mps, l.duration_s, l.lat, l.lon,
       i.classification, i.auth_status
FROM loiter l JOIN track_fusion.track_identity i ON i.radar_track_id = l.radar_track_id
UNION ALL
SELECT f.radar_track_id, 'fast_transit', f.window_start, f.window_end,
       GEODIST(f.lon0, f.lat0, f.lon1, f.lat1) / GREATEST(f.duration_s, 1),
       f.median_speed_mps, f.duration_s, f.lat, f.lon,
       i.classification, i.auth_status
FROM fast f JOIN track_fusion.track_identity i ON i.radar_track_id = f.radar_track_id
WHERE f.median_speed_mps > 30
  AND GEODIST(f.lon0, f.lat0, f.lon1, f.lat1) / GREATEST(f.duration_s, 1) > 25
  AND f.duration_s >= 10
  AND i.classification NOT IN ('manned_aircraft', 'aircraft_no_adsb');

-- Per-track summary using Kinetica's track aggregates on the track-shaped view.
-- (On the test server these aggregates failed inside a CTE that also uses
-- window functions, so they live in their own view.) Path length from noisy
-- 1 Hz positions overstates the true path for slow targets: each update adds
-- position noise to the sum. Use it for context, not for speed thresholds.
CREATE OR REPLACE VIEW track_fusion.track_summary AS
SELECT t.TRACKID AS radar_track_id,
       MIN(t."TIMESTAMP") AS first_seen,
       MAX(t."TIMESTAMP") AS last_seen,
       COUNT(*) AS updates,
       ST_TRACKDURATION(SECOND, t."TIMESTAMP") AS duration_s,
       ST_TRACKLENGTH(t.y, t.x, t."TIMESTAMP", 1) AS path_m,
       AVG(t.speed_mps) AS avg_speed_mps,
       MAX(t.alt_m) AS max_alt_m
FROM track_fusion.v_radar_tracks t
GROUP BY t.TRACKID;
