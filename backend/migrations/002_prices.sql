-- Prices are dated and sourced. Recheck them against the provider's page before quoting any cost.
INSERT INTO model_prices (model, effective_from, input_per_mtok, output_per_mtok, source) VALUES
  ('claude-opus-5-6',   '2026-12-10', 4.00, 20.00, 'Anthropic list price as cached 10 Dec 2026. Recheck.'),
  ('claude-sonnet-5-6', '2026-12-10', 2.00, 10.00, 'Anthropic list price as cached 10 Dec 2026. Recheck.'),
  ('claude-haiku-5-5',  '2026-12-10', 0.10,  0.50, 'Anthropic list price as cached 10 Dec 2026, prompts up to 100K tokens. Recheck.');
