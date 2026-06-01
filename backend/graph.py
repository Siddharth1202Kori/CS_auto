"""
Full LangGraph pipeline: Classifier → Retriever → Drafter → (HITL | Auto-Send)

Stage 2: Classifier (llama-3.1-8b-instant)
Stage 3: Retriever (ChromaDB + DB) + Drafter (llama-3.3-70b-versatile)
Stage 4: HITL node (sets PENDING_REVIEW, stores draft)
Stage 5: Auto-send node (simulates email dispatch, marks RESOLVED)
"""

import json
import re

from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph

from backend.config import settings
from backend.database import AsyncSessionLocal, get_customer_by_id, log_event, update_ticket
from backend.knowledge_base import query_knowledge_base
from backend.models import TicketPriority, TicketStatus
from backend.schemas import ClassificationResult, TicketState

# ---------------------------------------------------------------------------
# LLM clients
# ---------------------------------------------------------------------------

_classifier_llm = ChatGroq(
    model="llama-3.1-8b-instant",
    api_key=settings.groq_api_key,
    temperature=0.0,
    max_tokens=256,
)

_drafter_llm = ChatGroq(
    model="llama-3.3-70b-versatile",
    api_key=settings.groq_api_key,
    temperature=0.3,
    max_tokens=512,
)

# ---------------------------------------------------------------------------
# Prompts & helpers
# ---------------------------------------------------------------------------

_VALID_PRIORITIES = {p.value for p in TicketPriority}

_CLASSIFIER_PROMPT = """\
You are a customer support triage classifier. Analyze the ticket message below and return ONLY a JSON object — no markdown, no explanation, no extra text.

Priority definitions:
- Low: General questions, FAQs, how-to inquiries, policy questions.
- Medium: Shipping delays, order status requests, change/cancel requests, minor complaints.
- High: Damaged/missing items, refund demands, angry paying customers, VIP complaints.
- Escalated: Fraud indicators, unauthorized charges, legal threats, security/account compromise.

JSON schema to return:
{{
  "priority": "<Low|Medium|High|Escalated>",
  "confidence": <float 0.0-1.0>,
  "reasoning": "<one sentence>"
}}

Ticket message:
{message}"""

_DRAFTER_PROMPT = """\
You are a professional customer support agent. Draft a response to the customer ticket below.

Customer Information:
{customer_info}

Recent Orders:
{order_info}

Relevant Support Documentation:
{knowledge_chunks}

Customer Message:
{message}

Instructions:
- Address the customer by name if known, otherwise use "Valued Customer"
- Be professional, empathetic, and solution-focused
- Reference their specific order details where relevant
- VIP customers: acknowledge their status and prioritize urgency
- Provide concrete next steps or resolution where possible
- Keep response under 200 words

Return ONLY a JSON object — no markdown, no extra text:
{{
  "draft": "<full response text>",
  "model_confidence": <float 0.0-1.0, your confidence this fully resolves the issue>,
  "key_actions": ["<action1>", "<action2>"]
}}"""


def _parse_json_block(raw: str) -> dict:
    text = re.sub(r"```(?:json)?|```", "", raw).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError(f"No JSON found in: {raw!r}")
    return json.loads(match.group())


def _parse_classification(raw: str) -> ClassificationResult:
    data = _parse_json_block(raw)
    priority = data.get("priority", "").strip()
    if priority not in _VALID_PRIORITIES:
        raise ValueError(f"Invalid priority '{priority}'")
    return ClassificationResult(
        priority=priority,
        confidence=float(data.get("confidence", 0.5)),
        reasoning=str(data.get("reasoning", "")),
        raw_output=raw,
    )


def _fmt_customer(profile: dict | None) -> str:
    if not profile:
        return "Unknown customer (no account found)."
    return (
        f"Name: {profile.get('name', 'Unknown')}\n"
        f"Email: {profile.get('email', 'Unknown')}\n"
        f"Tier: {profile.get('loyalty_tier', 'Standard')}"
    )


def _fmt_orders(orders: list[dict] | None) -> str:
    if not orders:
        return "No orders on record."
    lines = []
    for o in orders[:3]:
        items = ", ".join(
            f"{i.get('name', '?')} x{i.get('qty', 1)}" for i in (o.get("items") or [])
        )
        lines.append(
            f"Order #{o['id']} | {o.get('delivery_status', '?')} | "
            f"${o.get('total_price', 0):.2f} | Items: {items}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Node: Classifier
# ---------------------------------------------------------------------------

async def classifier_node(state: TicketState) -> dict:
    prompt = _CLASSIFIER_PROMPT.format(message=state.message)
    raw_output = ""

    try:
        response = await _classifier_llm.ainvoke(prompt)
        raw_output = response.content.strip()
        classification = _parse_classification(raw_output)
    except Exception as exc:
        async with AsyncSessionLocal() as session:
            await log_event(
                session,
                ticket_id=state.ticket_id,
                event_type="classifier_error",
                actor="system",
                payload={"error": str(exc), "raw_output": raw_output},
            )
        return {
            "classification": ClassificationResult(
                priority="Escalated",
                confidence=0.0,
                reasoning="Classifier failed — safe fallback to Escalated.",
                raw_output=raw_output,
            ),
            "error": str(exc),
        }

    async with AsyncSessionLocal() as session:
        await log_event(
            session,
            ticket_id=state.ticket_id,
            event_type="classifier_result",
            actor="system",
            payload={
                "priority": classification.priority,
                "confidence": classification.confidence,
                "reasoning": classification.reasoning,
                "raw_output": raw_output,
            },
        )
        await update_ticket(
            session,
            ticket_id=state.ticket_id,
            priority=classification.priority,
            confidence_score=classification.confidence,
        )

    return {"classification": classification}


# ---------------------------------------------------------------------------
# Node: Retriever
# ---------------------------------------------------------------------------

async def retriever_node(state: TicketState) -> dict:
    # Query knowledge base (sync chromadb call — runs in executor)
    import asyncio
    chunks, retrieval_score = await asyncio.get_event_loop().run_in_executor(
        None, query_knowledge_base, state.message, 3
    )

    # Fetch customer profile + order history once, cache in state
    customer_profile = None
    order_history = []

    if state.customer_id:
        async with AsyncSessionLocal() as session:
            customer = await get_customer_by_id(session, state.customer_id)
            if customer:
                customer_profile = {
                    "id": customer.id,
                    "name": customer.name,
                    "email": customer.email,
                    "loyalty_tier": customer.loyalty_tier,
                }
                order_history = [
                    {
                        "id": o.id,
                        "items": o.items,
                        "total_price": o.total_price,
                        "delivery_status": o.delivery_status,
                        "tracking_number": o.tracking_number,
                        "purchase_date": str(o.purchase_date),
                    }
                    for o in (customer.orders or [])
                ]

    async with AsyncSessionLocal() as session:
        await log_event(
            session,
            ticket_id=state.ticket_id,
            event_type="retrieval_complete",
            actor="system",
            payload={
                "retrieval_score": retrieval_score,
                "num_chunks": len(chunks),
                "has_customer": customer_profile is not None,
                "num_orders": len(order_history),
            },
        )

    return {
        "retrieved_chunks": chunks,
        "customer_profile": customer_profile,
        "order_history": order_history,
        # Stash retrieval score temporarily in error field (repurposed for scoring)
        # Actually use a cleaner approach — store in classification extra or as separate field
        # We pass it via a temporary key using draft_confidence for the retrieval score
        # The drafter will overwrite with the final blended score
        "draft_confidence": retrieval_score,  # temporary; drafter overwrites
    }


# ---------------------------------------------------------------------------
# Node: Drafter
# ---------------------------------------------------------------------------

async def drafter_node(state: TicketState) -> dict:
    retrieval_score = state.draft_confidence or 0.5  # set by retriever

    customer_info = _fmt_customer(state.customer_profile)
    order_info = _fmt_orders(state.order_history)
    chunks_text = "\n\n".join(state.retrieved_chunks or ["No relevant documentation found."])

    prompt = _DRAFTER_PROMPT.format(
        customer_info=customer_info,
        order_info=order_info,
        knowledge_chunks=chunks_text,
        message=state.message,
    )

    raw_output = ""
    try:
        response = await _drafter_llm.ainvoke(prompt)
        raw_output = response.content.strip()
        data = _parse_json_block(raw_output)
        draft = str(data.get("draft", "")).strip()
        model_confidence = float(data.get("model_confidence", 0.5))
    except Exception as exc:
        async with AsyncSessionLocal() as session:
            await log_event(
                session,
                ticket_id=state.ticket_id,
                event_type="drafter_error",
                actor="system",
                payload={"error": str(exc), "raw_output": raw_output},
            )
        # Fallback draft + route to HITL
        draft = ""
        model_confidence = 0.0

    # Confidence formula: 0.4 * retrieval_score + 0.6 * model_confidence
    final_confidence = 0.4 * retrieval_score + 0.6 * model_confidence

    # Routing decision
    priority = state.classification.priority if state.classification else "Escalated"
    if priority in ("High", "Escalated") or final_confidence < settings.confidence_threshold:
        route = "hitl"
    else:
        route = "auto_send"

    async with AsyncSessionLocal() as session:
        await log_event(
            session,
            ticket_id=state.ticket_id,
            event_type="draft_complete",
            actor="system",
            payload={
                "retrieval_score": retrieval_score,
                "model_confidence": model_confidence,
                "final_confidence": final_confidence,
                "route": route,
                "raw_output": raw_output,
            },
        )
        await update_ticket(
            session,
            ticket_id=state.ticket_id,
            draft_response=draft,
            confidence_score=final_confidence,
        )

    return {
        "draft_response": draft,
        "draft_confidence": final_confidence,
        "route": route,
    }


# ---------------------------------------------------------------------------
# Node: HITL
# ---------------------------------------------------------------------------

async def hitl_node(state: TicketState) -> dict:
    async with AsyncSessionLocal() as session:
        await update_ticket(
            session,
            ticket_id=state.ticket_id,
            status=TicketStatus.PENDING_REVIEW,
        )
        await log_event(
            session,
            ticket_id=state.ticket_id,
            event_type="routed_to_hitl",
            actor="system",
            payload={
                "priority": state.classification.priority if state.classification else None,
                "final_confidence": state.draft_confidence,
                "reason": (
                    "high_priority"
                    if state.classification and state.classification.priority in ("High", "Escalated")
                    else "low_confidence"
                ),
            },
        )
    return {}


# ---------------------------------------------------------------------------
# Node: Auto-Send
# ---------------------------------------------------------------------------

async def auto_send_node(state: TicketState) -> dict:
    recipient = (state.customer_profile or {}).get("email", "unknown")

    async with AsyncSessionLocal() as session:
        await update_ticket(
            session,
            ticket_id=state.ticket_id,
            status=TicketStatus.RESOLVED,
        )
        await log_event(
            session,
            ticket_id=state.ticket_id,
            event_type="email_auto_sent",
            actor="system",
            payload={
                "recipient": recipient,
                "confidence": state.draft_confidence,
                "draft_preview": (state.draft_response or "")[:120],
            },
        )
    return {}


# ---------------------------------------------------------------------------
# Routing edge
# ---------------------------------------------------------------------------

def _route_decision(state: TicketState) -> str:
    return state.route or "hitl"


# ---------------------------------------------------------------------------
# Graph assembly
# ---------------------------------------------------------------------------

def build_graph() -> StateGraph:
    builder = StateGraph(TicketState)

    builder.add_node("classifier", classifier_node)
    builder.add_node("retriever", retriever_node)
    builder.add_node("drafter", drafter_node)
    builder.add_node("hitl", hitl_node)
    builder.add_node("auto_send", auto_send_node)

    builder.add_edge(START, "classifier")
    builder.add_edge("classifier", "retriever")
    builder.add_edge("retriever", "drafter")
    builder.add_conditional_edges(
        "drafter",
        _route_decision,
        {"hitl": "hitl", "auto_send": "auto_send"},
    )
    builder.add_edge("hitl", END)
    builder.add_edge("auto_send", END)

    return builder.compile()


ticket_graph = build_graph()


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def process_ticket(
    ticket_id: int,
    message: str,
    source: str,
    customer_id: int | None = None,
) -> TicketState:
    initial = TicketState(
        ticket_id=ticket_id,
        message=message,
        source=source,
        customer_id=customer_id,
    )
    result = await ticket_graph.ainvoke(initial)
    return TicketState(**result)
