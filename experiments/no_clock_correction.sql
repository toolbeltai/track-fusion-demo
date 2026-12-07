-- Experiment: what if we trusted every sensor clock?
-- Sets all clock offsets to 0 and refreshes the views. Then run
--     python3 run_sql.py sql/07_checks.sql
-- and compare the blind fusion accuracy. Put the offsets back with
--     python3 run_sql.py sql/02_reference.sql experiments/refresh_all.sql
UPDATE track_fusion.sensors SET clock_offset_ms = 0 WHERE 1 = 1;
REFRESH MATERIALIZED VIEW track_fusion.fused_by_id;
REFRESH MATERIALIZED VIEW track_fusion.fusion_candidates;
REFRESH MATERIALIZED VIEW track_fusion.fusion_assoc;
REFRESH MATERIALIZED VIEW track_fusion.track_identity;
REFRESH MATERIALIZED VIEW track_fusion.fused_blind;
REFRESH MATERIALIZED VIEW track_fusion.alert_zone_events;
REFRESH MATERIALIZED VIEW track_fusion.alert_signal_loss;
REFRESH MATERIALIZED VIEW track_fusion.alert_anomalous_flight;
