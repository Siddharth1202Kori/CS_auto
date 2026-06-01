# AI-Powered Customer Support Automation System (CSauto)

This repository hosts a production-grade prototype for an AI-powered customer support ticket triage, auto-resolution, and escalation engine. Built with **LangGraph** (agentic statechart framework), **FastAPI** (reactive REST API server), and **Groq Cloud** (blazing-fast Llama-3 models), this POC demonstrates how to automate eCommerce/support operations securely while maintaining strict compliance through human supervision.

---

## 1. System Architecture

The automation engine is represented as a statechart where tickets are classified, routed, processed (with context retrieval or database validations), drafted, reviewed by a human (when applicable), and finalized.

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

### The 5-Step Pipeline
1. **Ticket Ingestion & Database Queue**: Incoming customer messages (e.g. emails, chats) are captured, matched to existing customer accounts and orders in the DB, and added to the queue as `New` tickets.
2. **Fast Triage Classifier**: A fast, low-latency LLM (`llama-3.1-8b-instant` via Groq) triages the message, assigning a priority classification (`Low`, `Medium`, `High`, or `Escalated`), a confidence score, and a structural reasoning payload.
3. **Smart Response Drafting & RAG**: `Low` and `Medium` tickets query a local semantic vector space (ChromaDB/scikit-learn index) storing return policies, product FAQs, and troubleshooting guides. A larger LLM (`llama-3.3-70b-versatile` via Groq) generates a personalized response draft incorporating retrieved context, store tone rules, order status, and customer loyalty tier.
4. **Human-in-the-Loop (HITL) Queue**: High-priority, escalated, or low-confidence drafts (confidence < 0.70) trigger a LangGraph interrupt state. The ticket is held in `Pending Review`, preserving the conversation state. Operators can approve, edit, or reject the drafted emails before they go out.
5. **Auto-Send & Audit Logging**: Once cleared (either automatically or by human approval), responses are output via a simulated email API. The entire interaction is logged in an `AuditLogs` table for performance tracking and regulatory compliance.

---

## 2. Tool Selection Reasoning

### Why LangGraph?
* **Deterministic Flow Control**: Unlike open-ended agent frameworks (CrewAI, AutoGen) that can loop indefinitely and incur unpredictable costs, LangGraph models processes as state machines. This guarantees that compliance policies are enforced (e.g. high-value refunds *must* pass human review).
* **Native State Checkpointing**: LangGraph persists agent state at each node execution, which makes human-in-the-loop interrupts simple. If a ticket requires human review, the graph halts and serializes the exact execution scope to the database, resuming seamlessly once a reviewer takes action.

### Why Groq Llama-3?
* **Blazing Fast Triage**: Customer support demands low latency. Groq's LPU architecture serves Llama-3 models at over 250 tokens/second, which ensures that triage classification and response drafting complete in under 2 seconds.
* **Low Cost & High Quality**: By pairing `llama-3.1-8b-instant` for cheap triage ($0.05 per 1M tokens) with `llama-3.3-70b-versatile` for high-quality drafting ($0.59 per 1M tokens), we achieve performance close to GPT-4o at a fraction of the operating cost.

---

## 3. Cost & Infrastructure Estimates (Production Scale)

### Scenario Assumptions
* **Daily Ticket Volume**: 10,000 tickets/day.
* **Triage Distribution**: 70% Low/Medium (auto-resolved), 30% High/Escalated (routed to human).
* **Average Message Context**: 1,500 input tokens (including system prompts, past logs, FAQ documents); 300 output tokens.

### Groq Cost Calculation
1. **Triage Classification (100% of tickets - Llama 3.1 8B)**:
   * Input: 10,000 * 1,000 tokens = 10M tokens/day -> $0.05 * 10 = $0.50
   * Output: 10,000 * 100 tokens = 1M tokens/day -> $0.08 * 1 = $0.08
   * *Subtotal*: **$0.58 / day**
2. **Response Drafting (70% auto-drafted - Llama 3.3 70B)**:
   * Input: 7,000 * 2,000 tokens = 14M tokens/day -> $0.59 * 14 = $8.26
   * Output: 7,000 * 300 tokens = 2.1M tokens/day -> $0.79 * 2.1 = $1.66
   * *Subtotal*: **$9.92 / day**
3. **Total LLM cost**: **$10.50 / day** (approx. **$315 / month**).

### Hosting & Cloud Infrastructure
To deploy this system to handle 10,000 tickets daily:
* **Application Servers (FastAPI)**: 2x AWS ECS Fargate instances (1 vCPU, 2GB RAM) behind an Application Load Balancer -> **$60 / month**.
* **Database (PostgreSQL)**: AWS RDS PostgreSQL db.t4g.medium (2 vCPUs, 4GB RAM) with Multi-AZ -> **$70 / month**.
* **RAG / Vector DB (ChromaDB/Qdrant)**: Serverless cloud vector database -> **$20 / month**.
* **Total Infrastructure Cost**: **~$150 / month**.
* **Combined Total Cost**: **~$465 / month** (or less than $0.05 per ticket processed).

---

## 4. Risks & Mitigations

| Risk | Impact | Mitigation Strategy |
| :--- | :--- | :--- |
| **Model Hallucinations** | High: AI could agree to illegal refunds or make incorrect product promises. | strict system prompts, semantic FAQ context boundary, and a **confidence threshold** (<0.70) routing to HITL review. |
| **API Rate Limits / Downtime** | Medium: Groq API limits reached during spike times. | Local caching, request queuing, and failover API endpoints (e.g. fallback to local LLMs or Gemini). |
| **Escalation Traps** | Low: AI looping continuously on angry customers. | Hard token counter limits, ticket lockouts, and routing ticket state directly to Human Review after 3 sequential messages. |

---

## 5. Production Scalability Path

To scale this POC to millions of monthly support tickets:
1. **Distributed Task Queue**: Move from in-memory processing to a distributed task framework (e.g., **Celery** or **BullMQ** with **Redis**) to handle spikes.
2. **Production Checkpointer**: Migrate from SQLite checkpointer to a Postgres-backed checkpointer (`PostgresSaver`) to handle concurrent state saves safely.
3. **Vector Cache Layer**: Implement semantic caching (Redis) for identical queries to resolve common FAQs in milliseconds without calling LLMs.
4. **Human Dashboard Integration**: Integrate the HITL queue directly into existing helpdesks (Zendesk / Zendesk Apps, Shopify Admin Panel, or Slack webhooks).

---

## 6. Installation & Running Locally

### Prerequisites
* Python 3.10 or 3.11
* A Groq API Key

### Installation Steps

1. **Clone the repository**:
   ```bash
   git clone https://github.com/Siddharth1202Kori/CS_auto.git
   cd CS_auto
   ```

2. **Set up a Virtual Environment**:
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure Environment Variables**:
   Create a `.env` file in the root directory (you can copy `.env.example`):
   ```env
   DATABASE_URL=sqlite+aiosqlite:///./csauto.db
   GROQ_API_KEY=your_groq_api_key_here
   API_KEY=dev-secret-key
   CONFIDENCE_THRESHOLD=0.70
   HITL_TIMEOUT_HOURS=24
   ```

5. **Initialize and Seed the Database**:
   ```bash
   python -m backend.seed
   ```

6. **Run the Application**:
   Start the FastAPI server:
   ```bash
   python -m uvicorn backend.app:app --reload
   ```
   Or run the convenience script:
   ```bash
   python run.py
   ```

7. **Access the Portal**:
   Open your browser and navigate to `http://127.0.0.1:8000` to view the Customer Support Automation Portal.
