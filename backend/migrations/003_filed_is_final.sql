-- A filed report, its receipt and every decision stay as they were, even if the application has a bug.
CREATE TRIGGER filings_append_only BEFORE UPDATE OR DELETE ON filings FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
CREATE TRIGGER approvals_append_only BEFORE UPDATE OR DELETE ON approvals FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

CREATE FUNCTION keep_filed_report() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN
  IF TG_OP = 'DELETE' OR (NEW.status, NEW.stage, NEW.revision, NEW.case_id, NEW.locked_hash, NEW.locked_content::text, NEW.approved_by, NEW.approved_at)
     IS DISTINCT FROM (OLD.status, OLD.stage, OLD.revision, OLD.case_id, OLD.locked_hash, OLD.locked_content::text, OLD.approved_by, OLD.approved_at) THEN
    RAISE EXCEPTION 'a filed report cannot change';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER filed_report_is_final BEFORE UPDATE OR DELETE ON reports FOR EACH ROW WHEN (OLD.status = 'filed') EXECUTE FUNCTION keep_filed_report();

CREATE FUNCTION keep_filed_fields() RETURNS trigger LANGUAGE plpgsql AS
$$ DECLARE rid uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.report_id ELSE OLD.report_id END;
BEGIN
  IF EXISTS (SELECT 1 FROM reports WHERE id = rid AND status = 'filed') THEN RAISE EXCEPTION 'a filed report cannot change'; END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER filed_fields_are_final BEFORE INSERT OR UPDATE OR DELETE ON report_fields FOR EACH ROW EXECUTE FUNCTION keep_filed_fields();
