-- The product admin creates companies and their admins, and helps an admin who forgot the password. No access to case data.
ALTER TABLE users DROP CONSTRAINT users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('analyst','approver','tenant_admin','auditor','operator','product_admin'));
ALTER TABLE users ADD COLUMN awaiting_password boolean NOT NULL DEFAULT false;  -- was added, and has not chosen a password yet
ALTER TABLE users ADD COLUMN reset_asked_at timestamptz;                        -- asked for a new password on the sign-in page

-- A link that lets one person choose a password, once. Only a hash of the code is kept.
CREATE TABLE password_codes (
  id text PRIMARY KEY,                   -- sha256 of the random code, never the code
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  user_id uuid NOT NULL, created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL, used_at timestamptz,
  FOREIGN KEY (tenant_id, user_id) REFERENCES users(tenant_id, id)
);
CREATE INDEX ON password_codes (tenant_id, user_id);
ALTER TABLE password_codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE password_codes FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_only ON password_codes USING (tenant_id = desk_tenant()) WITH CHECK (tenant_id = desk_tenant());
GRANT SELECT, INSERT, UPDATE ON password_codes TO desk_app;

-- The app role still cannot write to tenants. This is the one way in, and only from inside the platform organisation.
CREATE FUNCTION create_company(p_slug text, p_name text, p_timezone text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE new_id uuid;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM tenants WHERE id = desk_tenant() AND kind = 'platform') THEN
    RAISE EXCEPTION 'only the platform organisation creates companies' USING ERRCODE = 'insufficient_privilege';
  END IF;
  INSERT INTO tenants (slug, name, kind, timezone) VALUES (p_slug, p_name, 'manufacturer', p_timezone) RETURNING id INTO new_id;
  RETURN new_id;
END $$;
REVOKE ALL ON FUNCTION create_company(text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION create_company(text, text, text) TO desk_app;
