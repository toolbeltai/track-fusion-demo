-- Refresh every materialized view now, in dependency order (instead of
-- waiting for the 10 s refresh timer).
REFRESH MATERIALIZED VIEW track_fusion.fused_by_id;
REFRESH MATERIALIZED VIEW track_fusion.fusion_candidates;
REFRESH MATERIALIZED VIEW track_fusion.fusion_assoc;
REFRESH MATERIALIZED VIEW track_fusion.track_identity;
REFRESH MATERIALIZED VIEW track_fusion.fused_blind;
REFRESH MATERIALIZED VIEW track_fusion.alert_zone_events;
REFRESH MATERIALIZED VIEW track_fusion.alert_signal_loss;
REFRESH MATERIALIZED VIEW track_fusion.alert_anomalous_flight;
