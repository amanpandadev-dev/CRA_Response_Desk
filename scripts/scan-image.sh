#!/usr/bin/env bash
# Known flaws (high or critical, with a fix available) and secrets in the finished image, one line each. Fails if there are any.
# Left out: the fictional parts lists, whose products are vulnerable on purpose, and one rule for example text in Anthropic's library.
set -euo pipefail
cd "$(dirname "$0")/.."
TRIVY=ghcr.io/aquasecurity/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
docker pull --quiet "$TRIVY" >/dev/null
out="$(mktemp)"
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock "$TRIVY" \
  image --quiet --format json --severity HIGH,CRITICAL --ignore-unfixed --skip-dirs /app/synthetic-data "${1:-cra-response-desk:local}" >"$out"
jq -r '.Results[]? | .Target as $t | ((.Vulnerabilities // [])[] | "\(.Severity) \(.VulnerabilityID) \(.PkgName) \(.InstalledVersion), fixed in \(.FixedVersion) [\($t)]"),
       ((.Secrets // [])[] | select((.RuleID == "gcp-service-account" and ($t | test("^/?opt/venv/lib/python3[.]13/site-packages/anthropic/(types|resources)/"))) | not) | "\(.Severity) secret, rule \(.RuleID), \($t):\(.StartLine)")' "$out" | sort -u | tee "$out.found"
n="$(wc -l <"$out.found")"; echo "$n findings."; [ "$n" -eq 0 ]
