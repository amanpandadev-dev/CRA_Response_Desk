-- Brevaria Motion, a fictional manufacturer. People, customers and findings are invented; package names and CVE numbers are real.
CREATE FUNCTION pg_temp.parts(product text, version text, purls text[]) RETURNS jsonb LANGUAGE sql AS $$
  SELECT jsonb_build_object('bomFormat', 'CycloneDX', 'specVersion', '1.6', 'version', 1,
    'metadata', jsonb_build_object('component', jsonb_build_object('type', 'firmware', 'name', product, 'version', version)),
    'components', (SELECT jsonb_agg(jsonb_build_object('type', 'library', 'name', regexp_replace(split_part(p, '@', 1), '^.*/', ''), 'version', split_part(p, '@', 2), 'purl', p)) FROM unnest(purls) p))
$$;

INSERT INTO erp_products (code, name) VALUES
  ('DR-40', 'Drive controller DR-40'), ('HM-10', 'Operator panel HM-10'), ('SV-2', 'Servo gateway SV-2') ON CONFLICT DO NOTHING;
INSERT INTO erp_versions (product_code, version, sbom) VALUES
  ('DR-40', '2.3', pg_temp.parts('DR-40', '2.3', ARRAY['pkg:generic/busybox@1.36.1', 'pkg:generic/openssl@3.0.15', 'pkg:generic/linux@6.6.52', 'pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1', 'pkg:maven/org.apache.logging.log4j/log4j-api@2.14.1', 'pkg:maven/com.fasterxml.jackson.core/jackson-databind@2.17.2'])),
  ('HM-10', '1.8', pg_temp.parts('HM-10', '1.8', ARRAY['pkg:generic/busybox@1.36.1', 'pkg:generic/openssl@3.0.15', 'pkg:npm/next@14.2.10', 'pkg:npm/react@18.3.1'])),
  ('SV-2', '4.0', pg_temp.parts('SV-2', '4.0', ARRAY['pkg:generic/dropbear@2024.85', 'pkg:generic/zlib@1.3.1', 'pkg:golang/golang.org/x/net@0.15.0'])) ON CONFLICT DO NOTHING;
INSERT INTO erp_units (id, product_code, version, customer, contact, country, units) VALUES
  ('BM-1001', 'DR-40', '2.3', 'Officine Tresa (fictional)', 'it@officine-tresa.example', 'IT', 340),
  ('BM-1002', 'DR-40', '2.3', 'Walzwerk Ohlau (fictional)', 'security@walzwerk-ohlau.example', 'DE', 210),
  ('BM-1003', 'DR-40', NULL,  'Papeterie Vauclin (fictional)', 'support@vauclin.example', 'FR', 45),
  ('BM-1004', 'HM-10', '1.8', 'Officine Tresa (fictional)', 'it@officine-tresa.example', 'IT', 120),
  ('BM-1005', 'HM-10', '1.8', 'Hafenkran Lindau (fictional)', 'ot@hafenkran-lindau.example', 'AT', 60),
  ('BM-1006', 'SV-2', '4.0', 'Conservas Mirador (fictional)', 'planta@mirador.example', 'ES', 95) ON CONFLICT DO NOTHING;
INSERT INTO erp_vulnerabilities (id, cve, product_code, version, component, title, details, found_by, found_on, status) VALUES
  ('VL-01', 'CVE-2021-44228', 'DR-40', '2.3', 'log4j-core 2.14.1', 'Log4Shell in the DR-40 log service', 'The log service of the drive controller uses log4j-core 2.14.1. A device at a customer opened an unknown LDAP connection to the internet, and the customer reports a new administrator account that nobody created.', 'Product security scan', '2026-12-28', 'open'),
  ('VL-02', 'CVE-2025-29927', 'HM-10', '1.8', 'next 14.2.10', 'Sign-in check of the HM-10 web panel can be skipped', 'The operator panel uses next 14.2.10. A special request header skips the sign-in check. No attack has been seen.', 'Product security scan', '2026-12-28', 'open'),
  ('VL-03', 'CVE-2023-44487', 'SV-2', '4.0', 'golang.org/x/net 0.15.0', 'HTTP/2 rapid reset can stop the SV-2 gateway', 'Many quickly cancelled requests can make the gateway stop answering. No attack has been seen.', 'Product security scan', '2026-12-29', 'open'),
  ('VL-04', NULL, 'HM-10', '1.8', NULL, 'Service menu of the HM-10 has a known default PIN', 'The PIN of the service menu is printed in the public manual.', 'Service team', '2026-12-29', 'open'),
  ('VL-05', 'CVE-2020-11023', 'HM-10', '1.7', 'jquery 3.4.1', 'Old jQuery in the HM-10', 'Removed in version 1.8.', 'Product security scan', '2026-11-03', 'closed') ON CONFLICT DO NOTHING;
