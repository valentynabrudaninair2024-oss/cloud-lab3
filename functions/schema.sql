CREATE TABLE IF NOT EXISTS readings (
    sensor_id    VARCHAR(64)      NOT NULL,
    measured_at  TIMESTAMPTZ      NOT NULL,
    sensor_type  VARCHAR(16)      NOT NULL,
    value        DOUBLE PRECISION NOT NULL,
    unit         VARCHAR(8)       NOT NULL,
    raw_value    DOUBLE PRECISION NOT NULL,
    raw_unit     VARCHAR(8)       NOT NULL,
    delta        DOUBLE PRECISION,
    status       VARCHAR(16)      NOT NULL CHECK (status IN ('ok', 'anomaly', 'out_of_range')),
    lat          DOUBLE PRECISION NOT NULL,
    lon          DOUBLE PRECISION NOT NULL,
    message_id   VARCHAR(64)      NOT NULL,
    object_key   VARCHAR(256),
    received_at  TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (sensor_id, measured_at)
);

CREATE INDEX IF NOT EXISTS readings_status_idx ON readings (status) WHERE status <> 'ok';
