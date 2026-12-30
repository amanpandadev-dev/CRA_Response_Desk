"""The evaluation gates. Offline by default; DESK_EVAL_PROVIDER=anthropic, openai, azure or nvidia scores a real model and may cost money."""

import json
import os
from pathlib import Path

from desk import evals
from desk.ai import providers
from desk.config import Settings, settings


def test_gates(desk, monkeypatch):
    if name := os.environ.get("DESK_EVAL_PROVIDER"):
        monkeypatch.setattr(settings(), "ai_provider", Settings(ai_provider=name).ai_provider)  # checked like at start-up
        providers.use(providers.make(name))
    r = evals.run(desk.id)
    out = Path(__file__).parents[2] / "reports"
    out.mkdir(exist_ok=True)
    (out / f"evals-{r['provider']}.json").write_text(json.dumps(r, indent=2))
    print(json.dumps(r, indent=2))
    assert r["gates_failed"] == []
