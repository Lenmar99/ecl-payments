-- Phase 9: parameter changes are requested by an analyst and approved by someone else;
-- only an approval creates the new parameter version.
CREATE TABLE parameter_requests (
    request_id      BIGINT PRIMARY KEY,
    base_version    VARCHAR NOT NULL,
    new_version     VARCHAR NOT NULL,
    changes         JSON NOT NULL,
    requested_by    VARCHAR NOT NULL,
    requested_at    TIMESTAMP NOT NULL,
    status          VARCHAR NOT NULL,     -- pending | approved | rejected
    decided_by      VARCHAR,
    decided_at      TIMESTAMP
);
