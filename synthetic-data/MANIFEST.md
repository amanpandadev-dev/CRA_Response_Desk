# Data in this folder

Everything here is fictional except `feeds/advisories.json`, which holds real public entries.

| File | What it is | Licence |
| --- | --- | --- |
| `sboms/` | Made-up products with real package names and versions | Ours |
| `erp/` | Made-up customers and installed units | Ours |
| `brevaria-vulnerability-list.csv` | A made-up list for the demo company Brevaria, to upload on the Data page. The CVE identifiers are real | Ours |
| `demo-users.json` | Made-up people and the shared demo password | Ours |
| `walkthrough.json` | A made-up manufacturer and its people, onboarded by `scripts/walkthrough.py` | Ours |
| `gold/` | Hand-labelled examples for the accuracy tests, labelled by one author | Ours |
| `feeds/advisories.json`, exploited dates | [CISA KEV](https://github.com/cisagov/kev-data) | CC0-1.0 |
| `feeds/advisories.json`, titles, descriptions, severity, package ranges | [GitHub Advisory Database](https://github.com/github/advisory-database), descriptions shortened | CC-BY 4.0 |

Live sources the Desk reads: CISA KEV (CC0), ENISA EUVD (licence and limits not found, verify before redistributing) and the GitHub Advisory Database (CC-BY 4.0).
Not connected yet: OSV.dev and NVD. NVD data would need its attribution notice.

Rebuild with `python generate.py`. Add `--feeds DIR` to rebuild the advisory snapshot from downloaded files.
