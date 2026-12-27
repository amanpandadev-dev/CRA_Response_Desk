import re
from uuid import UUID, uuid4

from . import clock
from .config import settings
from .db import Ctx
from .errors import DeskError, NotFound
from .ledger import sha256

PROOF = {b"%PDF-": "application/pdf", b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
MAX_PROOF = 10 * 1024 * 1024


def save(ctx: Ctx, name: str, mime: str, raw: bytes) -> dict:
    """The path starts with the tenant and holds no part of the name a person typed."""
    fid = uuid4()
    rel = f"{ctx.tenant_id}/{fid}"
    path = settings().data_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    clean = re.sub(r"[^\w.\- ]", "_", name.rsplit("/", 1)[-1])[:120] or "file"
    return ctx.one("INSERT INTO files (id, name, mime, size, sha256, path, uploaded_by, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                   fid, clean, mime, len(raw), sha256(raw), rel, ctx.actor_id, clock.now())


def save_proof(ctx: Ctx, name: str, raw: bytes) -> dict:
    if len(raw) > MAX_PROOF:
        raise DeskError("The proof is over 10 MB.")
    mime = next((m for sig, m in PROOF.items() if raw.startswith(sig)), None)
    if not mime:
        raise DeskError("Add the receipt as a PDF, PNG or JPEG.")
    return save(ctx, name, mime, raw)


def read(ctx: Ctx, file_id: UUID) -> tuple[dict, bytes]:
    f = ctx.get("The file", "SELECT * FROM files WHERE id=%s", file_id)
    try:
        raw = (settings().data_dir / f["path"]).read_bytes()
    except FileNotFoundError:
        raise NotFound("The saved file") from None
    if sha256(raw) != f["sha256"]:
        raise DeskError("This file was changed after it was saved, so it is not served.")
    return f, raw
