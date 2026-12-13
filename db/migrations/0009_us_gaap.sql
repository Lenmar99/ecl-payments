-- US GAAP basis (docs/ecl-concept.md, US GAAP basis): CECL results per run, same shape as
-- run_results (stage 3 = credit-impaired, otherwise no stage), and the ASC 450 accrual on
-- merchant liability next to the IAS 37 provision.
CREATE TABLE run_results_us_gaap (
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

ALTER TABLE merchant_liability_results ADD COLUMN asc450_accrual_cents BIGINT;
