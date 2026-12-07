-- 01  Schema and tables
--
-- Raw sensor tables hold exactly what each sensor sent, in its own units and on
-- its own clock. Nothing downstream updates them: clock correction, unit
-- conversion and fusion all happen in views (03+), so you can always re-fuse
-- with different settings and compare.
--
-- Layout choices (same pattern for every raw table):
--   SHARD KEY            the sensor's own track/emitter id, so all updates for one
--                        track sit on one shard and per-track window functions
--                        (LAG, gaps, track length) don't move data between shards
--   PARTITION BY INTERVAL hourly partitions on ts, so time-window queries skip
--                        old partitions and retention is a cheap partition drop
--   GEOSPATIAL INDEX     on (lon, lat) for spatial filters
--   dict encoding        on low-cardinality strings
--
-- The loader replaces the schema name "track_fusion" with TFD_SCHEMA.

CREATE SCHEMA IF NOT EXISTS track_fusion;

-- Radar: tracker output, one row per track update (~1 Hz per track).
CREATE OR REPLACE TABLE track_fusion.raw_radar
(
    seq            BIGINT NOT NULL,
    ts             DATETIME NOT NULL,          -- radar clock
    sensor_id      VARCHAR(16, dict) NOT NULL,
    radar_track_id VARCHAR(16, dict, shard_key) NOT NULL,
    lat            DOUBLE NOT NULL,
    lon            DOUBLE NOT NULL,
    alt_m          REAL,
    speed_mps      REAL,
    heading_deg    REAL,
    vz_mps         REAL,
    rcs_dbsm       REAL,
    quality        REAL,
    corr_id        VARCHAR(16, dict)           -- ground truth from the generator
)
PARTITION BY INTERVAL (ts)
PARTITIONS (STARTING AT ('2026-01-01') INTERVAL (INTERVAL '1' HOUR))
INDEX (ts)
GEOSPATIAL INDEX (lon, lat);

-- RF detector: bearing-only detections of emitters (~2 Hz per emitter).
CREATE OR REPLACE TABLE track_fusion.raw_rf
(
    seq            BIGINT NOT NULL,
    ts             DATETIME NOT NULL,          -- RF detector clock
    sensor_id      VARCHAR(16, dict) NOT NULL,
    emitter_id     VARCHAR(16, dict, shard_key) NOT NULL,  -- emitter fingerprint
    protocol       VARCHAR(32, dict),
    classification VARCHAR(32, dict),
    freq_mhz       REAL,
    rssi_dbm       REAL,
    bearing_deg    REAL NOT NULL,
    corr_id        VARCHAR(16, dict)
)
PARTITION BY INTERVAL (ts)
PARTITIONS (STARTING AT ('2026-01-01') INTERVAL (INTERVAL '1' HOUR))
INDEX (ts);

-- EO/IR camera: bearing/elevation, estimated position, object class (~5 Hz).
CREATE OR REPLACE TABLE track_fusion.raw_eoir
(
    seq            BIGINT NOT NULL,
    ts             DATETIME NOT NULL,          -- camera clock
    sensor_id      VARCHAR(16, dict) NOT NULL,
    eoir_track_id  VARCHAR(16, dict, shard_key) NOT NULL,
    object_class   VARCHAR(32, dict),
    class_conf     REAL,
    bearing_deg    REAL NOT NULL,
    elevation_deg  REAL,
    est_range_m    REAL,
    est_lat        DOUBLE,
    est_lon        DOUBLE,
    est_alt_m      REAL,
    corr_id        VARCHAR(16, dict)
)
PARTITION BY INTERVAL (ts)
PARTITIONS (STARTING AT ('2026-01-01') INTERVAL (INTERVAL '1' HOUR))
INDEX (ts)
GEOSPATIAL INDEX (est_lon, est_lat);

-- Remote ID: cooperative drones broadcasting serial + GNSS position (~1 Hz).
CREATE OR REPLACE TABLE track_fusion.raw_remoteid
(
    seq            BIGINT NOT NULL,
    ts             DATETIME NOT NULL,
    sensor_id      VARCHAR(16, dict) NOT NULL,
    uas_id         VARCHAR(32, dict, shard_key) NOT NULL,
    operator_lat   DOUBLE,
    operator_lon   DOUBLE,
    lat            DOUBLE NOT NULL,
    lon            DOUBLE NOT NULL,
    alt_m          REAL,
    speed_mps      REAL,
    heading_deg    REAL,
    status         VARCHAR(16, dict),
    corr_id        VARCHAR(16, dict)
)
PARTITION BY INTERVAL (ts)
PARTITIONS (STARTING AT ('2026-01-01') INTERVAL (INTERVAL '1' HOUR))
INDEX (ts)
GEOSPATIAL INDEX (lon, lat);

-- ADS-B: cooperative manned aircraft, native aviation units (ft, kts, fpm).
CREATE OR REPLACE TABLE track_fusion.raw_adsb
(
    seq            BIGINT NOT NULL,
    ts             DATETIME NOT NULL,
    sensor_id      VARCHAR(16, dict) NOT NULL,
    icao24         VARCHAR(8, dict, shard_key) NOT NULL,
    callsign       VARCHAR(8, dict),
    squawk         VARCHAR(4, dict),
    lat            DOUBLE NOT NULL,
    lon            DOUBLE NOT NULL,
    alt_ft         INTEGER,
    gs_kts         REAL,
    track_deg      REAL,
    vrate_fpm      INTEGER,
    on_ground      BOOLEAN,
    corr_id        VARCHAR(16, dict)
)
PARTITION BY INTERVAL (ts)
PARTITIONS (STARTING AT ('2026-01-01') INTERVAL (INTERVAL '1' HOUR))
INDEX (ts)
GEOSPATIAL INDEX (lon, lat);

-- Reference data -------------------------------------------------------------

CREATE OR REPLACE REPLICATED TABLE track_fusion.sensors
(
    sensor_id            VARCHAR(16) NOT NULL,
    sensor_type          VARCHAR(16, dict) NOT NULL,
    lat                  DOUBLE NOT NULL,
    lon                  DOUBLE NOT NULL,
    alt_m                REAL,
    range_m              REAL,
    rate_hz              REAL,
    clock_offset_ms      INTEGER NOT NULL,   -- measured; subtract from ts to get true time
    gate_m               REAL,               -- blind-fusion gate for position sensors
    gate_deg             REAL,               -- blind-fusion gate for bearing sensors
    note                 VARCHAR(256),
    PRIMARY KEY (sensor_id)
);

CREATE OR REPLACE REPLICATED TABLE track_fusion.zones
(
    zone_id    VARCHAR(8) NOT NULL,
    zone_name  VARCHAR(64) NOT NULL,
    zone_type  VARCHAR(16, dict) NOT NULL,   -- no_fly | restricted | alert
    floor_m    REAL NOT NULL,
    ceiling_m  REAL NOT NULL,
    zone_wkt   GEOMETRY NOT NULL,
    PRIMARY KEY (zone_id)
)
GEOSPATIAL INDEX (zone_wkt);

CREATE OR REPLACE REPLICATED TABLE track_fusion.uas_registry
(
    uas_id      VARCHAR(32) NOT NULL,
    operator    VARCHAR(64),
    purpose     VARCHAR(32, dict),
    valid_from  DATETIME NOT NULL,
    valid_to    DATETIME NOT NULL,
    PRIMARY KEY (uas_id)
);

-- Ground truth from the generator (used only for scoring and checks).
CREATE OR REPLACE REPLICATED TABLE track_fusion.truth_objects
(
    object_id    VARCHAR(16) NOT NULL,
    kind         VARCHAR(16, dict),
    scenario     VARCHAR(32, dict),
    description  VARCHAR(256),
    uas_id       VARCHAR(32),
    registered   BOOLEAN,
    icao24       VARCHAR(8),
    callsign     VARCHAR(8),
    emitter_id   VARCHAR(16),
    eoir_class   VARCHAR(32, dict),
    PRIMARY KEY (object_id)
);

CREATE OR REPLACE TABLE track_fusion.truth_positions
(
    object_id  VARCHAR(16, dict, shard_key) NOT NULL,
    ts         DATETIME NOT NULL,
    lat        DOUBLE NOT NULL,
    lon        DOUBLE NOT NULL,
    alt_m      REAL
);
