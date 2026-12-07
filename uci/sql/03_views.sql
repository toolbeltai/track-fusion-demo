-- Live picture: materialized views over the small "current" tables.
-- They stay cheap because they never scan history (see README, measured).

-- Everything with a position that has not been reported lost, with the name of
-- the platform that reported it.
CREATE MATERIALIZED VIEW uci_cop.live_picture
REFRESH ON CHANGE AS
SELECT e.entity_id, e.kind, e.label, e.last_ts, e.x, e.y, e.alt_m, e.speed_mps, e.course_deg,
       e.identity, e.environment, e.source_type, e.reporter_id, r.label AS reporter_label,
       e.produced_ms  -- producer clock; only for latency measurement
FROM uci_cop.entity_current e
LEFT JOIN uci_cop.entity_lost l ON l.entity_id = e.entity_id AND l.lost_ts >= e.last_ts
LEFT JOIN uci_cop.system_current r ON r.system_id = e.reporter_id
WHERE l.entity_id IS NULL;

-- One row per platform: status, own position, sensor health.
CREATE MATERIALIZED VIEW uci_cop.platform_picture
REFRESH ON CHANGE AS
SELECT s.system_id, s.label, s.state, s.last_ts AS status_ts,
       p.x, p.y, p.alt_m, p.speed_mps, p.course_deg, p.last_ts AS position_ts,
       ss.sensors, ss.sensors_operating
FROM uci_cop.system_current s
LEFT JOIN uci_cop.entity_current p ON p.entity_id = s.system_id
LEFT JOIN (
    SELECT system_id, COUNT(*) AS sensors,
           SUM(CASE WHEN state = 'OPERATE' THEN 1 ELSE 0 END) AS sensors_operating
    FROM uci_cop.subsystem_current
    GROUP BY system_id
) ss ON ss.system_id = s.system_id;

-- Alternative live picture without the upsert table: latest point per track in
-- the last 5 minutes, computed from track history once a second. Measured
-- fresher-than-2 s at 4,100 msgs/s (p95 1.9 s) versus about 0.5 s for
-- live_picture, but it never accumulates replaced rows (see README).
CREATE MATERIALIZED VIEW uci_cop.live_from_tracks
REFRESH EVERY 1 SECOND AS
SELECT TRACKID, MAX("TIMESTAMP") AS last_ts,
       ARG_MAX("TIMESTAMP", x) AS x, ARG_MAX("TIMESTAMP", y) AS y,
       ARG_MAX("TIMESTAMP", kind) AS kind, ARG_MAX("TIMESTAMP", identity) AS identity,
       ARG_MAX("TIMESTAMP", produced_ms) AS produced_ms
FROM uci_cop.track_point
WHERE "TIMESTAMP" > NOW() - INTERVAL '5' MINUTE
GROUP BY TRACKID;
