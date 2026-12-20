# HR & IT Helpdesk Agent

**A Secure, Voice-Enabled Employee Support System Using RAG, MCP, LangGraph, PostgreSQL RLS, Real Sentence-Gated LLM Streaming, and monday.com Integration.**

Built directly from [hr-it-helpdesk-architecture.md](files/hr-it-helpdesk-architecture.md) and [helpdesk-architecture-diagram.html](files/helpdesk-architecture-diagram.html), using Docker for models (Ollama), relational DB (PostgreSQL 16), vector DB (Qdrant), isolated MCP server, FastAPI + LangGraph backend, and Streamlit UI.

---

## Architecture Overview

A **modular monolith** (`backend`: FastAPI + LangGraph) plus **two security-isolated services**:
- **`mcp-server`**: holds the **only** read-only employee-data DB credential (`helpdesk_mcp_ro`) and exposes 6 identity-bound tools over MCP Streamable HTTP.
- **`postgres`**: PostgreSQL 16 with safe views (`v_my_*`), Row-Level Security (RLS), and strict role separation between `helpdesk_mcp_ro` (views only, zero base-table access) and `helpdesk_app`.

```text
Browser
  └── Streamlit UI (:8501)  [public net; JWT stays server-side]
        └── FastAPI Backend (:8001 -> :8000)  [public + internal nets]
              ├── Input Guards (normalize, injection rules, cross-employee non-oracle)
              ├── LangGraph StateGraph (PostgresSaver checkpoints + interrupt())
              │     ├── RAG Module ───────────► Qdrant (:6333) + Ollama nomic-embed-text
              │     ├── MCP Client (60s JWT) ─► MCP Server (:8100) ─► PostgreSQL (:5432, RLS views)
              │     ├── TicketService ────────► monday.com GraphQL API (direct adapter, idempotent)
              │     └── Generate Node ────────► LLM (Ollama llama3.2 / OpenAI) ─► SentenceOutputGate
              ├── Output Guard (sentence gate, tail hold, Presidio + regex, citation filter, retract)
              └── Voice Module (faster-whisper STT + espeak-ng/ffmpeg TTS, or OpenAI STT/TTS)
```

---

## Key Engineering & Security Decisions

| Decision | Choice | Why |
|---|---|---|
| Orchestration | Single LangGraph `StateGraph` (~15 nodes) | Explicit conditional routing, durable `interrupt()` for ticket confirmation, `AsyncPostgresSaver` checkpoints |
| LLM Chains & Nodes | **LangChain** (`ChatPromptTemplate`, `with_structured_output`, `bind_tools`, `astream`) | Composable LCEL chains inside every LangGraph node; swappable Ollama / OpenAI via `LLMPort` |
| Observability, Eval & Engine | **LangSmith** (`@traceable`, `LANGSMITH_TRACING`, `evaluation/langsmith_eval.py`, `langgraph.json`) | Per-node trace spans with PII-scrubbed metadata, dataset evaluation, LangGraph Studio compatibility |
| LLM & Embeddings | Docker **Ollama** (`llama3.2:latest`, `nomic-embed-text:latest`) behind `LLMPort` / `EmbeddingPort` | Local, reproducible, zero per-call cost; switch to OpenAI via `.env` (`LLM_PROVIDER=openai`) |
| Vector Store | **Qdrant** (Docker) behind `VectorStorePort` | Payload filtering (`status=published`, `audience`, `category`), cached image, persistent volume |
| Employee Data | Isolated **FastMCP** server (streamable HTTP) + PostgreSQL views & RLS | Zero `employee_id` tool parameters; per-turn 60s JWT (`aud=helpdesk-mcp`, `jti` replay cache) |
| Tickets | Direct **monday.com** GraphQL adapter behind `TicketPort` | Narrow attack surface, explicit button confirmation, `UNIQUE(idempotency_key)`, crash-recovery lookup, honest `pending_sync` when unconfigured |
| Streaming | **SSE + sentence-gated output guard** (`stream_mode="custom"`) | Never exposes raw `stream_mode="messages"` tokens; holds lookahead tail for split PII; supports `retract` event; UI shows `✓ Verified` ONLY after `done {validated: true}` |
| Voice | Local offline **faster-whisper** + **espeak-ng/ffmpeg** (switchable to OpenAI Whisper/TTS) | Same guardrails & LangGraph as text; editable transcript; `POST /voice/speak` accepts `message_id` ONLY (never raw text) |
| PII Protection | Microsoft **Presidio** + India recognizers (`IN_PAN`, `IN_AADHAAR`) + regex backstop | Last line of defense; primary protection is view-level data minimization + RLS |

---

## Streaming Safety Trade-off

- **Raw token passthrough (rejected):** lowest latency (~0.5 s), but PII or unsafe text can reach the user before validators run.
- **Full response buffering:** safest, but leaves the UI blank for 3–6+ seconds.
- **Sentence-gated streaming (implemented):** releases validated sentences as soon as a sentence boundary + ~48-char lookahead tail completes. Gives real progressive streaming while catching PII split across token chunks and emitting a `retract` event if a late cross-boundary check fails. Voice TTS always waits for the fully validated response.

---

## Quick Start (Docker Compose)

### 1. Configure Environment
```bash
cp .env.example .env
# Fill in random secrets for POSTGRES_PASSWORD, APP_DB_PASSWORD, MCP_DB_PASSWORD,
# JWT_SECRET, and MCP_IDENTITY_SECRET (two different long secrets).
```

### 2. Start Services
- **Fresh machine (pulls Ollama models automatically):**
  ```bash
  docker compose --profile local-models up -d --build
  ```
- **Machine with an existing Ollama container on port 11434** (default `.env.example` sets `OLLAMA_BASE_URL=http://host.docker.internal:11434`):
  ```bash
  docker compose up -d --build
  ```

### 3. Seed Demo Credentials, Generate Sample PDFs, and Ingest into Qdrant
```bash
docker compose exec backend python scripts/seed.py
docker compose exec backend python scripts/generate_sample_docs.py
docker compose exec backend python -m scripts.ingest_docs
```

### 4. Open the Application
- **Streamlit UI:** http://localhost:8501
- **Backend OpenAPI Docs:** http://localhost:8001/docs
- **Health / Readiness:** http://localhost:8001/ready
- **Prometheus Metrics:** http://localhost:8001/metrics

### Seeded Demo Accounts
Default dev password: `Password123!` (`SEED_DEFAULT_PASSWORD` in `.env`)

| Employee ID | Name | Department | Role | Portal Access | Annual Leave Remaining (2026) |
|---|---|---|---|---|---|
| `E101` | Rahul Verma | Engineering | `employee` | **User Portal only** (`403` on `/api/v1/admin/*`) | **16 / 24** |
| `E102` | Priya Nair | Human Resources | `hr_admin` | **HR & IT Admin Portal + User Portal** | **14 / 24** |
| `E103` | Arjun Rao | IT | `it_admin` | **HR & IT Admin Portal + User Portal** | **11 / 26** (24 + 2 carry forward) |

### Separate User & Admin Portals
- **Employee Portal (Users):** Dashboard, AI Assistant (SSE streaming, RAG citations, MCP leave lookup, ticket confirmation), Voice Assistant, Knowledge Base (read-only), My Leave, My Support Tickets.
- **HR & IT Admin Portal (`hr_admin` / `it_admin`):**
  - **Admin Overview:** live counts for active employees, open tickets, Qdrant vectors, guard blocks, MCP tool calls, and LangSmith status.
  - **User Monitoring:** employee directory, roles, last logins, leave utilization, open tickets.
  - **Ticket Inbox:** receive, filter (HR/IT & status), inspect, and resolve employee tickets with audit logging.
  - **Vector DB Documents:** upload PDF/DOCX/MD/TXT → injection scan → quarantine → publish to Qdrant → delete documents & vectors.
  - **Audit & LangSmith:** filterable security audit logs and LangSmith observability/Studio references.

---

## Optional External Integrations

### monday.com Ticket Creation
Set these in `.env` and restart `backend`:
```env
MONDAY_API_TOKEN=<your_monday_api_token>
MONDAY_BOARD_ID=<your_board_id>
MONDAY_API_VERSION=2025-01
MONDAY_ACCOUNT_SLUG=<optional_subdomain>
MONDAY_COLUMN_MAP={"employee_id":"...","email":"...","department":"...","category":"...","description":"...","priority":"...","status":"...","source":"...","idempotency_key":"..."}
```
When left blank, tickets are saved honestly in PostgreSQL with `status = "pending_sync"` — the app **never** fabricates fake monday.com item IDs.

### Google Gemini (Fast + Accurate Free Tier)
Get a key from https://aistudio.google.com/apikey, keep Docker Qdrant + `nomic-embed-text` embeddings + Postgres + MCP running locally, and update `.env`:
```env
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
GEMINI_API_KEY=<your_gemini_api_key>
```
Then restart the backend: `docker compose up -d backend`.

### OpenAI LLM / Embeddings / Voice
```env
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
EMBEDDING_PROVIDER=openai
EMBEDDING_MODEL=text-embedding-3-small
SPEECH_PROVIDER=openai
OPENAI_API_KEY=<your_key>
```

---

## Testing & Evaluation

```bash
# Unit + workflow tests (fast, deterministic fake LLM)
docker compose exec backend pytest tests/unit

# Integration + PostgreSQL RLS + MCP replay-protection tests
docker compose exec backend pytest -m integration tests/integration

# Full 11-scenario LangSmith-compatible evaluation (logs to LangSmith when LANGSMITH_API_KEY is set)
docker compose exec backend python -m evaluation.langsmith_eval
```

---

## Project Layout

```text
app/
├── main.py              # FastAPI app factory, lifespan, maintenance worker
├── config.py            # Pydantic settings
├── ports.py             # Protocols (LLM, Embedding, VectorStore, EmployeeData, Ticket, Speech, Identity)
├── api/                 # Thin HTTP & SSE routers (auth, chat, voice, employee, tickets, documents)
├── agent/               # LangGraph state, nodes, routing, policy, versioned prompts
├── guardrails/          # Pure security functions (NO import of app.agent)
├── rag/                 # Page-preserving parse, heading-aware chunk, embed, ingest, retrieve, cite
├── tools/               # Tool registry (no identity args) + MCP streamable HTTP client
├── ticketing/           # Direct monday.com GraphQL adapter + idempotent TicketService
├── voice/               # STT upload validation + validated-message-only TTS
├── adapters/            # Ollama/OpenAI LLM, Qdrant, JWT, Local/OpenAI Speech
├── db/                  # Pooled psycopg + scoped RLS connection + shared repositories
└── observability/       # Structlog JSON (secret scrubbing) + Prometheus metrics
mcp_server/              # Isolated container (FastMCP streamable HTTP, helpdesk_mcp_ro ONLY)
frontend/                # Streamlit enterprise UI + server-side SSE httpx client
db/init/                 # 001_schema.sql, 002_roles_views_rls.sh, 003_seed_dev.sql
scripts/                 # seed.py, generate_sample_docs.py, ingest_docs.py
documents/               # Synthetic multi-page HR & IT policy PDFs
evaluation/              # golden_rag.jsonl, security_cases.jsonl, run_eval.py
tests/                   # unit/ and integration/ pytest suites
docker/                  # backend.Dockerfile, mcp.Dockerfile, frontend.Dockerfile
docker-compose.yml
```

---

## Known Limitations

- **monday.com live sync** requires a real `MONDAY_API_TOKEN` and `MONDAY_BOARD_ID`; without them tickets remain in `pending_sync`.
- **Voice STT/TTS offline mode** uses `faster-whisper` (`tiny`, CPU) and `espeak-ng`, which is functional and private locally; OpenAI Whisper/TTS offers higher voice naturalness when an API key is configured.
- **Probabilistic injection & PII detection**: heuristics and Presidio reduce risk, but are not infallible; actual data isolation is enforced structurally via JWT identity, tool schemas with no `employee_id` args, MCP token verification, and PostgreSQL views/RLS.
- **Single backend worker**: safe with Qdrant; `WhisperModel` is lazy-loaded in-process.
