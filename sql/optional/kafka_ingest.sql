-- Live ingest from Kafka (pairs with stream_kafka.py). NOT run in our tests:
-- see the README. Replace broker:9092 with your broker, run 01 + 02 first
-- (python3 load.py --tables-only), then this file, then 03-06.
--
-- Each subscription appends JSON messages to a raw table; field names in the
-- messages match the column names. Bad records go to a side table instead of
-- stopping the load.

CREATE OR REPLACE DATA SOURCE track_fusion.ds_radar    LOCATION = 'KAFKA://broker:9092' WITH OPTIONS (KAFKA_TOPIC_NAME = 'tfd.radar');
CREATE OR REPLACE DATA SOURCE track_fusion.ds_rf       LOCATION = 'KAFKA://broker:9092' WITH OPTIONS (KAFKA_TOPIC_NAME = 'tfd.rf');
CREATE OR REPLACE DATA SOURCE track_fusion.ds_eoir     LOCATION = 'KAFKA://broker:9092' WITH OPTIONS (KAFKA_TOPIC_NAME = 'tfd.eoir');
CREATE OR REPLACE DATA SOURCE track_fusion.ds_remoteid LOCATION = 'KAFKA://broker:9092' WITH OPTIONS (KAFKA_TOPIC_NAME = 'tfd.remoteid');
CREATE OR REPLACE DATA SOURCE track_fusion.ds_adsb     LOCATION = 'KAFKA://broker:9092' WITH OPTIONS (KAFKA_TOPIC_NAME = 'tfd.adsb');

LOAD DATA INTO track_fusion.raw_radar FORMAT JSON WITH OPTIONS (
    DATA SOURCE = 'track_fusion.ds_radar', SUBSCRIBE = TRUE, KAFKA_OFFSET_RESET_POLICY = 'earliest',
    BAD RECORD TABLE = 'track_fusion.bad_radar', ON ERROR = SKIP);
LOAD DATA INTO track_fusion.raw_rf FORMAT JSON WITH OPTIONS (
    DATA SOURCE = 'track_fusion.ds_rf', SUBSCRIBE = TRUE, KAFKA_OFFSET_RESET_POLICY = 'earliest',
    BAD RECORD TABLE = 'track_fusion.bad_rf', ON ERROR = SKIP);
LOAD DATA INTO track_fusion.raw_eoir FORMAT JSON WITH OPTIONS (
    DATA SOURCE = 'track_fusion.ds_eoir', SUBSCRIBE = TRUE, KAFKA_OFFSET_RESET_POLICY = 'earliest',
    BAD RECORD TABLE = 'track_fusion.bad_eoir', ON ERROR = SKIP);
LOAD DATA INTO track_fusion.raw_remoteid FORMAT JSON WITH OPTIONS (
    DATA SOURCE = 'track_fusion.ds_remoteid', SUBSCRIBE = TRUE, KAFKA_OFFSET_RESET_POLICY = 'earliest',
    BAD RECORD TABLE = 'track_fusion.bad_remoteid', ON ERROR = SKIP);
LOAD DATA INTO track_fusion.raw_adsb FORMAT JSON WITH OPTIONS (
    DATA SOURCE = 'track_fusion.ds_adsb', SUBSCRIBE = TRUE, KAFKA_OFFSET_RESET_POLICY = 'earliest',
    BAD RECORD TABLE = 'track_fusion.bad_adsb', ON ERROR = SKIP);
