-- Phase 5: overlays applied to each run (reported separately from model ECL).
CREATE TABLE run_overlays (
    run_id              VARCHAR NOT NULL,
    overlay_id          BIGINT NOT NULL,
    exposure_class      VARCHAR NOT NULL,
    segment             VARCHAR,
    amount_cents        BIGINT NOT NULL,
    PRIMARY KEY (run_id, overlay_id)
);
-- Who proposed the overlay and when (owner is accountable; approver is the second pair of eyes).
ALTER TABLE overlays ADD COLUMN created_at TIMESTAMP;
