-- Same questions answered from the raw table (raw-only layout) vs the normalized tables.
-- Needs the raw_track view: python3 refresh.py SCHEMA --only raw_track --keep
-- Q5r who was in the area during a window, from msg_raw
SELECT subject_id, MIN(msg_ts), MAX(msg_ts), COUNT(*) FROM uci_cop.msg_raw
WHERE msg_ts BETWEEN '2026-12-01 00:01:00' AND '2026-12-01 00:03:00' AND x IS NOT NULL
  AND STXY_INTERSECTS(x, y, 'POLYGON((-159 20, -157 20, -157 22, -159 22, -159 20))') = 1
GROUP BY subject_id;
-- Q5n same, from track_point
SELECT TRACKID, MIN("TIMESTAMP"), MAX("TIMESTAMP"), COUNT(*) FROM uci_cop.track_point
WHERE "TIMESTAMP" BETWEEN '2026-12-01 00:01:00' AND '2026-12-01 00:03:00'
  AND STXY_INTERSECTS(x, y, 'POLYGON((-159 20, -157 20, -157 22, -159 22, -159 20))') = 1
GROUP BY TRACKID;
-- Q6r track length from the filter view over msg_raw
SELECT TRACKID, ST_TRACKLENGTH(y, x, "TIMESTAMP", 1) AS meters FROM uci_cop.raw_track
WHERE "TIMESTAMP" BETWEEN '2026-12-01 00:01:00' AND '2026-12-01 00:03:00'
GROUP BY TRACKID ORDER BY meters DESC LIMIT 20;
-- Q6n same, from track_point
SELECT TRACKID, ST_TRACKLENGTH(y, x, "TIMESTAMP", 1) AS meters FROM uci_cop.track_point
WHERE "TIMESTAMP" BETWEEN '2026-12-01 00:01:00' AND '2026-12-01 00:03:00'
GROUP BY TRACKID ORDER BY meters DESC LIMIT 20;
-- Q9r full-history scan: points per environment, raw
SELECT msg_type, COUNT(*), AVG(alt_m) FROM uci_cop.msg_raw WHERE x IS NOT NULL GROUP BY msg_type;
-- Q9n full-history scan: points per environment, normalized
SELECT environment, COUNT(*), AVG(alt_m) FROM uci_cop.track_point GROUP BY environment;
