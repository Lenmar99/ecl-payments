-- Phase 6: point-in-time history (so an opening position can be rebuilt) and the
-- allowance movement / P&L reconciliation outputs.

-- lifecycle of receivables: open between invoice_date and settlement or write-off
ALTER TABLE receivables ADD COLUMN settled_date DATE;
ALTER TABLE receivables ADD COLUMN written_off_date DATE;

-- when merchant states took effect (so a run as of an earlier date does not see later events)
ALTER TABLE merchants ADD COLUMN status_date DATE;
ALTER TABLE merchants ADD COLUMN watchlist_date DATE;
ALTER TABLE merchants ADD COLUMN credit_event_date DATE;

-- the exposure a write-off removed (receivable_id or advance_id)
ALTER TABLE write_offs ADD COLUMN exposure_id BIGINT;

-- cash balances by date
CREATE TABLE fi_balances (
    fi_id           BIGINT NOT NULL,
    as_of_date      DATE NOT NULL,
    balance_cents   BIGINT NOT NULL,
    PRIMARY KEY (fi_id, as_of_date)
);

ALTER TABLE runs ADD COLUMN opening_run_id VARCHAR;

-- IFRS 7 allowance roll-forward per class and stage ('1','2','3','none','overlay')
CREATE TABLE allowance_movements (
    closing_run_id   VARCHAR NOT NULL,
    opening_run_id   VARCHAR NOT NULL,
    exposure_class   VARCHAR NOT NULL,
    stage            VARCHAR NOT NULL,
    line             VARCHAR NOT NULL,
    allowance_cents  BIGINT NOT NULL,
    pnl_cents        BIGINT NOT NULL,
    PRIMARY KEY (closing_run_id, exposure_class, stage, line)
);

-- P&L identity per class: charge = write-offs + closing - opening - recoveries
CREATE TABLE reconciliations (
    closing_run_id     VARCHAR NOT NULL,
    opening_run_id     VARCHAR NOT NULL,
    exposure_class     VARCHAR NOT NULL,
    opening_cents      BIGINT NOT NULL,
    closing_cents      BIGINT NOT NULL,
    write_offs_cents   BIGINT NOT NULL,
    recoveries_cents   BIGINT NOT NULL,
    pnl_charge_cents   BIGINT NOT NULL,
    difference_cents   BIGINT NOT NULL,
    status             VARCHAR NOT NULL,   -- reconciled | broken
    PRIMARY KEY (closing_run_id, exposure_class)
);
