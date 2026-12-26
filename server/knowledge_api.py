"""Phase 15 — Advanced Knowledge Base, Processing, Versioning, Aliases, Quality & FTS/Keyword RAG APIs."""

from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.orm import Session

from server.employee_models import Employee, EmployeeKnowledge, KnowledgeSource
from server.identity import DB, protect_write
from server.knowledge_engine import (
    ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES, SUPPORTED_TYPES,
    analyze_quality, chunk_sections, detect_language, extract_document, sha256_bytes,
)
from server.models import BranchGrant
from server.workspaces import Access, Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/knowledge", dependencies=[Depends(protect_write)])


def _pgvector_available(db: Session) -> bool:
    try:
        return bool(db.scalar(text("SELECT exists(SELECT 1 FROM pg_extension WHERE extname='vector')")))
    except Exception:
        return False


def _log(db: Session, wid: UUID, source_id: UUID, version: int, stage: str, status: str,
         message: str, actor_id: UUID | None):
    db.execute(text("""
        INSERT INTO ai_knowledge_processing_log(workspace_id, id, source_id, version, stage, status, message, actor_id)
        VALUES (:w, :i, :s, :v, :st, :stat, :m, :a)
    """), {"w": wid, "i": uuid4(), "s": source_id, "v": version,
           "st": stage, "stat": status, "m": message[:1000], "a": actor_id})


def _branch_filter(access: Access, column):
    if access.membership.role in {"Owner", "Admin"}:
        return None
    allowed = select(BranchGrant.branch_id).where(
        BranchGrant.workspace_id == access.workspace.id,
        BranchGrant.user_id == access.membership.user_id,
    )
    return or_(column.is_(None), column.in_(allowed))


def _index_chunks(db: Session, wid: UUID, source_id: UUID, version: int, chunks: list[dict], status: str):
    db.execute(text("""
        DELETE FROM ai_knowledge_chunks
        WHERE workspace_id=:w AND source_id=:s AND version=:v
    """), {"w": wid, "s": source_id, "v": version})
    for ch in chunks:
        db.execute(text("""
            INSERT INTO ai_knowledge_chunks(
                workspace_id, id, source_id, version, chunk_index, filename,
                page_number, section_heading, sheet_name, language, text, checksum, status
            ) VALUES (:w, :i, :s, :v, :idx, :fn, :pg, :sh, :sn, :lang, :tx, :cs, :st)
        """), {
            "w": wid, "i": uuid4(), "s": source_id, "v": version,
            "idx": ch["chunk_index"], "fn": ch["filename"], "pg": ch["page_number"],
            "sh": ch["section_heading"], "sn": ch["sheet_name"], "lang": ch["language"],
            "tx": ch["text"], "cs": ch["checksum"], "st": status,
        })


class UploadInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    source_type: str = Field(default="text", max_length=32)
    filename: str = Field(default="", max_length=255)
    content_type: str = Field(default="text/plain", max_length=120)
    content: str = Field(default="", max_length=MAX_UPLOAD_BYTES)
    content_base64: str = Field(default="", max_length=int(MAX_UPLOAD_BYTES * 1.4))
    description: str = Field(default="", max_length=1000)
    branch_id: UUID | None = None
    expires_at: datetime | None = None
    publish: StrictBool = True


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=1000)
    employee_id: UUID | None = None
    branch_id: UUID | None = None
    limit: int = Field(default=8, ge=1, le=30)


class AliasInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    canonical_term: str = Field(min_length=1, max_length=150)
    alias_term: str = Field(min_length=1, max_length=150)
    language: Literal["te", "hi", "ta", "en"] = "en"


class StatusToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


@router.get("/sources")
def list_sources(access: Authorized, db: DB, status: str = "", archived: bool = False, branch_id: UUID | None = None):
    access.require("agents.manage")
    wid = access.workspace.id
    conds = ["workspace_id = :w", "archived = :arch"]
    params: dict = {"w": wid, "arch": archived}
    if status:
        conds.append("status = :st")
        params["st"] = status
    if branch_id:
        read_branch(db, access, branch_id)
        conds.append("(branch_id IS NULL OR branch_id = :b)")
        params["b"] = branch_id
    elif access.membership.role not in {"Owner", "Admin"}:
        conds.append("(branch_id IS NULL OR branch_id IN (SELECT branch_id FROM branch_grants WHERE workspace_id=:w AND user_id=:u))")
        params["u"] = access.membership.user_id
    sql = f"""
        SELECT id, name, source_type, content_type, filename, status, processing_state,
               enabled, archived, version, published_version, language, checksum,
               file_size_bytes, branch_id, expires_at, error_detail, metadata, updated_at
        FROM ai_knowledge_sources
        WHERE {' AND '.join(conds)}
        ORDER BY updated_at DESC LIMIT 200
    """
    rows = db.execute(text(sql), params).mappings().all()
    items = []
    for r in rows:
        chunk_count = db.scalar(text("""
            SELECT count(*) FROM ai_knowledge_chunks
            WHERE workspace_id=:w AND source_id=:s AND version=:v
        """), {"w": wid, "s": r["id"], "v": r["published_version"] or r["version"]}) or 0
        items.append({
            **dict(r),
            "id": str(r["id"]),
            "branch_id": str(r["branch_id"]) if r["branch_id"] else None,
            "chunk_count": chunk_count,
        })
    return {"items": items, "pgvector_available": _pgvector_available(db), "retrieval_mode": "hybrid_fts_keyword"}


@router.post("/upload", status_code=201)
def upload_source(body: UploadInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    source_type = body.source_type.lower()
    if body.filename:
        ext = Path(body.filename).suffix.lower()
        if ext and ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(422, f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}.")
        if ext in ALLOWED_EXTENSIONS and source_type == "text":
            source_type = ALLOWED_EXTENSIONS[ext][0]
    if source_type not in SUPPORTED_TYPES:
        raise HTTPException(422, f"Unsupported source_type '{source_type}'.")

    raw_bytes: bytes | None = None
    if body.content_base64:
        try:
            raw_bytes = base64.b64decode(body.content_base64, validate=True)
        except Exception:
            raise HTTPException(422, "Invalid base64 upload payload.") from None
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"File exceeds {MAX_UPLOAD_BYTES // (1024*1024)} MB limit.")
    size_bytes = len(raw_bytes) if raw_bytes is not None else len(body.content.encode("utf-8"))
    checksum = sha256_bytes(raw_bytes if raw_bytes is not None else body.content.encode("utf-8"))

    # Detect duplicate source in workspace
    dup = db.execute(text("""
        SELECT id, name FROM ai_knowledge_sources
        WHERE workspace_id=:w AND checksum=:cs AND archived=false LIMIT 1
    """), {"w": wid, "cs": checksum}).mappings().first()

    ext_res = extract_document(source_type, text=body.content, raw_bytes=raw_bytes)
    status = ext_res.status
    meta = {**ext_res.metadata}
    if dup:
        meta["duplicate_of"] = {"id": str(dup["id"]), "name": dup["name"]}
    lang = detect_language(ext_res.full_text or body.content)
    legacy_state = "ready" if status == "READY" else "unsupported"
    enabled = status == "READY" and body.publish

    sid = uuid4()
    db.execute(text("""
        INSERT INTO ai_knowledge_sources(
            workspace_id, id, branch_id, name, source_type, content_type, content,
            version, published_version, processing_state, enabled, created_by,
            owner_id, checksum, language, filename, description, status, error_detail,
            metadata, expires_at, archived, file_size_bytes
        ) VALUES (
            :w, :i, :b, :name, :st, :ct, :content,
            1, :pv, :ps, :en, :u,
            :u, :cs, :lang, :fn, :desc, :status, :err,
            CAST(:meta AS jsonb), :exp, false, :sz
        )
    """), {
        "w": wid, "i": sid, "b": body.branch_id, "name": body.name,
        "st": source_type, "ct": body.content_type, "content": ext_res.full_text,
        "pv": 1 if enabled else None, "ps": legacy_state, "en": enabled,
        "u": access.membership.user_id, "cs": checksum, "lang": lang,
        "fn": body.filename[:255], "desc": body.description, "status": status,
        "err": ext_res.error_detail, "meta": __import__("json").dumps(meta),
        "exp": body.expires_at, "sz": size_bytes,
    })

    db.execute(text("""
        INSERT INTO ai_knowledge_versions(
            workspace_id, id, source_id, version, status, content, checksum, metadata, created_by, published_at
        ) VALUES (:w, :i, :s, 1, :vs, :c, :cs, CAST(:meta AS jsonb), :u, :pa)
    """), {
        "w": wid, "i": uuid4(), "s": sid,
        "vs": "published" if enabled else "draft",
        "c": ext_res.full_text, "cs": checksum, "meta": __import__("json").dumps(meta),
        "u": access.membership.user_id,
        "pa": datetime.now(timezone.utc) if enabled else None,
    })

    chunks = chunk_sections(ext_res.sections, filename=body.filename or body.name) if ext_res.sections else []
    if chunks:
        _index_chunks(db, wid, sid, 1, chunks, status)

    _log(db, wid, sid, 1, "extract_and_index", status,
         ext_res.error_detail or f"Extracted {len(chunks)} chunks ({lang})", access.membership.user_id)
    audit(db, access, "knowledge.uploaded", target_id=sid, branch_id=body.branch_id, role=status)
    return {
        "id": str(sid), "name": body.name, "status": status, "version": 1,
        "chunks": len(chunks), "language": lang, "checksum": checksum,
        "duplicate_of": meta.get("duplicate_of"), "error_detail": ext_res.error_detail,
        "metadata": meta,
    }


@router.get("/sources/{source_id}")
def get_source(source_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    r = db.execute(text("SELECT * FROM ai_knowledge_sources WHERE workspace_id=:w AND id=:s"),
                   {"w": wid, "s": source_id}).mappings().first()
    if not r:
        raise HTTPException(404, "Knowledge source unavailable.")
    if r["branch_id"]:
        read_branch(db, access, r["branch_id"])
    versions = [dict(v, id=str(v["id"]), source_id=str(v["source_id"]), created_by=str(v["created_by"]))
                for v in db.execute(text("""
                    SELECT id, source_id, version, status, checksum, metadata, created_by, published_at, created_at
                    FROM ai_knowledge_versions WHERE workspace_id=:w AND source_id=:s ORDER BY version DESC
                """), {"w": wid, "s": source_id}).mappings().all()]
    chunks = [dict(c, id=str(c["id"])) for c in db.execute(text("""
        SELECT id, chunk_index, filename, page_number, section_heading, sheet_name, language, text, status
        FROM ai_knowledge_chunks WHERE workspace_id=:w AND source_id=:s AND version=:v
        ORDER BY chunk_index LIMIT 50
    """), {"w": wid, "s": source_id, "v": r["published_version"] or r["version"]}).mappings().all()]
    logs = [dict(l, id=str(l["id"])) for l in db.execute(text("""
        SELECT id, version, stage, status, message, occurred_at
        FROM ai_knowledge_processing_log WHERE workspace_id=:w AND source_id=:s
        ORDER BY occurred_at DESC LIMIT 30
    """), {"w": wid, "s": source_id}).mappings().all()]
    return {
        "id": str(r["id"]), "name": r["name"], "source_type": r["source_type"],
        "filename": r["filename"], "status": r["status"], "enabled": r["enabled"],
        "archived": r["archived"], "version": r["version"], "published_version": r["published_version"],
        "language": r["language"], "checksum": r["checksum"], "content": r["content"],
        "error_detail": r["error_detail"], "metadata": r["metadata"],
        "expires_at": r["expires_at"], "branch_id": str(r["branch_id"]) if r["branch_id"] else None,
        "versions": versions, "chunks": chunks, "history": logs,
    }


@router.post("/sources/{source_id}/versions", status_code=201)
def add_version(source_id: UUID, body: UploadInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    src = db.execute(text("SELECT * FROM ai_knowledge_sources WHERE workspace_id=:w AND id=:s FOR UPDATE"),
                     {"w": wid, "s": source_id}).mappings().first()
    if not src:
        raise HTTPException(404, "Knowledge source unavailable.")
    if src["branch_id"]:
        read_branch(db, access, src["branch_id"])
    raw_bytes = base64.b64decode(body.content_base64, validate=True) if body.content_base64 else None
    ext_res = extract_document(src["source_type"], text=body.content, raw_bytes=raw_bytes)
    new_ver = int(src["version"]) + 1
    checksum = sha256_bytes(raw_bytes if raw_bytes is not None else body.content.encode("utf-8"))
    lang = detect_language(ext_res.full_text or body.content)
    vs = "published" if (body.publish and ext_res.status == "READY") else "draft"

    db.execute(text("""
        INSERT INTO ai_knowledge_versions(
            workspace_id, id, source_id, version, status, content, checksum, metadata, created_by, published_at
        ) VALUES (:w, :i, :s, :v, :vs, :c, :cs, CAST(:meta AS jsonb), :u, :pa)
    """), {
        "w": wid, "i": uuid4(), "s": source_id, "v": new_ver, "vs": vs,
        "c": ext_res.full_text, "cs": checksum, "meta": __import__("json").dumps(ext_res.metadata),
        "u": access.membership.user_id,
        "pa": datetime.now(timezone.utc) if vs == "published" else None,
    })
    chunks = chunk_sections(ext_res.sections, filename=src["filename"] or src["name"]) if ext_res.sections else []
    if chunks:
        _index_chunks(db, wid, source_id, new_ver, chunks, ext_res.status)
    if vs == "published":
        db.execute(text("""
            UPDATE ai_knowledge_sources
            SET version=:v, published_version=:v, content=:c, checksum=:cs, language=:lang,
                status=:st, processing_state='ready', enabled=true, error_detail=:err, updated_at=now()
            WHERE workspace_id=:w AND id=:s
        """), {"w": wid, "s": source_id, "v": new_ver, "c": ext_res.full_text, "cs": checksum,
               "lang": lang, "st": ext_res.status, "err": ext_res.error_detail})
    else:
        db.execute(text("""
            UPDATE ai_knowledge_sources SET version=:v, updated_at=now() WHERE workspace_id=:w AND id=:s
        """), {"w": wid, "s": source_id, "v": new_ver})
    _log(db, wid, source_id, new_ver, "new_version", ext_res.status,
         f"Created version {new_ver} ({vs}, {len(chunks)} chunks)", access.membership.user_id)
    return {"source_id": str(source_id), "version": new_ver, "status": vs, "chunks": len(chunks)}


@router.post("/sources/{source_id}/rollback/{version}")
def rollback_version(source_id: UUID, version: int, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    src = db.execute(text("SELECT * FROM ai_knowledge_sources WHERE workspace_id=:w AND id=:s FOR UPDATE"),
                     {"w": wid, "s": source_id}).mappings().first()
    target = db.execute(text("SELECT * FROM ai_knowledge_versions WHERE workspace_id=:w AND source_id=:s AND version=:v"),
                        {"w": wid, "s": source_id, "v": version}).mappings().first()
    if not src or not target:
        raise HTTPException(404, "Knowledge source or version unavailable.")
    if src["branch_id"]:
        read_branch(db, access, src["branch_id"])
    new_ver = int(src["version"]) + 1
    db.execute(text("""
        INSERT INTO ai_knowledge_versions(
            workspace_id, id, source_id, version, status, content, checksum, metadata, created_by, published_at
        ) VALUES (:w, :i, :s, :v, 'published', :c, :cs, CAST(:meta AS jsonb), :u, now())
    """), {
        "w": wid, "i": uuid4(), "s": source_id, "v": new_ver,
        "c": target["content"], "cs": target["checksum"],
        "meta": __import__("json").dumps(target["metadata"] or {}), "u": access.membership.user_id,
    })
    old_chunks = db.execute(text("""
        SELECT chunk_index, filename, page_number, section_heading, sheet_name, language, text, checksum
        FROM ai_knowledge_chunks WHERE workspace_id=:w AND source_id=:s AND version=:v ORDER BY chunk_index
    """), {"w": wid, "s": source_id, "v": version}).mappings().all()
    if old_chunks:
        _index_chunks(db, wid, source_id, new_ver, [dict(c) for c in old_chunks], "READY")
    db.execute(text("""
        UPDATE ai_knowledge_sources
        SET version=:v, published_version=:v, content=:c, checksum=:cs,
            status='READY', processing_state='ready', enabled=true, archived=false, updated_at=now()
        WHERE workspace_id=:w AND id=:s
    """), {"w": wid, "s": source_id, "v": new_ver, "c": target["content"], "cs": target["checksum"]})
    _log(db, wid, source_id, new_ver, "rollback", "READY", f"Rolled back from version {version}", access.membership.user_id)
    return {"source_id": str(source_id), "version": new_ver, "rolled_back_from": version}


@router.patch("/sources/{source_id}/status")
def set_source_status(source_id: UUID, body: StatusToggle, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    src = db.execute(text("SELECT branch_id, processing_state, archived FROM ai_knowledge_sources WHERE workspace_id=:w AND id=:s FOR UPDATE"),
                     {"w": wid, "s": source_id}).mappings().first()
    if not src:
        raise HTTPException(404, "Knowledge source unavailable.")
    if src["branch_id"]:
        read_branch(db, access, src["branch_id"])
    if body.enabled and src["processing_state"] != "ready":
        raise HTTPException(409, "Only processed sources can be enabled.")
    new_status = "READY" if body.enabled else "DISABLED"
    db.execute(text("UPDATE ai_knowledge_sources SET enabled=:e, status=:st, updated_at=now() WHERE workspace_id=:w AND id=:s"),
               {"w": wid, "s": source_id, "e": body.enabled, "st": new_status})
    return {"enabled": body.enabled, "status": new_status}


@router.post("/sources/{source_id}/archive")
def archive_source(source_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    src = db.execute(text("SELECT branch_id, version FROM ai_knowledge_sources WHERE workspace_id=:w AND id=:s FOR UPDATE"),
                     {"w": wid, "s": source_id}).mappings().first()
    if not src:
        raise HTTPException(404, "Knowledge source unavailable.")
    if src["branch_id"]:
        read_branch(db, access, src["branch_id"])
    db.execute(text("UPDATE ai_knowledge_sources SET archived=true, enabled=false, status='ARCHIVED', updated_at=now() WHERE workspace_id=:w AND id=:s"),
               {"w": wid, "s": source_id})
    _log(db, wid, source_id, src["version"], "archive", "ARCHIVED", "Source archived", access.membership.user_id)
    return {"archived": True, "status": "ARCHIVED"}


@router.post("/sources/{source_id}/restore")
def restore_source(source_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    src = db.execute(text("SELECT branch_id, processing_state, version FROM ai_knowledge_sources WHERE workspace_id=:w AND id=:s FOR UPDATE"),
                     {"w": wid, "s": source_id}).mappings().first()
    if not src:
        raise HTTPException(404, "Knowledge source unavailable.")
    if src["branch_id"]:
        read_branch(db, access, src["branch_id"])
    new_status = "READY" if src["processing_state"] == "ready" else "FAILED"
    db.execute(text("UPDATE ai_knowledge_sources SET archived=false, enabled=:e, status=:st, updated_at=now() WHERE workspace_id=:w AND id=:s"),
               {"w": wid, "s": source_id, "e": new_status == "READY", "st": new_status})
    _log(db, wid, source_id, src["version"], "restore", new_status, "Source restored", access.membership.user_id)
    return {"archived": False, "status": new_status}


def retrieve_knowledge(db: Session, access: Access, query: str, *,
                       employee_id: UUID | None = None, branch_id: UUID | None = None,
                       limit: int = 8) -> dict:
    """Tenant-, branch-, employee-, and expiry-scoped hybrid PostgreSQL FTS + keyword + alias retrieval."""
    wid = access.workspace.id
    # Expand query terms using workspace aliases
    aliases = db.execute(text("""
        SELECT canonical_term, alias_term FROM ai_knowledge_aliases WHERE workspace_id=:w
    """), {"w": wid}).all()
    expanded_terms = {t.casefold() for t in re.findall(r"[\w\u0900-\u0DFF]{2,}", query)}
    q_low = query.casefold()
    for canon, alias in aliases:
        if alias.casefold() in q_low or canon.casefold() in q_low:
            expanded_terms.update(t.casefold() for t in re.findall(r"[\w\u0900-\u0DFF]{2,}", f"{canon} {alias}"))

    conds = [
        "s.workspace_id = :w",
        "s.archived = false",
        "s.enabled = true",
        "s.status = 'READY'",
        "(s.expires_at IS NULL OR s.expires_at > now())",
        "c.version = coalesce(s.published_version, s.version)",
    ]
    params: dict = {"w": wid, "q": query, "lim": limit * 3}
    if branch_id:
        conds.append("(s.branch_id IS NULL OR s.branch_id = :b)")
        params["b"] = branch_id
    elif access.membership.role not in {"Owner", "Admin"}:
        conds.append("(s.branch_id IS NULL OR s.branch_id IN (SELECT branch_id FROM branch_grants WHERE workspace_id=:w AND user_id=:u))")
        params["u"] = access.membership.user_id
    if employee_id:
        conds.append("EXISTS (SELECT 1 FROM ai_employee_knowledge ek WHERE ek.workspace_id=s.workspace_id AND ek.source_id=s.id AND ek.employee_id=:emp)")
        params["emp"] = employee_id

    rows = db.execute(text(f"""
        SELECT c.id, c.source_id, s.name AS source_name, c.version, c.filename,
               c.page_number, c.section_heading, c.sheet_name, c.language, c.text, c.checksum,
               ts_rank(c.tsv, plainto_tsquery('simple', :q)) AS fts_score
        FROM ai_knowledge_chunks c
        JOIN ai_knowledge_sources s ON s.workspace_id = c.workspace_id AND s.id = c.source_id
        WHERE {' AND '.join(conds)}
        LIMIT :lim
    """), params).mappings().all()

    scored = []
    seen_text_cs: set[str] = set()
    for r in rows:
        if r["checksum"] in seen_text_cs:
            continue
        text_low = r["text"].casefold()
        heading_low = (r["section_heading"] or "").casefold()
        kw_hits = sum(1 for t in expanded_terms if t in text_low or t in heading_low)
        fts = float(r["fts_score"] or 0.0)
        score = round(fts * 2.0 + kw_hits, 4)
        if score <= 0:
            continue
        seen_text_cs.add(r["checksum"])
        scored.append({
            "chunk_id": str(r["id"]), "source_id": str(r["source_id"]),
            "source_name": r["source_name"], "version": r["version"],
            "filename": r["filename"], "page_number": r["page_number"],
            "section_heading": r["section_heading"], "sheet_name": r["sheet_name"],
            "language": r["language"], "excerpt": r["text"][:600], "score": score,
        })
    scored.sort(key=lambda x: (-x["score"], x["source_name"]))
    return {
        "retrieval_mode": "hybrid_fts_keyword",
        "semantic_vector_active": False,
        "pgvector_available": _pgvector_available(db),
        "expanded_terms": sorted(expanded_terms),
        "results": scored[:limit],
        "missing_answer": len(scored) == 0,
    }


@router.post("/search")
def search_knowledge(body: SearchInput, access: Authorized, db: DB):
    access.require("agents.manage")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    return retrieve_knowledge(db, access, body.query, employee_id=body.employee_id,
                              branch_id=body.branch_id, limit=body.limit)


@router.get("/aliases")
def list_aliases(access: Authorized, db: DB):
    access.require("agents.manage")
    rows = db.execute(text("SELECT id, canonical_term, alias_term, language FROM ai_knowledge_aliases WHERE workspace_id=:w ORDER BY canonical_term"),
                      {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/aliases", status_code=201)
def add_alias(body: AliasInput, access: Authorized, db: DB):
    access.require("agents.manage")
    aid = uuid4()
    db.execute(text("""
        INSERT INTO ai_knowledge_aliases(workspace_id, id, canonical_term, alias_term, language)
        VALUES (:w, :i, :c, :a, :l)
        ON CONFLICT (workspace_id, canonical_term, alias_term) DO NOTHING
    """), {"w": access.workspace.id, "i": aid, "c": body.canonical_term, "a": body.alias_term, "l": body.language})
    return {"id": str(aid), "canonical_term": body.canonical_term, "alias_term": body.alias_term}


@router.get("/quality")
def quality_report(access: Authorized, db: DB):
    access.require("agents.manage")
    now = datetime.now(timezone.utc)
    rows = db.execute(text("""
        SELECT id, name, content, checksum, status, expires_at
        FROM ai_knowledge_sources WHERE workspace_id=:w AND archived=false
    """), {"w": access.workspace.id}).mappings().all()
    sources = [
        {"id": str(r["id"]), "name": r["name"], "content": r["content"] or "",
         "checksum": r["checksum"], "status": r["status"],
         "expired": bool(r["expires_at"] and r["expires_at"] <= now)}
        for r in rows
    ]
    return analyze_quality(sources)


@router.get("/history")
def processing_history(access: Authorized, db: DB, limit: int = Query(50, ge=1, le=200)):
    access.require("agents.manage")
    rows = db.execute(text("""
        SELECT l.id, l.source_id, s.name AS source_name, l.version, l.stage, l.status, l.message, l.occurred_at
        FROM ai_knowledge_processing_log l
        JOIN ai_knowledge_sources s ON s.workspace_id=l.workspace_id AND s.id=l.source_id
        WHERE l.workspace_id=:w ORDER BY l.occurred_at DESC LIMIT :lim
    """), {"w": access.workspace.id, "lim": limit}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), source_id=str(r["source_id"])) for r in rows]}
