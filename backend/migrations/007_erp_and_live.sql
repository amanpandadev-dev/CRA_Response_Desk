-- The ERP connection, its vulnerability list as signals, and a word to every open browser after each change.
ALTER TABLE integrations DROP CONSTRAINT integrations_kind_check;
ALTER TABLE integrations ADD CONSTRAINT integrations_kind_check CHECK (kind IN ('github','servicenow','supabase'));
ALTER TABLE signals DROP CONSTRAINT signals_source_check;
ALTER TABLE signals ADD CONSTRAINT signals_source_check CHECK (source IN ('kev','euvd','github','osv','ticket','customer','threat_intel','analyst','erp'));

-- Every action writes to the ledger, so the ledger is the one place to listen. Postgres sends this only when the change is saved.
-- It carries two ids and no content: each browser then asks for what its person may see.
CREATE FUNCTION tell_browsers() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_notify('desk_changes', NEW.tenant_id::text || ' ' || coalesce(NEW.case_id::text, ''));
  RETURN NULL;
END $$;
CREATE TRIGGER ledger_tells_browsers AFTER INSERT ON ledger FOR EACH ROW EXECUTE FUNCTION tell_browsers();
