-- Phase 3: inputs needed by the Capital stage triggers (docs/ecl-concept.md, Staging).
-- "PD doubled since origination" needs the rating at origination.
ALTER TABLE capital_advances ADD COLUMN origination_rating INTEGER;
-- Stage 3 triggers: merchant insolvent or under fraud investigation.
ALTER TABLE merchants ADD COLUMN credit_event VARCHAR;
