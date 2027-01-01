"""The one place that decides who may do what. Routes name an action; nothing else in the code checks a role."""

from .errors import Denied

ANALYST, APPROVER, ADMIN, AUDITOR, OPERATOR = "analyst", "approver", "tenant_admin", "auditor", "operator"
PRODUCT_ADMIN = "product_admin"  # creates companies and their admins. Sees no case data
SUPPORT = "support"  # someone from the platform inside a support session that the tenant granted. Read-only.
ROLES = (ANALYST, APPROVER, ADMIN, AUDITOR, OPERATOR, PRODUCT_ADMIN, SUPPORT)

INSIDE = {ANALYST, APPROVER, ADMIN, AUDITOR}
EVERYONE = INSIDE | {OPERATOR, PRODUCT_ADMIN, SUPPORT}
ACTIONS: dict[str, set[str]] = {
    "self.read": EVERYONE,
    "self.update": EVERYONE,
    # cases
    "case.read": INSIDE | {SUPPORT},
    "case.open": {ANALYST},
    "case.edit": {ANALYST},            # facts, matches, findings, classification, awareness, CSIRT, assignment
    "case.close": {ANALYST},
    "case.close_confirm": {APPROVER},
    "awareness.confirm": {APPROVER},
    "ai.request": {ANALYST},
    # reports
    "report.edit": {ANALYST, APPROVER},  # wording only. The service narrows it by report status
    "report.submit": {ANALYST},
    "report.decide": {APPROVER},
    "report.file": {APPROVER},           # and the named-representative duty, checked in the service
    "contradiction.decide": {ANALYST},
    "ticket.request": {ANALYST},
    "ticket.decide": {APPROVER},
    # learning
    "learning.read": INSIDE | {SUPPORT},
    "learning.decide": {APPROVER},
    # registry
    "product.read": INSIDE | {SUPPORT},
    "product.write": {ADMIN},
    "customer.read": {ANALYST, APPROVER, ADMIN},  # customer names and contacts, never for AI, auditors or support
    "data.manage": {ADMIN},            # the Data page: everything the company feeds the Desk with, customers included
    # proof
    "ledger.read": {APPROVER, ADMIN, AUDITOR, SUPPORT},
    "evidence.export": {APPROVER, AUDITOR},
    "oversight.read": INSIDE | {SUPPORT},
    # administration
    "tenant.admin": {ADMIN},
    # help chat. An auditor may ask too: a question changes nothing in a case
    "help.use": INSIDE,
    # platform
    "help.answer": {OPERATOR},         # only chats that somebody handed over
    "ops.read": {OPERATOR},
    "ops.support": {OPERATOR, PRODUCT_ADMIN},  # only with a grant from the company
    "company.manage": {PRODUCT_ADMIN},  # companies, their admins and those admins' password links
}


def allowed(role: str, action: str) -> bool:
    return role in ACTIONS[action]


def require(role: str, action: str) -> None:
    if not allowed(role, action):
        raise Denied()


def permissions(role: str) -> list[str]:
    return sorted(a for a, roles in ACTIONS.items() if role in roles)
