from typing import Literal

from pydantic import BaseModel, ConfigDict


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Candidate(Out):
    component_id: str
    likely_same: bool
    likelihood: float
    reason: str


class MatchOut(Out):
    candidates: list[Candidate]


class Claim(Out):
    statement: str
    direction: Literal["for", "against"]
    document_id: str
    quote: str


class FindingOut(Out):
    conclusion: Literal["exploited", "affected", "severe_incident", "none", "unclear"]
    summary: str
    claims: list[Claim]
    open_questions: list[str]


class DraftField(Out):
    key: str
    value: str
    fact_keys: list[str]


class DraftOut(Out):
    fields: list[DraftField]


class Problem(Out):
    field: str
    message: str
    quote: str


class HelpOut(Out):
    found: bool
    answer: str
    article_ids: list[str]


class CheckOut(Out):
    problems: list[Problem]
