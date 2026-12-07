-- Example COP queries (the ones timed in the README).

-- Q1 entities in an area right now (lon/lat box)
SELECT entity_id, kind, identity, x, y, alt_m, last_ts
FROM uci_cop.live_picture
WHERE STXY_INTERSECTS(x, y, 'POLYGON((-159 20, -157 20, -157 22, -159 22, -159 20))') = 1;

-- Q2 counts by identity and environment right now
SELECT identity, environment, COUNT(*) AS n
FROM uci_cop.live_picture GROUP BY identity, environment ORDER BY n DESC;

-- Q3 platforms with a degraded system or a sensor not operating
SELECT label, state, sensors, sensors_operating, x, y
FROM uci_cop.platform_picture
WHERE state <> 'OPERATIONAL' OR sensors_operating < sensors;

-- Q4 track history of one entity (replace the ID)
SELECT "TIMESTAMP", x, y, alt_m, speed_mps, course_deg
FROM uci_cop.track_point
WHERE TRACKID = '00000000-0000-0000-0000-000000000000'
ORDER BY "TIMESTAMP";

-- Q5 who was in the area during a time window (history, not just now)
SELECT TRACKID, MIN("TIMESTAMP") AS first_seen, MAX("TIMESTAMP") AS last_seen, COUNT(*) AS points
FROM uci_cop.track_point
WHERE "TIMESTAMP" BETWEEN '2026-12-01 00:01:00' AND '2026-12-01 00:03:00'
  AND STXY_INTERSECTS(x, y, 'POLYGON((-159 20, -157 20, -157 22, -159 22, -159 20))') = 1
GROUP BY TRACKID;

-- Q6 distance travelled per track in a time window (Kinetica track function)
SELECT TRACKID, ST_TRACKLENGTH(y, x, "TIMESTAMP", 1) AS meters
FROM uci_cop.track_point
WHERE "TIMESTAMP" BETWEEN '2026-12-01 00:01:00' AND '2026-12-01 00:03:00'
GROUP BY TRACKID
ORDER BY meters DESC
LIMIT 20;

-- Q7 message mix per minute from the raw table
SELECT DATE_TRUNC('MINUTE', msg_ts) AS minute, msg_type, COUNT(*) AS n
FROM uci_cop.msg_raw
GROUP BY 1, 2 ORDER BY 1, 2;

-- Q8 the original messages about one entity (audit / replay)
SELECT msg_ts, msg_type, system_id, payload
FROM uci_cop.msg_raw
WHERE subject_id = '00000000-0000-0000-0000-000000000000'
ORDER BY msg_ts DESC
LIMIT 10;
