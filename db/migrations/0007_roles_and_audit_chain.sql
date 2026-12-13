-- Phase 9: users with roles, and a tamper-evident (hash-chained) audit log.
CREATE TABLE users (
    user_name   VARCHAR PRIMARY KEY,
    role        VARCHAR NOT NULL,      -- analyst | approver | viewer
    active      BOOLEAN NOT NULL
);

-- each event's hash covers its content and the previous event's hash: editing or deleting
-- any event breaks the chain from that point on
ALTER TABLE audit_log ADD COLUMN prev_hash VARCHAR;
ALTER TABLE audit_log ADD COLUMN event_hash VARCHAR;
