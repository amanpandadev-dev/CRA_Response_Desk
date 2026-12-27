"""The evaluation gates. Offline by default; DESK_EVAL_PROVIDER=anthropic scores Claude and costs money."""

import json
import os
from pathlib import Path

from desk import evals
from desk.ai import providers


def test_gates(desk):
    if os.environ.get("DESK_EVAL_PROVIDER") == "anthropic":
        providers.use(providers.AnthropicProvider())
    r = evals.run(desk.id)
    out = Path(__file__).parents[2] / "reports"
    out.mkdir(exist_ok=True)
    (out / f"evals-{r['provider']}.json").write_text(json.dumps(r, indent=2))
    print(json.dumps(r, indent=2))
    assert r["gates_failed"] == []
