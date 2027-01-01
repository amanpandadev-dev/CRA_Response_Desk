"""The help chat: what Dex knows, when it gives up, and who can read a chat before and after it was handed over."""

import json

import psycopg
import pytest
from conftest import HASH, OWNER_URL, PASSWORD, WORKER  # noqa: F401
from fastapi.testclient import TestClient
from test_api import client_for

from desk import helpdesk, seed
from desk.ai import providers
from desk.ai.providers import Reply
from desk.api.app import LIMITER, app
from desk.db import tenant_tx
from desk.library import HELP

ASKED = {
    "How do I open a case?": "open-case", "how long do i have for the early warning": "deadlines", "I forgot my password": "password", "how can I upload an SBOM": "upload-sbom",
    "why was no product found": "no-match", "why can't I approve my own report": "approve", "does the desk send the report to ENISA automatically": "file", "we made a mistake in a filed report": "after-filing",
    "how do I add a colleague": "people", "connect our ERP system": "erp", "is my data sent to an AI": "ai", "can I reopen a closed case": "close", "must we report this vulnerability": "legal",
    "which CSIRT do I choose": "csirt", "how do i change the awareness time": "awareness", "do weekends count": "deadlines", "how to import customers from csv": "customers",
}
UNKNOWN = ["###", "what is the weather today", "can you write me a poem", "the page shows error 500 after upload", "what does your product cost", "invoice is wrong", "integrate with SAP", "what is your refund policy"]


@pytest.fixture(scope="module")
def team(database):
    """The platform organisation with two people who answer, each signed in."""
    import conftest

    slug = f"help-platform-{WORKER}"
    tid = seed.create_tenant(OWNER_URL, slug, "Platform", "platform", "Europe/Berlin", "", "", "", None, None)
    out = {"id": tid}
    for name in ("Olga Ops", "Pim Ops"):
        with tenant_tx(tid) as ctx:
            ctx.one("INSERT INTO users (email, name, role, duties, password_hash) VALUES (%s,%s,'operator','{}',%s) RETURNING id", f"{name.split()[0].lower()}@{slug}.example", name, conftest.HASH)
        c = TestClient(app, base_url="http://localhost")
        assert c.post("/api/login", json={"organisation": slug, "email": f"{name.split()[0].lower()}@{slug}.example", "password": PASSWORD}).status_code == 200
        c.headers["x-csrf-token"] = c.get("/api/me").json()["csrf"]
        out[name.split()[0]] = c
    return out


@pytest.fixture(autouse=True)
def quiet():
    LIMITER.hits.clear()


def ask(c, text):
    r = c.post("/api/help/messages", json={"body": text})
    assert r.status_code == 200, r.text
    return c.get("/api/help").json()


def row(team, desk, who="Olga"):
    return next((x for x in team[who].get("/api/help/requests").json() if x["tenant"] == str(desk.id)), None)


def test_dex_finds_the_article_or_says_that_it_does_not_know():
    assert {q: (helpdesk.look_up(q) or {}).get("id") for q in ASKED} == ASKED
    assert [q for q in UNKNOWN if helpdesk.look_up(q)] == []


def test_the_articles_are_sound():
    assert len({a["id"] for a in HELP}) == len(HELP)
    for a in HELP:
        assert len(a["text"]) <= 400 and "\u2014" not in a["text"] and a.get("to", "/").startswith("/"), a["id"]


def test_a_question_and_its_answer(desk):
    c = client_for(desk, "analyst")
    assert c.get("/api/help").json()["chat"] is None
    got = ask(c, "How do I open a case?")
    assert [m["sender"] for m in got["messages"]] == ["person", "bot"] and got["chat"]["status"] == "bot" and got["unread"] == 1
    assert got["messages"][1]["sources"][0]["to"] == "/signals"
    last = got["messages"][-1]["id"]
    c.post("/api/help/seen", json={"chat": got["chat"]["id"], "up_to": last})
    assert c.get("/api/help").json()["unread"] == 0
    assert client_for(desk, "approver").get("/api/help").json()["chat"] is None  # a chat is one person's own


@pytest.mark.parametrize("text", ["can I talk to a real person", "connect me to an executive", "what is the weather today"])
def test_dex_offers_a_person_but_does_not_hand_over_by_itself(desk, team, text):
    got = ask(client_for(desk, "analyst"), text)
    assert got["messages"][-1]["unsure"] and got["chat"]["status"] == "bot" and row(team, desk) is None


def test_handing_over_and_back(desk, team):
    c, olga, pim = client_for(desk, "analyst"), team["Olga"], team["Pim"]
    assert c.post("/api/help/team").status_code == 400  # nothing was asked yet
    chat = ask(c, "Our export has a strange error. password: hunter2hunter2")["chat"]["id"]
    at = f"/api/help/requests/{desk.id}/{chat}"
    for m, p in (("GET", at), ("POST", at + "/join")):  # not handed over: nobody at the platform can read or join it
        assert olga.request(m, p, json={} if m == "POST" else None).status_code == 404
    assert c.post("/api/help/team").status_code == 200 and c.post("/api/help/team").status_code == 200
    assert row(team, desk)["status"] == "waiting" and "asks for a person" in json.dumps(olga.get("/api/notices").json())
    assert olga.post(at + "/reply", json={"body": "Hi"}).status_code == 409  # join first
    assert ask(c, "How do I open a case?")["messages"][-1]["sender"] == "person"  # Dex is quiet from now on

    assert olga.post(at + "/join", json={}).status_code == 200
    assert pim.post(at + "/join", json={}).status_code == 409 and pim.post(at + "/reply", json={"body": "Hi"}).status_code == 409
    seen = olga.get(at).json()
    assert seen["person"] == "Analyst" and "hunter2" not in json.dumps(seen) and "[removed]" in seen["messages"][0]["body"]
    assert olga.post(at + "/reply", json={"body": "I will look at it."}).status_code == 200
    got = c.get("/api/help").json()
    assert got["chat"]["agent_name"] == "Olga Ops" and got["messages"][-1]["sender"] == "team"
    assert c.post("/api/help/dex").status_code == 409  # somebody is there already
    assert sum("answered in your help chat" in n["message"] for n in c.get("/api/notices").json()) == 1

    assert pim.post(at + "/join", json={"take_over": True}).status_code == 200 and olga.post(at + "/reply", json={"body": "?"}).status_code == 409
    assert pim.post(at + "/close", json={"solved": True}).status_code == 200
    assert c.get("/api/help").json()["chat"]["status"] == "closed" and pim.post(at + "/reply", json={"body": "?"}).status_code == 409
    fresh = ask(c, "How do I open a case?")
    assert fresh["chat"]["id"] != chat and len(fresh["messages"]) == 2
    done = [e["action"] for e in desk.rows("SELECT action FROM ledger WHERE object_type='help_chat' ORDER BY seq")]
    assert done == ["help.requested", "help.joined", "help.joined", "help.closed"]
    from desk import ledger
    with tenant_tx(desk.id) as ctx:
        assert ledger.verify(ctx.conn, ctx.tenant_id)["problems"] == []
        assert "strange error" not in json.dumps([e["payload"] for e in ctx.all("SELECT payload FROM ledger WHERE object_type='help_chat'")])


def test_withdrawing_the_request_hides_the_chat_again(desk, team):
    c = client_for(desk, "analyst")
    chat = ask(c, "what is the weather today")["chat"]["id"]
    c.post("/api/help/team")
    assert row(team, desk)
    assert c.post("/api/help/dex").status_code == 200 and row(team, desk) is None
    assert team["Olga"].get(f"/api/help/requests/{desk.id}/{chat}").status_code == 404
    assert ask(c, "How do I open a case?")["messages"][-1]["sender"] == "bot"
    assert c.post("/api/help/close", json={"solved": True}).status_code == 200


def test_another_company_and_other_roles_see_nothing(desk, team):
    c = client_for(desk, "analyst")
    chat = ask(c, "what is the weather today")["chat"]["id"]
    c.post("/api/help/team")
    assert client_for(desk, "tenant_admin").get("/api/help/requests").status_code == 403
    assert team["Olga"].post("/api/help/messages", json={"body": "x"}).status_code == 403
    assert team["Olga"].get(f"/api/help/requests/{team['id']}/{chat}").status_code == 404
    with tenant_tx(team["id"]) as other:
        assert other.all("SELECT 1 FROM help_chats") == [] and other.all("SELECT 1 FROM help_messages") == []


def test_what_was_said_cannot_be_changed(desk):
    ask(client_for(desk, "analyst"), "How do I open a case?")
    for sql in ("UPDATE help_messages SET body='x'", "DELETE FROM help_messages", "DELETE FROM help_chats"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), tenant_tx(desk.id) as ctx:
            ctx.run(sql)


def test_too_many_messages_are_slowed_down(desk):
    c = client_for(desk, "analyst")
    assert [c.post("/api/help/messages", json={"body": "hello"}).status_code for _ in range(16)][-2:] == [200, 429]
    assert c.post("/api/help/messages", json={"body": "x" * 2001}).status_code == 422 and c.post("/api/help/messages", json={"body": "  "}).status_code in (400, 429)


class Model:
    name = "stub"

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def send(self, **k):
        self.calls.append(k)
        a = self.answers.pop(0)
        return Reply(content=[{"type": "text", "text": json.dumps(a)}], model="stub")


def test_a_model_may_only_say_what_the_articles_say(desk):
    good = {"found": True, "answer": "Tick a signal on Signals, then open a case from it.", "article_ids": ["open-case"]}
    m = Model({"found": True, "answer": "Call us on 0800 123456.", "article_ids": ["open-case"]}, good)
    providers.use(m)
    got = ask(client_for(desk, "analyst"), "How do I start?")["messages"][-1]
    assert got["body"] == good["answer"] and len(m.calls) == 2
    sent = json.dumps(m.calls[0]["data"])
    assert "Analyst" not in sent.replace("Analysts", "") and desk.slug not in sent  # neither the person nor the company
    bad = {"found": True, "answer": "It costs 5000 euros.", "article_ids": ["nothing"]}
    providers.use(Model(bad, bad))
    assert ask(client_for(desk, "approver"), "How do I open a case?")["messages"][-1]["sources"][0]["id"] == "open-case"  # falls back to the article itself


def test_dex_works_with_the_ai_switched_off(desk):
    with tenant_tx(desk.id) as ctx:
        ctx.run("UPDATE tenants SET ai_enabled=false WHERE id=%s", desk.id)
    assert ask(client_for(desk, "analyst"), "How do I open a case?")["messages"][-1]["sources"][0]["id"] == "open-case"
    assert desk.rows("SELECT 1 FROM ai_calls") == []


def test_an_answer_that_comes_too_late_is_dropped(desk, team):
    c = client_for(desk, "analyst")
    got = ask(c, "what is the weather today")
    c.post("/api/help/team")
    helpdesk.answer(desk.id, got["chat"]["id"], got["messages"][0]["id"])
    assert c.get("/api/help").json()["messages"][-1]["sender"] == "note"
