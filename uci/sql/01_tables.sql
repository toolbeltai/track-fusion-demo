-- UCI common operating picture: tables.
-- Schema name uci_cop; change it with: sed 's/uci_cop/<your schema>/g'
--
-- One append-only raw table (every message, full payload) plus a few wide
-- tables organized by entity, not by platform. All IDs are UCI UUIDs.

CREATE SCHEMA IF NOT EXISTS uci_cop;

-- Every UCI message as received. Append-only; partitioned by message time.
CREATE TABLE uci_cop.msg_raw
(
    msg_type        VARCHAR(64, dict) NOT NULL,   -- UCI message (root element) name
    system_id       UUID,                         -- MessageHeader/SystemID: the sender
    msg_ts          TIMESTAMP NOT NULL,           -- MessageHeader/Timestamp
    mode            VARCHAR(32, dict),            -- LIVE | EXERCISE | SIMULATION | ...
    classification  VARCHAR(4, dict),             -- SecurityInformation/Classification
    schema_version  VARCHAR(16, dict),
    subject_id      UUID,                         -- entity / system / subsystem the message is about
    x               DOUBLE,                       -- longitude, degrees (when the message has a position)
    y               DOUBLE,                       -- latitude, degrees
    alt_m           REAL,
    produced_ms     LONG,                         -- producer clock, for latency measurement
    ingest_ts       TIMESTAMP (init_with_now),    -- set by Kinetica on insert
    payload         VARCHAR                       -- original message text (XML or JSON)
    -- Option: payload VARCHAR(compress(zstd)) stored our XML payloads about 5.5x smaller
    -- on disk (same size in RAM). The ingest numbers in the README were run without it.
)
PARTITION BY INTERVAL (msg_ts)
PARTITIONS (STARTING AT ('2026-01-01') INTERVAL (INTERVAL '1' HOUR));

-- Position history of everything that moves, in Kinetica's track shape
-- (TRACKID, TIMESTAMP, x, y). kind = ENTITY (a reported track, from Entity)
-- or PLATFORM (a system's own position, from PositionReport).
CREATE TABLE uci_cop.track_point
(
    TRACKID      VARCHAR(36, shard_key) NOT NULL,  -- EntityID or SystemID UUID
    "TIMESTAMP"  TIMESTAMP NOT NULL,
    x            DOUBLE NOT NULL,
    y            DOUBLE NOT NULL,
    alt_m        REAL,
    speed_mps    REAL,
    course_deg   REAL,
    kind         VARCHAR(16, dict) NOT NULL,
    reporter_id  UUID,                              -- system that reported it
    label        VARCHAR(64),
    identity     VARCHAR(16, dict),                 -- StandardIdentity
    environment  VARCHAR(16, dict),                 -- AIR | SEA_SURFACE | GROUND | ...
    produced_ms  LONG,
    ingest_ts    TIMESTAMP (init_with_now)
);
-- Not time-partitioned: Kinetica treats a table with TRACKID/TIMESTAMP/x/y as a
-- track table and rejects interval partitioning on TIMESTAMP ("TRACK tables
-- must be partitioned on TRACKID"). It is sharded on TRACKID instead.

-- Latest state per entity: upserted (last write wins) from Entity messages
-- (kind ENTITY) and PositionReport messages (kind PLATFORM, entity_id = SystemID).
CREATE TABLE uci_cop.entity_current
(
    entity_id    UUID NOT NULL,
    last_ts      TIMESTAMP NOT NULL,
    kind         VARCHAR(16, dict) NOT NULL,
    label        VARCHAR(64),
    status       VARCHAR(16, dict),                 -- EntityStatus
    source_type  VARCHAR(32, dict),                 -- Source/SourceType (SELF_REPORT for platforms)
    reporter_id  UUID,
    x            DOUBLE,
    y            DOUBLE,
    alt_m        REAL,
    speed_mps    REAL,
    course_deg   REAL,
    identity     VARCHAR(16, dict),
    environment  VARCHAR(16, dict),
    produced_ms  LONG,
    ingest_ts    TIMESTAMP (init_with_now),
    PRIMARY KEY (entity_id)
);

-- Entities reported lost (EntityLost). Kept apart so a lost report never
-- blanks out the last known position in entity_current.
CREATE TABLE uci_cop.entity_lost
(
    entity_id         UUID NOT NULL,
    lost_ts           TIMESTAMP NOT NULL,
    last_observed_ts  TIMESTAMP,
    reporter_id       UUID,
    produced_ms       LONG,
    PRIMARY KEY (entity_id)
);

-- Latest status per platform (SystemStatus).
CREATE TABLE uci_cop.system_current
(
    system_id        UUID NOT NULL,
    label            VARCHAR(64),
    last_ts          TIMESTAMP NOT NULL,
    state            VARCHAR(16, dict),
    source           VARCHAR(16, dict),
    subsystem_count  INT,
    produced_ms      LONG,
    PRIMARY KEY (system_id)
);

-- Latest status per sensor / subsystem (SubsystemStatus); system_id = sender.
CREATE TABLE uci_cop.subsystem_current
(
    subsystem_id  UUID NOT NULL,
    system_id     UUID,
    label         VARCHAR(64),
    last_ts       TIMESTAMP NOT NULL,
    state         VARCHAR(24, dict),
    model         VARCHAR(32, dict),
    produced_ms   LONG,
    PRIMARY KEY (subsystem_id)
);
