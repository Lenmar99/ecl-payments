-- Phase 8: sensitivities on every run, stress tests, the H1 2026 replay, monitoring.

CREATE TABLE run_sensitivities (
    run_id          VARCHAR NOT NULL,
    exposure_class  VARCHAR NOT NULL,
    driver          VARCHAR NOT NULL,     -- pd | lgd | adverse_weights
    shock           DOUBLE NOT NULL,      -- +0.10 / -0.10
    ecl_cents       BIGINT NOT NULL,
    PRIMARY KEY (run_id, exposure_class, driver, shock)
);

CREATE TABLE stress_runs (
    stress_id         VARCHAR PRIMARY KEY,
    base_run_id       VARCHAR NOT NULL,
    kind              VARCHAR NOT NULL,   -- single_name | sector_shock | correlated_downturn
    spec              JSON NOT NULL,
    own_funds_cents   BIGINT NOT NULL,
    created_by        VARCHAR NOT NULL,
    created_at        TIMESTAMP NOT NULL
);

CREATE TABLE stress_results (
    stress_id         VARCHAR NOT NULL,
    exposure_class    VARCHAR NOT NULL,
    base_cents        BIGINT NOT NULL,
    stressed_cents    BIGINT NOT NULL,
    PRIMARY KEY (stress_id, exposure_class)
);

CREATE TABLE replays (
    replay_id         VARCHAR PRIMARY KEY,
    parameter_version VARCHAR NOT NULL,
    parameter_hash    VARCHAR NOT NULL,
    snapshot_id       VARCHAR NOT NULL,
    from_date         DATE NOT NULL,
    to_date           DATE NOT NULL,
    reported          JSON NOT NULL,      -- reported figures the replay is compared with
    created_at        TIMESTAMP NOT NULL
);

-- trade receivables, month by month, split into the one-off names and the baseline book
CREATE TABLE replay_points (
    replay_id               VARCHAR NOT NULL,
    as_of                   DATE NOT NULL,
    grp                     VARCHAR NOT NULL,  -- baseline | single_counterparty_event | legacy_clean_up
    exposure_cents          BIGINT NOT NULL,
    allowance_cents         BIGINT NOT NULL,
    write_offs_to_date_cents BIGINT NOT NULL,
    PRIMARY KEY (replay_id, as_of, grp)
);
