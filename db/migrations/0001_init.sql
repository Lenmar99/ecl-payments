-- Core data model from docs/ecl-concept.md ("Core data model").
-- Portable SQL (DuckDB for the prototype, PostgreSQL later).
-- All money columns are integer cents (EUR), suffix _cents.

CREATE TABLE merchants (
    merchant_id         BIGINT PRIMARY KEY,
    name                VARCHAR NOT NULL,
    pillar              VARCHAR NOT NULL,      -- digital | unified_commerce | platforms
    region              VARCHAR NOT NULL,      -- emea | north_america | asia_pacific | latin_america
    merchant_category   VARCHAR NOT NULL,
    risk_tier           VARCHAR NOT NULL,      -- low | medium | high (from category)
    size_tier           VARCHAR NOT NULL,      -- enterprise | mid_market | smb
    platform_partner    VARCHAR,               -- set for platforms merchants
    onboarding_date     DATE NOT NULL,
    internal_rating     INTEGER NOT NULL,      -- 1 (best) .. 10 (worst)
    watchlist_flag      BOOLEAN NOT NULL,
    account_status      VARCHAR NOT NULL,      -- active | offboarded | dormant
    take_rate_bps       DOUBLE NOT NULL        -- net revenue / processed volume
);

CREATE TABLE merchant_daily (
    merchant_id         BIGINT NOT NULL,
    business_date       DATE NOT NULL,
    payment_method      VARCHAR NOT NULL,      -- card_ecom | card_pos | wallet | sepa_dd | ach | bank_transfer
    volume_cents        BIGINT NOT NULL,
    transactions        INTEGER NOT NULL,
    chargebacks_cents   BIGINT NOT NULL,
    refunds_cents       BIGINT NOT NULL,
    fraud_cents         BIGINT NOT NULL,
    fulfilment_days     INTEGER NOT NULL,
    settlement_cents    BIGINT NOT NULL,
    PRIMARY KEY (merchant_id, business_date, payment_method)
);

CREATE TABLE coverage (
    merchant_id             BIGINT PRIMARY KEY,
    payables_held_cents     BIGINT NOT NULL,
    deposit_cents           BIGINT NOT NULL,
    guarantees_cents        BIGINT NOT NULL,
    letters_of_credit_cents BIGINT NOT NULL,
    settlement_delay_days   INTEGER NOT NULL
);

CREATE TABLE capital_advances (
    advance_id              BIGINT PRIMARY KEY,
    merchant_id             BIGINT NOT NULL,
    amount_cents            BIGINT NOT NULL,
    fee_cents               BIGINT NOT NULL,
    holdback_pct            DOUBLE NOT NULL,
    origination_date        DATE NOT NULL,
    expected_daily_pace_cents BIGINT NOT NULL,  -- holdback x expected daily sales at origination
    expected_term_days      INTEGER NOT NULL,
    status                  VARCHAR NOT NULL,   -- active | repaid | written_off
    closed_date             DATE,
    stage                   INTEGER             -- assigned by the engine (phase 3); NULL until then
);

CREATE TABLE capital_repayments (
    advance_id          BIGINT NOT NULL,
    business_date       DATE NOT NULL,
    collected_cents     BIGINT NOT NULL,
    sales_cents         BIGINT NOT NULL,
    PRIMARY KEY (advance_id, business_date)
);

CREATE TABLE receivables (
    receivable_id       BIGINT PRIMARY KEY,
    counterparty_type   VARCHAR NOT NULL,      -- merchant | financial_institution
    counterparty_id     BIGINT NOT NULL,       -- merchants.merchant_id or fi_counterparties.fi_id
    receivable_type     VARCHAR NOT NULL,      -- trade | settlement | negative_balance
    product             VARCHAR NOT NULL,      -- acquiring | issuing | accounts
    amount_cents        BIGINT NOT NULL,
    invoice_date        DATE NOT NULL,
    due_date            DATE NOT NULL,
    days_past_due       INTEGER NOT NULL,      -- at the reporting date
    aging_bucket        VARCHAR NOT NULL
);

CREATE TABLE fi_counterparties (
    fi_id               BIGINT PRIMARY KEY,
    name                VARCHAR NOT NULL,
    fi_type             VARCHAR NOT NULL,      -- central_bank | commercial_bank | scheme | bnpl | settlement_partner
    country             VARCHAR NOT NULL,
    rating              VARCHAR NOT NULL,      -- S&P-equivalent long-term rating
    balance_cents       BIGINT NOT NULL        -- cash held (banks); 0 for schemes/partners (see receivables)
);

CREATE TABLE commitments (
    commitment_id       BIGINT PRIMARY KEY,
    commitment_type     VARCHAR NOT NULL,      -- bank_guarantee | letter_of_credit | undrawn_capital_offer
    beneficiary         VARCHAR NOT NULL,
    merchant_id         BIGINT,                -- set for undrawn Capital offers
    notional_cents      BIGINT NOT NULL,
    ccf                 DOUBLE NOT NULL,
    issue_date          DATE NOT NULL,
    expiry_date         DATE NOT NULL
);

CREATE TABLE macro_scenarios (
    scenario            VARCHAR NOT NULL,      -- base | upside | downside | severe
    region              VARCHAR NOT NULL,
    quarter             VARCHAR NOT NULL,      -- e.g. 2026Q3
    gdp_growth          DOUBLE NOT NULL,       -- % year on year
    unemployment        DOUBLE NOT NULL,       -- %
    consumer_spending   DOUBLE NOT NULL,       -- % year on year
    insolvency_rate     DOUBLE NOT NULL,       -- % of firms per year
    airline_index       DOUBLE NOT NULL,       -- 100 = reporting date
    travel_index        DOUBLE NOT NULL,
    retail_index        DOUBLE NOT NULL,
    weight              DOUBLE NOT NULL,
    PRIMARY KEY (scenario, region, quarter)
);

CREATE TABLE model_parameters (
    version             VARCHAR NOT NULL,
    name                VARCHAR NOT NULL,
    value               JSON NOT NULL,
    description         VARCHAR NOT NULL,
    approved_by         VARCHAR,
    approved_at         TIMESTAMP,
    PRIMARY KEY (version, name)
);

CREATE TABLE overlays (
    overlay_id          BIGINT PRIMARY KEY,
    exposure_class      VARCHAR NOT NULL,
    segment             VARCHAR,
    amount_cents        BIGINT NOT NULL,
    rationale           VARCHAR NOT NULL,
    owner               VARCHAR NOT NULL,
    approver            VARCHAR,
    approved_at         TIMESTAMP,
    effective_date      DATE NOT NULL,
    expiry_date         DATE NOT NULL,
    status              VARCHAR NOT NULL       -- proposed | approved | expired | rejected
);

CREATE TABLE runs (
    run_id              VARCHAR PRIMARY KEY,
    reporting_date      DATE NOT NULL,
    parameter_version   VARCHAR NOT NULL,
    parameter_hash      VARCHAR NOT NULL,
    snapshot_id         VARCHAR NOT NULL,
    scenario_set        VARCHAR NOT NULL,
    status              VARCHAR NOT NULL,      -- queued | running | succeeded | failed | blocked
    created_by          VARCHAR NOT NULL,
    created_at          TIMESTAMP NOT NULL,
    finished_at         TIMESTAMP,
    message             VARCHAR
);

CREATE TABLE run_results (
    run_id              VARCHAR NOT NULL,
    exposure_class      VARCHAR NOT NULL,
    exposure_id         BIGINT NOT NULL,
    scenario            VARCHAR NOT NULL,      -- base | upside | downside | severe | weighted
    stage               INTEGER,
    pd                  DOUBLE NOT NULL,
    lgd                 DOUBLE NOT NULL,
    ead_cents           BIGINT NOT NULL,
    ecl_cents           BIGINT NOT NULL,
    PRIMARY KEY (run_id, exposure_class, exposure_id, scenario)
);

CREATE TABLE audit_log (
    event_id            BIGINT PRIMARY KEY,
    occurred_at         TIMESTAMP NOT NULL,
    user_name           VARCHAR NOT NULL,
    action              VARCHAR NOT NULL,
    entity              VARCHAR NOT NULL,
    entity_id           VARCHAR,
    before_value        JSON,
    after_value         JSON
);

-- Added beyond the spec's table list (needed by the spec's features):
-- realized write-off history (provision matrix roll rates, backtest, H1 2026 replay).
CREATE TABLE write_offs (
    write_off_id        BIGINT PRIMARY KEY,
    write_off_date      DATE NOT NULL,
    exposure_class      VARCHAR NOT NULL,      -- trade_receivables | capital | ...
    counterparty_type   VARCHAR NOT NULL,
    counterparty_id     BIGINT NOT NULL,
    amount_cents        BIGINT NOT NULL,
    recovery_cents      BIGINT NOT NULL,
    reason              VARCHAR NOT NULL       -- business_as_usual | single_counterparty_event | legacy_clean_up | ...
);

-- Every run records which data snapshot it used.
CREATE TABLE data_snapshots (
    snapshot_id         VARCHAR PRIMARY KEY,   -- content hash
    created_at          TIMESTAMP NOT NULL,
    seed                BIGINT NOT NULL,
    generator_version   VARCHAR NOT NULL,
    config_hash         VARCHAR NOT NULL,
    reporting_date      DATE NOT NULL,
    row_counts          JSON NOT NULL
);
