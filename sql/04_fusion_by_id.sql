-- 04  Fusion approach A: shared correlation id + ASOF time alignment
--
-- Use this when every feed already carries a common id for the object (an
-- upstream tracker assigned one, or the objects are cooperative and report
-- their own id). Here that id is corr_id, the generator's ground truth.
--
-- Radar is the anchor: one output row per radar update. For each other
-- sensor, ASOF picks the latest report for the same object at or before the
-- radar time (window [-N s, 0], MAX = newest), on corrected clocks. The window
-- is a little longer than each sensor's update interval so one missed report
-- doesn't blank the column.

CREATE OR REPLACE MATERIALIZED VIEW track_fusion.fused_by_id
REFRESH EVERY 10 SECONDS AS
SELECT
    r.corr_id                 AS entity_id,
    r.radar_track_id,
    r.ts_c                    AS ts,
    r.lat, r.lon, r.alt_m, r.speed_mps, r.heading_deg, r.rcs_dbsm,
    rf.emitter_id, rf.protocol, rf.bearing_deg AS rf_bearing_deg,
    eo.object_class           AS eoir_class,
    eo.class_conf             AS eoir_conf,
    rid.uas_id,
    ad.callsign, ad.icao24,
    1 + CASE WHEN rf.seq  IS NULL THEN 0 ELSE 1 END
      + CASE WHEN eo.seq  IS NULL THEN 0 ELSE 1 END
      + CASE WHEN rid.seq IS NULL THEN 0 ELSE 1 END
      + CASE WHEN ad.seq  IS NULL THEN 0 ELSE 1 END AS sensor_count,
    CASE
        WHEN ad.seq IS NOT NULL                                THEN 'manned_aircraft'
        WHEN rid.seq IS NOT NULL                               THEN 'cooperative_uas'
        WHEN rf.seq IS NOT NULL
          OR eo.object_class IN ('small_uas', 'fixed_wing_uas') THEN 'uas'
        ELSE 'unknown'
    END AS classification
FROM track_fusion.v_radar r
LEFT JOIN track_fusion.v_rf rf
       ON rf.corr_id = r.corr_id AND rf.classification <> 'wifi'
      AND ASOF(r.ts_c, rf.ts_c, INTERVAL '-1.5' SECOND, INTERVAL '0' SECOND, MAX)
LEFT JOIN track_fusion.v_eoir eo
       ON eo.corr_id = r.corr_id
      AND ASOF(r.ts_c, eo.ts_c, INTERVAL '-1' SECOND, INTERVAL '0' SECOND, MAX)
LEFT JOIN track_fusion.v_remoteid rid
       ON rid.corr_id = r.corr_id
      AND ASOF(r.ts_c, rid.ts_c, INTERVAL '-2' SECOND, INTERVAL '0' SECOND, MAX)
LEFT JOIN track_fusion.v_adsb ad
       ON ad.corr_id = r.corr_id
      AND ASOF(r.ts_c, ad.ts_c, INTERVAL '-2' SECOND, INTERVAL '0' SECOND, MAX)
WHERE r.corr_id IS NOT NULL;
