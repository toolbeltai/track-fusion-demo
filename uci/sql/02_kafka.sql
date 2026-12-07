-- Kafka -> Kinetica subscriptions, one topic per table (fan-out layout).
-- Replace kafka-broker:9092 with your broker. Topics are written by uci_produce.py.
-- For the raw-only layout, run just the msg_raw pair.

CREATE DATA SOURCE uci_cop.ds_msg_raw LOCATION = 'kafka://kafka-broker:9092'
WITH OPTIONS (KAFKA_TOPIC_NAME = 'uci.msg_raw');
LOAD DATA INTO uci_cop.msg_raw FORMAT JSON
WITH OPTIONS (DATA SOURCE = 'uci_cop.ds_msg_raw', SUBSCRIBE = TRUE, KAFKA_GROUP_ID = 'uci_cop_msg_raw', ON ERROR = SKIP);

CREATE DATA SOURCE uci_cop.ds_track_point LOCATION = 'kafka://kafka-broker:9092'
WITH OPTIONS (KAFKA_TOPIC_NAME = 'uci.track_point');
LOAD DATA INTO uci_cop.track_point FORMAT JSON
WITH OPTIONS (DATA SOURCE = 'uci_cop.ds_track_point', SUBSCRIBE = TRUE, KAFKA_GROUP_ID = 'uci_cop_track_point', ON ERROR = SKIP);

-- Upserts: last write wins on the primary key.
CREATE DATA SOURCE uci_cop.ds_entity_current LOCATION = 'kafka://kafka-broker:9092'
WITH OPTIONS (KAFKA_TOPIC_NAME = 'uci.entity_current');
LOAD DATA INTO uci_cop.entity_current FORMAT JSON
WITH OPTIONS (DATA SOURCE = 'uci_cop.ds_entity_current', SUBSCRIBE = TRUE, KAFKA_GROUP_ID = 'uci_cop_entity_current',
              UPDATE_ON_EXISTING_PK = TRUE, ON ERROR = SKIP);

CREATE DATA SOURCE uci_cop.ds_entity_lost LOCATION = 'kafka://kafka-broker:9092'
WITH OPTIONS (KAFKA_TOPIC_NAME = 'uci.entity_lost');
LOAD DATA INTO uci_cop.entity_lost FORMAT JSON
WITH OPTIONS (DATA SOURCE = 'uci_cop.ds_entity_lost', SUBSCRIBE = TRUE, KAFKA_GROUP_ID = 'uci_cop_entity_lost',
              UPDATE_ON_EXISTING_PK = TRUE, ON ERROR = SKIP);

CREATE DATA SOURCE uci_cop.ds_system_current LOCATION = 'kafka://kafka-broker:9092'
WITH OPTIONS (KAFKA_TOPIC_NAME = 'uci.system_current');
LOAD DATA INTO uci_cop.system_current FORMAT JSON
WITH OPTIONS (DATA SOURCE = 'uci_cop.ds_system_current', SUBSCRIBE = TRUE, KAFKA_GROUP_ID = 'uci_cop_system_current',
              UPDATE_ON_EXISTING_PK = TRUE, ON ERROR = SKIP);

CREATE DATA SOURCE uci_cop.ds_subsystem_current LOCATION = 'kafka://kafka-broker:9092'
WITH OPTIONS (KAFKA_TOPIC_NAME = 'uci.subsystem_current');
LOAD DATA INTO uci_cop.subsystem_current FORMAT JSON
WITH OPTIONS (DATA SOURCE = 'uci_cop.ds_subsystem_current', SUBSCRIBE = TRUE, KAFKA_GROUP_ID = 'uci_cop_subsystem_current',
              UPDATE_ON_EXISTING_PK = TRUE, ON ERROR = SKIP);
