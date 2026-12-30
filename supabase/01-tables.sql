-- The tables a manufacturer's ERP offers to the CRA Response Desk. Runs in the SQL editor of a Supabase project, and in the
-- local mock (docker compose --profile erp). The Desk only reads. It never writes here.
CREATE TABLE IF NOT EXISTS erp_products (
  code text PRIMARY KEY, name text NOT NULL,
  category text NOT NULL DEFAULT 'connected_product'  -- connected_product, medical_device, vehicle or aviation
);
CREATE TABLE IF NOT EXISTS erp_versions (
  product_code text NOT NULL REFERENCES erp_products(code), version text NOT NULL,
  sbom jsonb,                                         -- the parts list, CycloneDX or SPDX JSON
  sbom_md5 text GENERATED ALWAYS AS (md5(sbom::text)) STORED,  -- lets the Desk skip a parts list it already has
  PRIMARY KEY (product_code, version)
);
CREATE TABLE IF NOT EXISTS erp_units (
  id text PRIMARY KEY, product_code text NOT NULL, version text,
  customer text NOT NULL, contact text, country text NOT NULL, units int NOT NULL,
  confidence text NOT NULL DEFAULT 'confirmed'        -- confirmed, likely or unknown
);
CREATE TABLE IF NOT EXISTS erp_vulnerabilities (
  id text PRIMARY KEY, cve text, product_code text, version text, component text,
  title text NOT NULL, details text NOT NULL DEFAULT '',
  found_by text, found_on date,
  status text NOT NULL DEFAULT 'open'                 -- the Desk reads open entries only
);

-- Customer names are in here. Row-level security without a policy keeps the publishable key out; only the secret key can read.
ALTER TABLE erp_products ENABLE ROW LEVEL SECURITY;
ALTER TABLE erp_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE erp_units ENABLE ROW LEVEL SECURITY;
ALTER TABLE erp_vulnerabilities ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON erp_products, erp_versions, erp_units, erp_vulnerabilities TO service_role;
