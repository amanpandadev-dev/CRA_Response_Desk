"""The help chat. Dex, a helper with a face, answers from the help articles and sees no case. When that is not enough, the
person hands the chat to the development team: only then can anybody at the platform read it, and only that one chat."""

import logging
import math
import re
from collections import Counter
from datetime import timedelta
from uuid import UUID

from . import clock, clocks, companies, security
from .ai import steps
from .ai.gateway import AIUnavailable, Call
from .db import Ctx, j, tenant_tx, visiting
from .errors import Conflict, DeskError, NotFound
from .library import HELP

log = logging.getLogger("desk.help")
DEX = "Dex"
TEAM = "development team"

# ---------------------------------------------------------------- finding an article without a language model
STOP = set("""a about all am an and any are as at be been but by can could did do does for from get had has have hello help hey hi how i if in into is it its
just know like make me my need of on or our out please should so some tell than that the their them then there these they this to us use using want was we
were what when where which who why will with would you your dex desk app question work works working show cant dont im""".split())
PERSON = re.compile(r"\b(human|real person|someone real|(talk|speak|chat|connect|write) (to|with) (a |an |the |some)?(person|one|body|agent|executive|team|support|developers?|development team|colleague|staff)|"
                    r"(an?|your|the) (agent|executive|representative from (your|the) team|developer)|live (agent|chat|person)|call me|customer (care|service|support))\b", re.I)
THANKS = re.compile(r"^\W*(thanks?|thank you|thx|great|perfect|ok(ay)?|got it|that helps?( me)?|solved)[\s,!.]*(a lot|so much|very much|you|dex|that helps?|that works?)?\W*$", re.I)
HELLO = re.compile(r"^\W*(hi|hello|hey|good (morning|afternoon|evening)|hallo|moin)[\s,!.]*(there|dex)?\W*$", re.I)
WHO = re.compile(r"\b(are you (a |an )?(human|robot|bot|real|person|ai)|who are you|what are you|what can you do)\b", re.I)


def stem(w: str) -> str:
    for end, put in (("ies", "y"), ("ications", "y"), ("ification", "ify"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            w = w[: -len(end)] + put
            break
    return w[:-1] if len(w) > 3 and (w.endswith("e") or w[-1] == w[-2]) else w


def terms(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("\u2019", "")) if w not in STOP]


_INDEX = [(a, set(terms(a["words"] + " " + a["title"])), set(terms(a["text"]))) for a in HELP]
_SEEN = Counter(t for _, words, text in _INDEX for t in words | text)


def weight(term: str) -> float:
    return math.log(1 + len(HELP) / (_SEEN[term] or 0.5))


def look_up(question: str) -> dict | None:
    """The best article, or None when too little of the question is about it."""
    asked = list(dict.fromkeys(terms(question)))
    if not asked:
        return None
    total = sum(weight(t) for t in asked)
    ranked = sorted(((sum(weight(t) * (1 if t in words else 0.4 if t in text else 0) for t in asked), a["id"], a) for a, words, text in _INDEX), key=lambda x: (-x[0], x[1]))
    score, _, best = ranked[0]
    return best if score / total >= 0.5 and score >= 1.2 else None


# ---------------------------------------------------------------- the person's side
def _mine(ctx: Ctx, lock: bool = False) -> dict | None:
    return ctx.one("SELECT * FROM help_chats WHERE user_id=%s AND status<>'closed'" + (" FOR UPDATE" if lock else ""), ctx.actor_id)


def _open(ctx: Ctx) -> dict:
    chat = _mine(ctx, lock=True)
    if not chat:
        raise NotFound("An open chat")
    return chat


def _say(ctx: Ctx, chat: UUID, sender: str, name: str, body: str, **more) -> dict:
    row = ctx.one("INSERT INTO help_messages (chat_id, sender, name, body, sources, unsure, by_model, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                  chat, sender, name, body, j(more.get("sources", [])), more.get("unsure", False), more.get("by_model", False), clock.now())
    ctx.run("UPDATE help_chats SET updated_at=%s WHERE id=%s", clock.now(), chat)
    return row


def _clean(body: str) -> str:
    body = security.scrub(body.strip())
    if not body:
        raise DeskError("Write a message first.")
    return body


def messages(ctx: Ctx, chat: UUID) -> list[dict]:
    return ctx.all("SELECT id, sender, name, body, sources, unsure, by_model, created_at FROM help_messages WHERE chat_id=%s ORDER BY id", chat)


def mine(ctx: Ctx) -> dict:
    """The open chat, or the last one if it ended today, so an answer is not gone when the team has closed it."""
    chat = _mine(ctx) or ctx.one("SELECT * FROM help_chats WHERE user_id=%s AND closed_at > %s ORDER BY closed_at DESC LIMIT 1", ctx.actor_id, clock.now() - timedelta(hours=12))
    if not chat:
        return {"chat": None, "messages": [], "unread": 0}
    said = messages(ctx, chat["id"])
    return {"chat": {k: chat[k] for k in ("id", "status", "requested_at", "agent_name", "joined_at", "closed_at", "solved")}, "messages": said,
            "unread": sum(m["id"] > chat["read_up_to"] and m["sender"] != "person" for m in said)}


def write(ctx: Ctx, body: str) -> dict:
    body = _clean(body)
    now = clock.now()
    ctx.run("INSERT INTO help_chats (user_id, created_at, updated_at) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", ctx.actor_id, now, now)
    chat = _open(ctx)
    m = _say(ctx, chat["id"], "person", ctx.actor, body)
    if chat["status"] == "live":
        _tell_team(ctx, chat, f"{_company(ctx)}: {ctx.actor} wrote in the help chat.", f"{chat['id']}:wrote:{chat['read_up_to']}", [chat["agent_id"]])
    return {"message": m["id"], "chat": chat["id"], "ask_dex": chat["status"] == "bot"}


def answer(tenant_id: UUID, chat_id: UUID, question_id: int) -> None:
    """Runs after the question was saved and the reply left, so a slow model holds up nobody and no connection."""
    with tenant_tx(tenant_id) as ctx:
        said = messages(ctx, chat_id)
        on = ctx.get("The organisation", "SELECT ai_enabled FROM tenants WHERE id=%s", tenant_id)["ai_enabled"]
    question = next(m["body"] for m in said if m["id"] == question_id)
    earlier = [{"who": "person" if m["sender"] == "person" else "dex", "text": m["body"][:600]} for m in said if m["id"] < question_id and m["sender"] in ("person", "bot")][-6:]
    try:
        reply = small_talk(question) or from_articles(tenant_id, question, earlier, on)
    except Exception:  # whatever went wrong, the person gets an answer and a way to a person
        log.exception("the help answer failed")
        reply = {"body": "Something went wrong on my side. You can ask again, or I can connect you with our development team.", "unsure": True}
    with tenant_tx(tenant_id) as ctx:
        chat = ctx.one("SELECT status FROM help_chats WHERE id=%s FOR UPDATE", chat_id)
        if chat and chat["status"] == "bot":  # meanwhile the person may have asked for the team
            _say(ctx, chat_id, "bot", DEX, **reply)


def small_talk(text: str) -> dict | None:
    if WHO.search(text):
        return {"body": "I am Dex, the Desk's helper. I am software, not a person. I know how the app works, and I cannot see your cases. When I do not know something, I can connect you with a person from our development team."}
    if PERSON.search(text):
        return {"body": "Of course. Shall I connect you with a person from our development team? They will see this chat, but not your cases.", "unsure": True}
    if THANKS.match(text):
        return {"body": "Glad to help. Ask me again whenever you need to."}
    if HELLO.match(text):
        return {"body": "Hello! What would you like to know about the Desk?"}
    return None


def from_articles(tenant_id: UUID, question: str, earlier: list[dict], ai_on: bool) -> dict:
    from .config import settings

    ids, text, model = [], "", False
    try:
        if not ai_on:
            raise AIUnavailable("switched off", "off")
        out = steps.answer_help(Call(tenant_id, None, None, "help", "helper"), question, earlier, HELP)
        ids, text, model = (out.article_ids, out.answer.strip(), settings().ai_provider != "offline") if out.found else ([], "", False)
    except AIUnavailable:  # Dex then finds the article by its words, as it does without a language model
        if hit := look_up(question):
            ids, text = [hit["id"]], hit["text"]
    if not ids:
        return {"body": "I do not know this one, and I would rather not guess. I can connect you with a person from our development team, or you can ask in other words.", "unsure": True}
    used = [a for a in HELP if a["id"] in ids]
    return {"body": text, "sources": [{k: a[k] for k in ("id", "title", "to", "label") if k in a} for a in used[:3]], "by_model": model}


def ask_team(ctx: Ctx) -> dict:
    chat = _mine(ctx, lock=True)
    if not chat:
        raise DeskError("Write your question first, so the team knows what it is about.")
    if chat["status"] != "bot":
        return {"ok": True}
    if not ctx.one("SELECT 1 FROM help_messages WHERE chat_id=%s AND sender='person'", chat["id"]):
        raise DeskError("Write your question first, so the team knows what it is about.")
    now = clock.now()
    ctx.run("UPDATE help_chats SET status='waiting', requested_at=%s WHERE id=%s", now, chat["id"])
    _say(ctx, chat["id"], "note", DEX, "I passed this chat to our development team. Your deadlines go on meanwhile, so do not wait for an answer if a report is due.")
    ctx.log("help.requested", "help_chat", chat["id"])
    _tell_team(ctx, chat, f"{_company(ctx)}: {ctx.actor} asks for a person in the help chat.", f"{chat['id']}:asked:{clock.iso(now)}")
    return {"ok": True}


def back_to_dex(ctx: Ctx) -> dict:
    chat = _open(ctx)
    if chat["status"] != "waiting":
        raise Conflict("Somebody from the team has already joined." if chat["status"] == "live" else "Nobody was asked to join.")
    _say(ctx, chat["id"], "note", DEX, "I told the team that you no longer need them. You can go on with me.")  # said first, so the team's list hears it
    ctx.run("UPDATE help_chats SET status='bot', requested_at=NULL WHERE id=%s", chat["id"])
    ctx.log("help.withdrawn", "help_chat", chat["id"])
    return {"ok": True}


def finish(ctx: Ctx, solved: bool) -> dict:
    chat = _open(ctx)
    _say(ctx, chat["id"], "note", ctx.actor, f"{ctx.actor} ended the chat.")
    ctx.run("UPDATE help_chats SET status='closed', closed_at=%s, solved=%s WHERE id=%s", clock.now(), solved, chat["id"])
    if chat["requested_at"]:
        ctx.log("help.closed", "help_chat", chat["id"], solved=solved)
    return {"ok": True}


def seen(ctx: Ctx, chat_id: UUID, up_to: int) -> dict:
    ctx.run("UPDATE help_chats SET read_up_to=greatest(read_up_to, %s) WHERE id=%s AND user_id=%s", up_to, chat_id, ctx.actor_id)
    ctx.run("UPDATE notices SET read_at=%s WHERE user_id=%s AND read_at IS NULL AND level='help' AND dedupe_key LIKE %s", clock.now(), ctx.actor_id, f"{chat_id}:%")
    return {"ok": True}


def _company(ctx: Ctx) -> str:
    return ctx.get("The organisation", "SELECT name FROM tenants WHERE id=%s", ctx.tenant_id)["name"]


def _tell_team(ctx: Ctx, chat: dict, message: str, key: str, people: list[UUID] | None = None) -> None:
    for tid in companies.tenants(ctx, "platform"):
        with visiting(ctx, tid) as t:
            team = [u["id"] for u in t.all("SELECT id FROM users WHERE role='operator' AND NOT disabled")]
            clocks.notify(t, [u for u in team if people is None or u in people], None, "help", message, key)


# ---------------------------------------------------------------- the development team's side
ROW = """SELECT c.id, c.status, c.requested_at, c.joined_at, c.closed_at, c.updated_at, c.agent_id, c.agent_name, c.solved, u.name AS person, u.role AS person_role,
         (SELECT body FROM help_messages m WHERE m.chat_id=c.id AND m.sender='person' ORDER BY m.id DESC LIMIT 1) AS last,
         (SELECT sender FROM help_messages m WHERE m.chat_id=c.id AND m.sender<>'note' ORDER BY m.id DESC LIMIT 1) AS last_by
         FROM help_chats c JOIN users u ON u.id=c.user_id WHERE c.requested_at IS NOT NULL"""


def requests(ctx: Ctx) -> list[dict]:
    """Waiting first, longest wait on top. A chat nobody handed over never appears."""
    out = []
    for tid in companies.tenants(ctx, "manufacturer"):
        with visiting(ctx, tid) as t:
            out += [x | {"tenant": tid, "company": _company(t)} for x in t.all(ROW + " AND (c.status<>'closed' OR c.closed_at > %s) ORDER BY c.updated_at DESC LIMIT 50", clock.now() - timedelta(days=7))]
    order = {"waiting": 0, "live": 1, "closed": 2}
    return sorted(out, key=lambda x: (order[x["status"]], x["requested_at"].timestamp() * (1 if x["status"] == "waiting" else -1)))


def _team(ctx: Ctx, tenant: UUID):
    if tenant not in companies.tenants(ctx, "manufacturer"):
        raise NotFound("The chat")
    return visiting(ctx, tenant, actor=f"{ctx.actor} ({TEAM})", actor_id=ctx.actor_id, role=ctx.role)


def _handed_over(t: Ctx, chat_id: UUID) -> dict:
    return t.get("The chat", "SELECT * FROM help_chats WHERE id=%s AND requested_at IS NOT NULL FOR UPDATE", chat_id)


def read(ctx: Ctx, tenant: UUID, chat_id: UUID) -> dict:
    with _team(ctx, tenant) as t:
        row = t.get("The chat", ROW + " AND c.id=%s", chat_id)
        return row | {"tenant": tenant, "company": _company(t), "messages": messages(t, chat_id)}


def join(ctx: Ctx, tenant: UUID, chat_id: UUID, take_over: bool) -> dict:
    with _team(ctx, tenant) as t:
        chat = _handed_over(t, chat_id)
        if chat["status"] == "closed":
            raise Conflict("This chat has ended.")
        if chat["agent_id"] == ctx.actor_id:
            return {"ok": True}
        if chat["status"] == "live" and not take_over:
            raise Conflict(f"{chat['agent_name']} has already joined this chat.")
        t.run("UPDATE help_chats SET status='live', agent_id=%s, agent_name=%s, joined_at=%s WHERE id=%s", ctx.actor_id, ctx.actor, clock.now(), chat_id)
        _say(t, chat_id, "note", ctx.actor, f"{ctx.actor} from the {TEAM} joined.")
        t.log("help.joined", "help_chat", chat_id)
        clocks.notify(t, [chat["user_id"]], None, "help", f"{ctx.actor} from the {TEAM} joined your help chat.", f"{chat_id}:joined:{ctx.actor_id}")
    return {"ok": True}


def _own(ctx: Ctx, t: Ctx, chat_id: UUID) -> dict:
    chat = _handed_over(t, chat_id)
    if chat["status"] != "live":
        raise Conflict("This chat has ended." if chat["status"] == "closed" else "Join the chat first.")
    if chat["agent_id"] != ctx.actor_id:
        raise Conflict(f"{chat['agent_name']} is in this chat. Take it over first.")
    return chat


def reply(ctx: Ctx, tenant: UUID, chat_id: UUID, body: str) -> dict:
    body = _clean(body)
    with _team(ctx, tenant) as t:
        chat = _own(ctx, t, chat_id)
        _say(t, chat_id, "team", ctx.actor, body)
        # One notice for everything written since the person last looked. Opening the chat marks it as read.
        clocks.notify(t, [chat["user_id"]], None, "help", f"{ctx.actor} from the {TEAM} answered in your help chat.", f"{chat_id}:answer:{chat['read_up_to']}")
    return {"ok": True}


def end(ctx: Ctx, tenant: UUID, chat_id: UUID, solved: bool) -> dict:
    with _team(ctx, tenant) as t:
        _own(ctx, t, chat_id)
        _say(t, chat_id, "note", ctx.actor, f"{ctx.actor} ended the chat. If something is still open, just ask again.")
        t.run("UPDATE help_chats SET status='closed', closed_at=%s, solved=%s WHERE id=%s", clock.now(), solved, chat_id)
        t.log("help.closed", "help_chat", chat_id, solved=solved)
    return {"ok": True}
