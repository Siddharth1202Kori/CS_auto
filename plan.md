# Customer Support Automation - Development Plan

This plan details the step-by-step implementation strategy for the Customer Support Automation System, structured according to the 5-step agent architecture.

---

## The 5-Step System Architecture

```mermaid
graph TD
    %% Step 1: Ingestion Queue
    Step1[Step 1: Ticket Ingestion Script] -->|Fetch Message & Create Ticket| Queue[(Ticket Queue in DB)]
    
    %% Step 2: Triage
    Queue --> Step2[Step 2: Fast Triage Classifier]
    Step2 -->|Low / Medium| Step3[Step 3: Smart Response Drafter]
    Step2 -->|High / Escalated| Step4[Step 4: Human-in-the-Loop Queue]
    
    %% Step 3: Drafting & Confidence Check
    Step3 -->|Confidence >= Threshold| Step5[Step 5: Auto-Send Email API]
    Step3 -->|Confidence < Threshold| Step4
    
    %% Step 4: Human Review Portal
    Step4 -->|Human Edit / Approve| Step5
    
    %% Step 5: Execution & Auditing
    Step5 --> DB[(Audit Logging DB)]
```

---

## Stage 1: Ingestion & Database Setup (Step 1)
*   **Task**: Implement database schema to simulate store order data, customer accounts, ticket status queue, and audit logs. Create script to simulate ticket ingestion.
*   **Tools Required**: Python (3.10+), PostgreSQL (primary) + SQLite (dev fallback), `backend/database.py`.
*   **Improvements Applied**:
    - PostgreSQL over SQLite — avoids write locks under concurrent FastAPI requests
    - `created_at` / `updated_at` timestamps on all tables from start
    - Separate `audit_logs` table — no audit history bloat inside Tickets row
    - `source` field on Tickets (email, chat, API) for future routing logic
*   **Strategy**:
    1. Define schemas in `backend/database.py`:
       - **Customers**: ID, Name, Email, Loyalty Tier (VIP, Standard), `created_at`, `updated_at`.
       - **Orders**: ID, Customer ID (FK), Items (JSON), Price, Purchase Date, Delivery Status, `created_at`, `updated_at`.
       - **Tickets**: ID, Customer ID (FK), Message, Source, Status (`New`, `Pending Review`, `Resolved`), Priority Label, Confidence Score, Draft Response, `created_at`, `updated_at`.
       - **AuditLogs**: ID, Ticket ID (FK), Event Type, Actor (system/human), Payload (JSON), `created_at`.
    2. Write ingestion utility to generate simulated tickets (normal inquiries, late shipping complaints, high-value refund requests, angry VIP emails, fraud/legal escalations).
    3. Expose CRUD helper functions to fetch new tickets from queue.
    4. Use `.env` for DB credentials — no hardcoded secrets.

---

## Stage 2: Triage Classification (Step 2)
*   **Task**: Develop routing logic that classifies ticket priority and routes it accordingly.
*   **Tools Required**: Python, `langgraph`, `llama-3.1-8b-instant` via Groq (via `langchain-groq`). Fast, low-latency model — ideal for triage classification.
*   **Improvements Applied**:
    - Structured JSON output (Pydantic model) from classifier — prevents raw-text parsing failures breaking routing
    - Raw classifier output logged to audit trail even on failure — critical for debugging bad routes
    - 4 priority classes: `Low`, `Medium`, `High`, `Escalated` (legal/fraud cases separate from High)
*   **Strategy**:
    1. Setup `backend/graph.py` with LangGraph state.
    2. Build **Classifier Node**:
       - Prompts fast cheap Groq model (`llama-3.1-8b-instant`) to parse message.
       - Returns Pydantic-validated JSON: `{priority: Low|Medium|High|Escalated, confidence: float, reasoning: str}`.
       - Logs raw output to AuditLogs before any routing decision.
    3. Setup conditional routing edges:
       - `High` / `Escalated` → bypass auto-answer → Step 4 (Human review).
       - `Low` / `Medium` → Step 3 (Response Drafter).

---

## Stage 3: Knowledge Retrieval & Smart Response Drafting (Step 3)
*   **Task**: Implement local RAG knowledge base and configure smarter model to draft personalized responses.
*   **Tools Required**: `llama-3.3-70b-versatile` via Groq (smart drafter), `chromadb` or `faiss` with embeddings, `backend/knowledge_base.py`.
*   **Improvements Applied**:
    - `chromadb` + embeddings over TF-IDF — proper semantic retrieval
    - Customer profile + order data cached in graph state — no redundant DB queries across nodes
    - Confidence score formula defined explicitly: `0.4 * retrieval_match_score + 0.6 * model_self_reported_confidence`
    - Max-token guard on retrieved chunks — prevents context window overflow
*   **Strategy**:
    1. Seed `backend/knowledge_base.py` with mock support docs, shipping terms, return windows, store tone guidelines.
    2. Build **Retriever Node**:
       - Embed ticket content and similarity-search knowledge base (top-k chunks, token-capped).
       - Fetch customer profile + order history once; store in graph state.
    3. Build **Smart Drafter Node**:
       - Feed query + order context + customer tier + retrieved chunks into `llama-3.3-70b-versatile` via Groq.
       - Output draft response + confidence score using defined formula.
       - Confidence < 0.70 → route to Step 4.

---

## Stage 4: Human-in-the-Loop & Low-Confidence Escalation (Step 4)
*   **Task**: Configure LangGraph interrupts to pause processing on `High`/`Escalated` tickets or low-confidence drafts, routing to reviewer queue.
*   **Tools Required**: LangGraph `SqliteSaver` (dev) / `PostgresSaver` (prod) checkpointer, state interrupts, FastAPI, API key auth.
*   **Improvements Applied**:
    - Explicit checkpointer: `SqliteSaver` for dev, `PostgresSaver` for prod — in-memory checkpointer won't survive restarts
    - Timeout on `Pending Review` tickets — auto-escalate or alert after configurable N hours (default 24h)
    - API key auth on all HITL endpoints — minimum security gate
    - `POST /api/tickets/{id}/reject` exposed as explicit separate endpoint
*   **Strategy**:
    1. Define interrupt condition in graph before send/execute stage.
    2. Trigger interrupt if priority is `High`/`Escalated` OR draft confidence < 0.70.
    3. Persist serialized graph state via checkpointer; set ticket status to `Pending Review`.
    4. Background job checks `Pending Review` tickets older than N hours; auto-escalates.
    5. FastAPI endpoints (all require `X-API-Key` header):
       - `POST /api/tickets/{id}/approve` — submit draft as-is, resume thread.
       - `POST /api/tickets/{id}/edit` — modify draft text, resume thread.
       - `POST /api/tickets/{id}/reject` — write custom message or mark resolved.

---

## Stage 5: Execution, Web API, and Auditing Dashboard (Step 5)
*   **Task**: Build web application with FastAPI serving endpoints to run agent, update tickets, and load glassmorphic dashboard showcasing pipeline.
*   **Tools Required**: `fastapi`, `uvicorn`, WebSocket/SSE, HTML5, CSS3, ES6 JavaScript.
*   **Improvements Applied**:
    - WebSocket or SSE for live LangGraph execution map — polling is fragile and laggy
    - `DELETE /api/tickets/{id}` — cancel erroneously ingested tickets
    - Pagination on `GET /api/logs` (`?limit=&offset=`) — prevents slow queries at scale
    - CORS config in `app.py` — required for browser frontend to call backend
    - `/health` endpoint — needed for deployment and monitoring
    - `.env` for all secrets (Groq API key, DB URL, API key) — no hardcoding
*   **Strategy**:
    1. Create `backend/app.py` with:
       - `GET /health`: Health check.
       - `POST /api/tickets`: Ingest customer message.
       - `GET /api/tickets`: List tickets in queue.
       - `DELETE /api/tickets/{id}`: Cancel/remove ticket.
       - `POST /api/tickets/{id}/approve`: Approve and complete HITL thread.
       - `POST /api/tickets/{id}/edit`: Edit draft and resume thread.
       - `POST /api/tickets/{id}/reject`: Reject with custom message.
       - `GET /api/logs?limit=50&offset=0`: Paginated audit logs with priority metrics and resolution times.
       - WebSocket `WS /ws/tickets/{id}`: Live LangGraph execution state stream.
    2. CORS middleware configured for frontend origin.
    3. Create `frontend/`:
       - `index.html`: Responsive panel workspace (Sidebar: ticket list; Center: live LangGraph execution map via WS; Right: HITL editor & state console).
       - `style.css`: Modern glassmorphic dark theme, CSS transitions, colored node states (blue = running, green = auto-sent, yellow = awaiting review, red = escalated).
       - `app.js`: WebSocket-driven live updates + REST calls for actions.

---

## Cross-Cutting Concerns (All Stages)

- **Secrets**: `.env` file + `python-dotenv` for all API keys, DB URLs, thresholds. Never hardcoded.
- **Error Handling**: Groq API failures mid-graph → catch, log to AuditLogs, route to HITL. No silent failures.
- **Testing**: Unit tests for classifier routing logic, CRUD helpers, confidence score formula. Integration test for full pipeline on simulated tickets.
- **Containerization**: `Dockerfile` + `docker-compose.yml` (app + PostgreSQL) for reproducible deployment.
- **Deployment**: `/health` endpoint required. Environment-aware DB selection (SQLite dev, PostgreSQL prod).
