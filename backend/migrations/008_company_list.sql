-- The company's own vulnerability list can also come from a form or a file, not only from the ERP. added_by: who entered a signal.
ALTER TABLE signals DROP CONSTRAINT signals_source_check;
ALTER TABLE signals ADD CONSTRAINT signals_source_check CHECK (source IN ('kev','euvd','github','osv','ticket','customer','threat_intel','analyst','erp','company'));
ALTER TABLE signals ADD COLUMN added_by uuid;
