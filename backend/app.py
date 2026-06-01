"""
Stage 5: FastAPI application — all endpoints, CORS, WebSocket, health check.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.config import settings
from backend.database import (
    AsyncSessionLocal,
    create_ticket,
    get_audit_logs,
    get_ticket_by_id,
    init_db,
    list_tickets,
    log_event,
    update_ticket,
)
from backend.graph import process_ticket
from backend.knowledge_base import seed_knowledge_base
from backend.models import TicketStatus

# ---------------------------------------------------------------------------
# WebSocket connection manager
# ---------------------------------------------------------------------------

class ConnectionManager:
    def __init__(self):
        self._connections: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._connections.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self._connections:
            self._connections.remove(ws)

    async def broadcast(self, payload: dict):
        dead = []
        for ws in self._connections:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


ws_manager = ConnectionManager()

# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    seed_knowledge_base()
    yield


app = FastAPI(title="CS Automation API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend static files
import os
_frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(_frontend_dir):
    app.mount("/static", StaticFiles(directory=_frontend_dir), name="static")

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: str | None = Depends(_api_key_header)):
    if key != settings.api_key:
        raise HTTPException(status_code=403, detail="Invalid or missing API key")
    return key


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class IngestRequest(BaseModel):
    message: str
    source: str = "email"
    customer_id: int | None = None


class EditRequest(BaseModel):
    draft: str


class RejectRequest(BaseModel):
    message: str


class TicketOut(BaseModel):
    id: int
    message: str
    source: str
    status: str
    priority: str | None
    confidence_score: float | None
    draft_response: str | None
    customer_id: int | None
    created_at: str
    updated_at: str
    customer_name: str | None = None
    customer_email: str | None = None
    customer_tier: str | None = None


class AuditLogOut(BaseModel):
    id: int
    ticket_id: int
    event_type: str
    actor: str
    payload: dict | None
    created_at: str


def _ev(val) -> str | None:
    """Return enum .value, falling back to str for plain strings."""
    if val is None:
        return None
    return val.value if hasattr(val, "value") else str(val)


def _ticket_out(t: Any) -> TicketOut:
    c = t.customer
    return TicketOut(
        id=t.id,
        message=t.message,
        source=_ev(t.source),
        status=_ev(t.status),
        priority=_ev(t.priority),
        confidence_score=t.confidence_score,
        draft_response=t.draft_response,
        customer_id=t.customer_id,
        created_at=t.created_at.isoformat(),
        updated_at=t.updated_at.isoformat(),
        customer_name=c.name if c else None,
        customer_email=c.email if c else None,
        customer_tier=str(c.loyalty_tier).replace("LoyaltyTier.", "") if c else None,
    )


def _log_out(l: Any) -> AuditLogOut:
    return AuditLogOut(
        id=l.id,
        ticket_id=l.ticket_id,
        event_type=l.event_type,
        actor=l.actor,
        payload=l.payload,
        created_at=l.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Background pipeline runner
# ---------------------------------------------------------------------------

async def _run_pipeline(ticket_id: int, message: str, source: str, customer_id: int | None):
    try:
        state = await process_ticket(ticket_id, message, source, customer_id)
        await ws_manager.broadcast({
            "type": "ticket_updated",
            "ticket_id": ticket_id,
            "route": state.route,
            "priority": state.classification.priority if state.classification else None,
            "confidence": state.draft_confidence,
        })
    except Exception as exc:
        async with AsyncSessionLocal() as session:
            await log_event(
                session,
                ticket_id=ticket_id,
                event_type="pipeline_error",
                actor="system",
                payload={"error": str(exc)},
            )
            await update_ticket(session, ticket_id=ticket_id, status=TicketStatus.PENDING_REVIEW)
        await ws_manager.broadcast({
            "type": "ticket_updated",
            "ticket_id": ticket_id,
            "route": "hitl",
            "error": str(exc),
        })


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.post("/api/tickets", response_model=TicketOut)
async def ingest_ticket(body: IngestRequest, background_tasks: BackgroundTasks):
    if not body.message.strip():
        raise HTTPException(status_code=422, detail="Message cannot be empty")

    async with AsyncSessionLocal() as session:
        ticket = await create_ticket(
            session,
            message=body.message,
            source=body.source,
            customer_id=body.customer_id,
        )
        await log_event(
            session,
            ticket_id=ticket.id,
            event_type="ticket_ingested",
            actor="system",
            payload={"source": body.source, "customer_id": body.customer_id},
        )
        ticket_id = ticket.id
        # Re-fetch with eagerly-loaded relationships to avoid lazy-load outside session
        ticket = await get_ticket_by_id(session, ticket_id)
        ticket_data = _ticket_out(ticket)

    background_tasks.add_task(
        _run_pipeline,
        ticket_id,
        body.message,
        body.source,
        body.customer_id,
    )

    await ws_manager.broadcast({"type": "ticket_created", "ticket_id": ticket_id})
    return ticket_data


@app.get("/api/tickets", response_model=list[TicketOut])
async def get_tickets(
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    async with AsyncSessionLocal() as session:
        tickets = await list_tickets(session, status=status, limit=limit, offset=offset)
    return [_ticket_out(t) for t in tickets]


@app.get("/api/tickets/{ticket_id}", response_model=TicketOut)
async def get_ticket(ticket_id: int):
    async with AsyncSessionLocal() as session:
        ticket = await get_ticket_by_id(session, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return _ticket_out(ticket)


@app.delete("/api/tickets/{ticket_id}")
async def cancel_ticket(ticket_id: int, _: str = Depends(require_api_key)):
    async with AsyncSessionLocal() as session:
        ticket = await get_ticket_by_id(session, ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail="Ticket not found")
        await update_ticket(session, ticket_id=ticket_id, status=TicketStatus.CANCELLED)
        await log_event(
            session, ticket_id=ticket_id, event_type="ticket_cancelled", actor="human"
        )
    await ws_manager.broadcast({"type": "ticket_updated", "ticket_id": ticket_id, "route": "cancelled"})
    return {"ok": True}


@app.post("/api/tickets/{ticket_id}/approve", response_model=TicketOut)
async def approve_ticket(ticket_id: int, _: str = Depends(require_api_key)):
    async with AsyncSessionLocal() as session:
        ticket = await get_ticket_by_id(session, ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail="Ticket not found")
        await update_ticket(session, ticket_id=ticket_id, status=TicketStatus.RESOLVED)
        await log_event(
            session,
            ticket_id=ticket_id,
            event_type="email_human_approved",
            actor="human",
            payload={"draft_preview": (ticket.draft_response or "")[:120]},
        )
        updated = await get_ticket_by_id(session, ticket_id)

    await ws_manager.broadcast({"type": "ticket_updated", "ticket_id": ticket_id, "route": "resolved"})
    return _ticket_out(updated)


@app.post("/api/tickets/{ticket_id}/edit", response_model=TicketOut)
async def edit_and_send_ticket(
    ticket_id: int, body: EditRequest, _: str = Depends(require_api_key)
):
    if not body.draft.strip():
        raise HTTPException(status_code=422, detail="Draft cannot be empty")

    async with AsyncSessionLocal() as session:
        ticket = await get_ticket_by_id(session, ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail="Ticket not found")
        await update_ticket(
            session,
            ticket_id=ticket_id,
            draft_response=body.draft,
            status=TicketStatus.RESOLVED,
        )
        await log_event(
            session,
            ticket_id=ticket_id,
            event_type="email_human_edited_sent",
            actor="human",
            payload={"edited_draft_preview": body.draft[:120]},
        )
        updated = await get_ticket_by_id(session, ticket_id)

    await ws_manager.broadcast({"type": "ticket_updated", "ticket_id": ticket_id, "route": "resolved"})
    return _ticket_out(updated)


@app.post("/api/tickets/{ticket_id}/reject", response_model=TicketOut)
async def reject_ticket(
    ticket_id: int, body: RejectRequest, _: str = Depends(require_api_key)
):
    async with AsyncSessionLocal() as session:
        ticket = await get_ticket_by_id(session, ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail="Ticket not found")
        await update_ticket(
            session,
            ticket_id=ticket_id,
            draft_response=body.message,
            status=TicketStatus.RESOLVED,
        )
        await log_event(
            session,
            ticket_id=ticket_id,
            event_type="ticket_rejected_custom_response",
            actor="human",
            payload={"custom_message_preview": body.message[:120]},
        )
        updated = await get_ticket_by_id(session, ticket_id)

    await ws_manager.broadcast({"type": "ticket_updated", "ticket_id": ticket_id, "route": "resolved"})
    return _ticket_out(updated)


@app.get("/api/logs", response_model=list[AuditLogOut])
async def get_logs(
    ticket_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
):
    async with AsyncSessionLocal() as session:
        logs = await get_audit_logs(session, ticket_id=ticket_id, limit=limit, offset=offset)
    return [_log_out(l) for l in logs]


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        while True:
            await ws.receive_text()  # keep-alive; client can send pings
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)


# ---------------------------------------------------------------------------
# Serve frontend index
# ---------------------------------------------------------------------------

@app.get("/")
async def serve_index():
    path = os.path.join(_frontend_dir, "index.html")
    if os.path.exists(path):
        return FileResponse(path)
    return {"message": "CS Automation API running. Frontend not found."}
