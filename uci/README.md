# UCI messages into Kinetica

A prototype ingest of UCI (Universal Command and Control Interface) messages into Kinetica, plus a common-operating-picture data model and the numbers we measured running it. Everything below was run on the hardware listed further down; anything we didn't run is listed at the end under "Not tested".

## What UCI gives you

UCI is a government-owned message standard, published at <https://gitlab.com/open-arsenal/uci/standard> (version 2.6, released 8 July 2026, Distribution Statement A). The schema is XML Schema: `UCI_MessageDefinitions_v2_6_0.xsd` (725 message elements) plus `UCI_SecurityMarkings_v2_6_0.xsd`, in the zip under `UCI Release Documentation - UCI Schema/`. The standard says it doesn't prescribe an encoding or transport.

Each message has the same top: `SecurityInformation` (classification, owner/producer), then `MessageHeader` (`SystemID/UUID` of the sender, `Timestamp`, `SchemaVersion`, `Mode`), then `MessageData`. There's no message ID in the header, so a raw store can't deduplicate on one. Every object is identified by a UUID (`EntityID`, `SystemID`, `SubsystemID`). Angles are radians and speeds are m/s.

This prototype uses five message types:

| Message | What it is | Goes to |
|---|---|---|
| `PositionReport` | a platform's own position | `track_point`, `entity_current` (kind PLATFORM) |
| `Entity` | a track a system reports (kinematics, identity) | `track_point`, `entity_current` (kind ENTITY) |
| `EntityLost` | a track is lost | `entity_lost` |
| `SystemStatus` | platform health | `system_current` |
| `SubsystemStatus` | sensor / subsystem health | `subsystem_current` |

Every message, of any type, also goes to `msg_raw`.

On JSON: the UCI repo describes itself as having "JSON serialization utilities", but at version 2.6 it contains only the XSDs and documents. The open-arsenal hello-world code carries UCI as JSON (root element name as the top key, element names as keys, repeated elements as arrays) and validates it against the XSD. The simulator and converter here handle both that JSON form and XML.

Kinetica can't take UCI as it arrives. Its loaders read delimited text, Avro, JSON/GeoJSON, Parquet and shapefiles, its Kafka subscriptions read JSON, GeoJSON or Avro, and there are no XML functions in its SQL. So there's a converter between the bus and Kinetica.

## Get the schema

We don't ship UCI files. Download the schema zip from the UCI repo and unzip it:

```
curl -L -o uci-schema.zip "https://gitlab.com/api/v4/projects/open-arsenal%2Fuci%2Fstandard/repository/files/UCI%20Release%20Documentation%20-%20UCI%20Schema%2F03_UCI-STD-002_Rev6_UCI_Schema_v2_6-CDRL.zip/raw?ref=main"
unzip uci-schema.zip -d uci-schema
```

## The data model

Organize by entity, not by platform, and keep the raw messages too.

- `msg_raw` is append-only and holds every message: type, sender, time, a few extracted fields (subject ID, position) and the full original payload as a string. It's partitioned by hour on message time, and it's what you audit, replay or re-derive from.
- `track_point` holds the position history of everything that moves, in Kinetica's track shape (`TRACKID`, `TIMESTAMP`, `x`, `y`) so the `ST_TRACK*` functions work on it. A platform's own position and the tracks it reports both land here; `kind` tells them apart.
- `entity_current`, `entity_lost`, `system_current` and `subsystem_current` are small tables with one row per thing, upserted (last write wins) from Kafka.
- `live_picture` and `platform_picture` are materialized views over those small tables; they never scan history.

A per-platform layout would put the same object in many tables (every platform that sees it) and turn "what's in this box right now" into a union over all of them. With the entity layout that question hits one small table.

The converter (`uci_flatten.py`) writes one flat JSON row per target table to a Kafka topic per table, and Kinetica subscribes to each topic. We also measured the other option: subscribing only `msg_raw` and building the normalized tables as materialized views over it. That works too (see "Raw-only layout" below).

## Run it

You need Kafka (we used Redpanda v24.2.7), Kinetica 7.2 and Python 3.12 with `pip install -r requirements.txt`.

```
# 1. check generated messages against the XSD
python3 uci_sim.py --platforms 12 --tracks 500 --seconds 60 > sample.xml
python3 validate_xml.py uci-schema/UCI_MessageDefinitions_v2_6_0.xsd sample.xml

# 2. tables, Kafka subscriptions, views (schema uci_cop; topics uci.<table>)
#    create the six topics first, and set the broker in 02_kafka.sql
#    run sql/01_tables.sql, sql/02_kafka.sql, sql/03_views.sql in Workbench or KiSQL

# 3. send traffic: 8 processes, ~4,000 tracks + ~100 platforms at 1 Hz, live clock
python3 uci_produce.py --brokers broker:9092 --live --rate 4100 --seconds 120 \
    --workers 8 --platforms 12 --tracks 500

# 4. measure (env KINETICA_URL, KINETICA_USER, KINETICA_PASSWORD)
cd bench
python3 latency.py uci_cop --seconds 60      # produced -> visible lag
python3 queries.py uci_cop                   # times sql/04_queries.sql
python3 refresh.py uci_cop                   # history-derived views, build + refresh
python3 drain.py uci_cop msg_raw track_point # ingest rate while a backlog drains
```

`uci_produce.py --layout raw` sends only the raw topic.

## Measured

Hardware: one box with 12 CPUs (Intel Xeon E5-2690 v3, 2.6 GHz) and 32 GB RAM, Ubuntu 24.04. Kinetica 7.2.3.24 CPU edition (`kinetica/kinetica-cpu:7.2.3` container, 1 head + 2 worker ranks), Redpanda on 2 cores, and the producer (8 processes) all ran on this same box, which other workloads were also using. No GPU. Queries ran from the same box over REST, so the times include about 2 ms of round trip.

Messages were simulated XML (average 1.3 KB) that validates against the 2.6 XSD; we checked 31,000 of them (all five types) with `validate_xml.py`, none invalid. Each UCI message becomes about three Kafka rows (raw, track point, current state).

Converter and producer:

- Converting XML to flat rows: 20,000 to 28,000 msgs/s on one laptop core across two runs (JSON input: 67,000 to 99,000). On the test box, generating, converting and publishing XML ran at 18,000 to 19,000 msgs/s with 8 processes.

Ingest, draining a Kafka backlog with all six subscriptions running at once:

- 1M messages into an empty schema: `msg_raw` loaded at 55,000 rows/s, `track_point` at 128,000 rows/s.
- 2.9M messages on top of 2.1M: `msg_raw` 52,000 rows/s (peak 10 s window 61,000), `track_point` 119,000 rows/s, while 2.9M upserts also went into `entity_current`. Every message arrived (`msg_raw` counts matched the producer exactly).

Live, producer stamping each row with its send time:

| Rate (UCI msgs/s) | Rows already stored | Kafka to table, per row (p50 / p95) | Produced to visible in `live_picture` (p50 / p95 / max) |
|---|---|---|---|
| 4,100 | 2.1M | 96 / 142 ms | 254 / 435 / 886 ms |
| 4,100 | 5.0M | 97 / 147 ms | 281 / 496 / 1,059 ms |
| 12,600 | 6.0M | 733 / 3,750 ms | 1,330 / 2,269 / 2,352 ms |

We aimed for 16,000/s in the last run but the producer only reached 12,600 because it shared CPUs with Kinetica and Redpanda. At that rate the box was saturated. The backlog runs show Kinetica alone loads faster than this producer could feed it, so the live ceiling we hit belongs to this single shared box, not to Kinetica.

Materialized views:

- `live_picture` (over the upsert tables, about 10,000 rows), refreshed by hand during the 4,100/s load: 0.04 s median.
- Latest point per track computed from all of `track_point` history (GROUP BY with ARG_MAX): built in 0.08 s at 1M rows, 0.19 s at 5M; under 4,100/s load each refresh took 0.15 s at 2M and 0.22 s at 5.4M.
- `live_from_tracks` (latest point per track over the last 5 minutes, REFRESH EVERY 1 SECOND): refresh 0.23 s median; produced to visible p50 916 ms, p95 1.9 s at 4,100/s.

Query times, median of 5 runs (sql/04_queries.sql):

| Query | 1M | 5M | 7.1M |
|---|---|---|---|
| Q1 entities in a box now | 15 ms | 15 ms | 20 ms |
| Q2 counts by identity now | 25 ms | 23 ms | 27 ms |
| Q3 degraded platforms | 14 ms | 12 ms | 12 ms |
| Q4 one entity's track history | 26 ms | 22 ms | 24 ms |
| Q5 who was in a box during 2 min | 23 ms | 14 ms | 14 ms |
| Q6 distance per track, 2 min (`ST_TRACKLENGTH`) | 70 ms | 88 ms | 66 ms |
| Q7 message mix per minute, whole raw table | 36 ms | 44 ms | 47 ms |
| Q8 last 10 raw messages about one entity | 23 ms | 32 ms | 34 ms |

Storage at 5M messages: `msg_raw` took 7.2 GB of RAM and 7.1 GB on disk (6.9 GB of it the payload); `track_point` 1.6 GB RAM, 1.0 GB disk. A copy of the payload column with `compress(zstd)` was about 5.5x smaller on disk and the same size in RAM.

## Raw-only layout

Subscribing only `msg_raw` and deriving everything else in Kinetica also held up at this size. A filter view of track points over `msg_raw` built in 0.03 s at 5M rows; latest position per entity from `msg_raw` built in 0.17 s. The same questions ran about twice as fast on the normalized tables (Q5: 33 ms from `msg_raw`, 14 ms from `track_point` at 7.1M; Q6: 118 ms vs 63 ms at 5M), and both are fast enough for a live picture.

We'd still keep the normalized tables, for reasons other than query speed. The narrow track table is about a fifth of the raw table's RAM, so history can stay in memory while old raw partitions move to cheaper storage. The track table is also what the track functions expect. And the small current tables keep the live view off history entirely.

## Things that surprised us

- Kinetica treats any table with `TRACKID`, `TIMESTAMP`, `x`, `y` as a track table and refuses to interval-partition it on time ("TRACK tables must be partitioned on TRACKID"). `track_point` is sharded on `TRACKID` and not time-partitioned; `msg_raw` is.
- Upserts leave the replaced rows' space behind. After roughly 7M upserts `entity_current` held 10,238 live rows but used about 1 GB of RAM and 0.6 GB of disk, and it didn't shrink during the test. Kinetica documents a compaction (`/admin/rebalance` with `compact_only`), which we didn't run because it's a database-wide admin action. If that's a problem at your update rates, `live_from_tracks` gives a picture about 1 to 2 s old with no upsert table at all.
- The Kafka loader's default batching didn't add visible delay: at 4,100 msgs/s rows were in the table about 100 ms after they were sent.

## Not tested

- Real UCI traffic. All messages were simulated; real messages are larger and use many more of the 725 types. Only the five types above have extractors; any other type still lands in `msg_raw` with its header fields.
- More than 7.1M messages. Disk on the shared box ran out first. We haven't measured query or refresh times at 50M or more, and haven't tested tiering old `msg_raw` partitions out of RAM.
- A GPU build, more than one node, or Kafka with TLS or authentication.
- Ingest rate with `compress(zstd)` on the payload, and compaction of upserted tables.
- Track fusion. Each reporting system keeps its own `EntityID` for an object, so one aircraft seen by two platforms shows up as two entities. Correlating them is a separate job.
- Validating the JSON form against the XSD. We validated the XML form; the JSON is built from the same model.
- Out-of-order messages. Upserts are last-write-wins in arrival order (rows are keyed by subject ID so one entity stays on one Kafka partition); a late, older message would overwrite a newer one.
