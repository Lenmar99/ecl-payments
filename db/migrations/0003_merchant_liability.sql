-- Phase 4: merchant potential liability (economic view; IAS 37 provision kept separate
-- from the IFRS 9 allowance). One row per run x merchant, plus the per-method split.
CREATE TABLE merchant_liability_results (
    run_id                    VARCHAR NOT NULL,
    merchant_id               BIGINT NOT NULL,
    horizon_days              INTEGER NOT NULL,      -- max(fulfilment, dispute window)
    pd_horizon                DOUBLE NOT NULL,
    gead_cents                BIGINT NOT NULL,       -- base scenario
    payables_cents            BIGINT NOT NULL,
    deposit_cents             BIGINT NOT NULL,
    guarantees_lc_cents       BIGINT NOT NULL,
    withheld_cents            BIGINT NOT NULL,
    nead_cents                BIGINT NOT NULL,       -- base scenario
    nead_severe_cents         BIGINT NOT NULL,
    el_cents                  BIGINT NOT NULL,       -- scenario-weighted economic EL
    el_bps_of_volume          DOUBLE NOT NULL,
    take_rate_bps             DOUBLE NOT NULL,
    required_deposit_cents    BIGINT NOT NULL,
    deposit_shortfall_cents   BIGINT NOT NULL,
    single_name_utilization   DOUBLE NOT NULL,
    individually_assessed     BOOLEAN NOT NULL,
    probable_outflow          BOOLEAN NOT NULL,
    ias37_provision_cents     BIGINT NOT NULL,
    flags                     JSON NOT NULL,
    PRIMARY KEY (run_id, merchant_id)
);

CREATE TABLE merchant_liability_methods (
    run_id                    VARCHAR NOT NULL,
    merchant_id               BIGINT NOT NULL,
    payment_method            VARCHAR NOT NULL,
    undelivered_cents         BIGINT NOT NULL,       -- base scenario
    chargebacks_cents         BIGINT NOT NULL,
    refunds_cents             BIGINT NOT NULL,
    PRIMARY KEY (run_id, merchant_id, payment_method)
);
