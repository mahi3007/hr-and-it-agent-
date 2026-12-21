# Ally — HR & IT Helpdesk Agent

**A Secure, Voice-Enabled Employee Support System Using RAG, MCP, LangGraph, PostgreSQL RLS, Real Sentence-Gated LLM Streaming, React + Three.js Web UI, and monday.com Integration.**

Built from [hr-it-helpdesk-architecture.md](files/hr-it-helpdesk-architecture.md) and [helpdesk-architecture-diagram.html](files/helpdesk-architecture-diagram.html). Runs via Docker Compose with PostgreSQL 16 (views + RLS), Qdrant vector search, an isolated FastMCP server, a FastAPI + LangGraph backend, an optional Ollama container for local models, and a React/Vite/Nginx web app (**Ally**).

---

## Architecture Overview

A **modular monolith** (`backend`: FastAPI + LangGraph) paired with **two security-isolated services** and a **React SPA** served by Nginx:

- **`mcp-server`**: holds the **only** read-only employee-data DB credential (`helpdesk_mcp_ro`) and exposes 6 identity-bound tools over MCP Streamable HTTP.
- **`postgres`**: PostgreSQL 16 with safe views (`v_my_*`), Row-Level Security (RLS), and strict role separation between `helpdesk_mcp_ro` (views only, zero base-table access) and `helpdesk_app`.
- **`frontend`**: React 18 + TypeScript + Vite + Tailwind CSS + Three.js web UI (`web/`) served via Nginx (`:8501 -> :80`), proxying `/api/`, `/health`, and `/ready` to `backend` with buffering disabled for SSE streaming on `/api/v1/chat/stream`. *(A legacy Streamlit UI remains in `frontend/` with `docker/frontend.Dockerfile`.)*

```text
Browser
  └── Ally Web UI — React + Nginx (:8501 -> :80)  [public net; /api/ reverse proxy]
        └── FastAPI Backend (:8001 -> :8000)  [public + internal nets]
              ├── Input Guards (normalize, injection rules, domain filter, cross-employee non-oracle)
              ├── LangGraph StateGraph (16 nodes, Postgres checkpoints + HITL interrupt())
              │     ├── RAG Module ───────────► Qdrant (:6334 -> :6333) + Ollama nomic-embed-text
              │     ├── MCP Client (60s JWT) ─► MCP Server (internal :8100) ─► PostgreSQL (:5433 -> :5432, RLS views)
              │     ├── TicketService ────────► monday.com GraphQL API (direct adapter, idempotent)
              │     └── Generate Node ────────► LLM (Ollama / Gemini / OpenAI) ─► SentenceOutputGate
              ├── Output Guard (sentence gate, 48-char tail hold, Presidio + regex, citation filter, retract)
              └── Voice Module (faster-whisper STT + espeak-ng/ffmpeg TTS, or OpenAI STT/TTS)
```

---

## Key Engineering & Security Decisions

| Decision | Choice | Why |
|---|---|---|
| Frontend | **React 18 + TypeScript + Vite + Tailwind + Three.js** (`web/`) via Nginx | Modern SPA with interactive 3D mascot (`ally-robot.glb`), unbuffered SSE streaming proxy, separate employee & admin routes |
| Orchestration | Single LangGraph `StateGraph` (**16 nodes**) | Explicit conditional routing, `ask_ticket_details` clarification, durable `interrupt()` for ticket confirmation, PostgreSQL checkpointing |
| LLM Chains & Nodes | **LangChain** (`ChatPromptTemplate`, structured output, `astream`) | Composable chains inside LangGraph nodes; swappable Ollama / Gemini / OpenAI via `LLMPort` |
| Observability & Eval | **LangSmith** (`@traceable`, `LANGSMITH_TRACING`, `evaluation/langsmith_eval.py`, `langgraph.json`) | Per-node trace spans with PII-scrubbed metadata, dataset evaluation, LangGraph Studio graph (`hr_it_helpdesk`) |
| LLM & Embeddings | Docker **Ollama** (`llama3.2:1b`, `nomic-embed-text:latest`) behind `LLMPort` / `EmbeddingPort` | Local, reproducible, zero per-call cost; switchable to Gemini (`gemini-2.5-flash`) or OpenAI (`gpt-4o-mini`) via `.env` |
| Vector Store | **Qdrant** (Docker) behind `VectorStorePort` | Payload filtering (`status=published`, `audience`, `category`), persistent volume |
| Auth & Onboarding | JWT auth + **self-service employee signup** + **invite-only admin onboarding** | Public admin signup is disabled; admins issue/revoke time-bound invite tokens (`admin_invites`) and manage roles |
| Employee Data | Isolated **FastMCP** server (Streamable HTTP) + PostgreSQL views & RLS | Zero `employee_id` tool parameters; per-turn 60s JWT (`aud=helpdesk-mcp`, `jti` replay cache) |
| Tickets | Direct **monday.com** GraphQL adapter behind `TicketPort` | Narrow attack surface, explicit button confirmation, `UNIQUE(idempotency_key)`, crash-recovery lookup, honest `pending_sync` when unconfigured |
| Streaming | **SSE + sentence-gated output guard** (`SentenceOutputGate`) | Never exposes raw LLM tokens; holds a 48-char lookahead tail for split PII; strips ungrounded `[S#]` markers; supports `retract` events |
| Voice | Local offline **faster-whisper** + **espeak-ng/ffmpeg** (or OpenAI Whisper/TTS) | Same guardrails & LangGraph as text; editable transcript; `POST /api/v1/voice/speak` accepts `message_id` only (never raw text) |
| PII Protection | Microsoft **Presidio** + India recognizers + regex backstop | Defense-in-depth alongside view-level data minimization, foreign employee leak checks, and RLS |

### LangGraph Workflow (16 Nodes)

`normalize_input` → `input_guard` → `classify` → routes to:
- **Policy / Troubleshooting:** `rag_retrieve` → `grade_retrieval` → `generate` (or `no_answer`)
- **Personal Employee Data (MCP):** `mcp_plan` → `tool_exec` → `generate` (or `no_answer`)
- **Ticket Creation:** `ask_ticket_details` (if bare request) or `ticket_draft` → `confirm_gate` (`interrupt()`) → `ticket_create` → `generate` (or `cancel_ack`)
- **Blocked / Out-of-domain:** `refuse`

All paths converge to `finalize` → `END`.

---

## Streaming Safety Trade-off

- **Raw token passthrough (rejected):** lowest latency (~0.5 s), but PII or unsafe text can reach the user before validators run.
- **Full response buffering:** safest, but leaves the UI blank for 3–6+ seconds.
- **Sentence-gated streaming (implemented):** releases validated sentences as soon as a sentence boundary + 48-char lookahead tail completes. Catches PII split across token chunks, strips active HTML / system markers / ungrounded citations, and emits a `retract` event if a late cross-boundary check fails. Voice TTS always waits for the fully validated response.

---

## Quick Start (Docker Compose)

### 1. Configure Environment
```bash
cp .env.example .env
# Fill in strong random secrets for POSTGRES_PASSWORD, APP_DB_PASSWORD, MCP_DB_PASSWORD,
# JWT_SECRET, and MCP_IDENTITY_SECRET (use two different long secrets).
```

### 2. Start Services
- **Fresh machine (pulls Ollama `llama3.2:1b` and `nomic-embed-text:latest` automatically):**
  ```bash
  docker compose --profile local-models up -d --build
  ```
- **Machine with an existing Ollama instance on port 11434** (default `.env.example` sets `OLLAMA_BASE_URL=http://host.docker.internal:11434`):
  ```bash
  docker compose up -d --build
  ```

### 3. Seed Demo Accounts, Generate Sample PDFs, and Ingest into Qdrant
```bash
docker compose exec backend python scripts/seed.py
docker compose exec backend python scripts/generate_sample_docs.py
docker compose exec backend python -m scripts.ingest_docs
```

### 4. Open the Application
| Service | Default Host URL | Notes |
|---|---|---|
| **Ally Web UI (React + Nginx)** | http://localhost:8501 | Employee & Admin portals |
| **Backend OpenAPI Docs** | http://localhost:8001/docs | FastAPI Swagger UI |
| **Health / Readiness** | http://localhost:8001/ready | Also proxied at http://localhost:8501/ready |
| **Prometheus Metrics** | http://localhost:8001/metrics | Backend metrics |
| **Qdrant** | http://localhost:6334 | Vector DB (maps to container `:6333`) |
| **PostgreSQL** | `localhost:5433` | Maps to container `:5432` |
| **Ollama** *(optional `local-models` profile)* | http://localhost:11435 | Maps to container `:11434` |

### Local Frontend Development (Optional)
```bash
cd web
npm install
npm run dev
```

---

## Demo Accounts & Web Portals

Default dev password: `Password123!` (`SEED_DEFAULT_PASSWORD` in `.env`, hashed by `scripts/seed.py`).

| Employee ID | Name | Department | Role | Portal Access | Annual Leave Remaining (2026) |
|---|---|---|---|---|---|
| `E101` | Rahul Verma | Engineering | `employee` | Employee Workspace only (`403` on `/api/v1/admin/*`) | **16 / 24** |
| `E102` | Priya Nair | Human Resources | `hr_admin` | Admin Portal + Employee Workspace | **14 / 24** |
| `E103` | Arjun Rao | IT | `it_admin` | Admin Portal + Employee Workspace | **11 / 26** (24 + 2 carry forward) |

### Application Routes
- **Public:** `/` (Ally landing page with 3D mascot), `/login`, `/signup` (employee self-signup), `/admin/login`, `/admin/accept-invite` (invite-only admin onboarding)
- **Employee Workspace (`/app/*`):**
  - `/app/assistant` — SSE streaming chat, RAG page citations, MCP leave lookup, HITL ticket confirmation
  - `/app/voice` — Voice transcription (editable) + validated-message-only TTS playback
  - `/app/leave` — Personal leave balance and request history
  - `/app/tickets` — Personal support ticket tracking
  - `/app/guardrails` — Interactive guardrail demo (prompt injection, out-of-domain, cross-user access)
- **HR & IT Admin Portal (`/admin/*` — `hr_admin` / `it_admin`):**
  - `/admin/monitor` — Live overview (active employees, open tickets, Qdrant vectors, guard blocks, readiness, audit logs)
  - `/admin/documents` — Upload PDF/DOCX/MD/TXT → injection scan → quarantine → publish to Qdrant → delete document & vectors
  - `/admin/employees` — Employee directory, role management, and admin invite creation/revocation
  - `/admin/tickets` — Filterable HR/IT ticket inbox with status updates and audit notes
  - `/admin/evals` — In-app evaluation runner for RAG, MCP, routing, and security checks

---

## API Overview

| Router | Prefix / Endpoints |
|---|---|
| **Auth** (`routes_auth.py`) | `POST /api/v1/auth/login`, `/signup`, `/admin-signup` *(disabled)*, `/accept-invite`, `/logout`; `GET /invite/{token}`, `/guardrail-summary`, `/me` |
| **Chat** (`routes_chat.py`) | `POST /api/v1/chat`, `POST /api/v1/chat/stream` (SSE) |
| **Voice** (`routes_voice.py`) | `POST /api/v1/voice/transcribe`, `POST /api/v1/voice/speak` (`message_id` only) |
| **Employee** (`routes_employee.py`) | `GET /api/v1/employees/me`, `/me/leave-balance`, `/me/leave-history` |
| **Tickets** (`routes_tickets.py`) | `GET /api/v1/tickets`, `/{ticket_id}/status`; `POST /drafts/{draft_id}/confirm`, `/drafts/{draft_id}/cancel` |
| **Documents** (`routes_documents.py`) | `GET /api/v1/documents`, `/audit-logs`; `POST /ingest`, `/{doc_id}/publish` |
| **Admin** (`routes_admin.py`) | `GET /api/v1/admin/overview`, `/users`, `/tickets`, `/audit-logs`, `/vector-stats`, `/invites`; `POST /tickets/{ticket_id}/status`, `/invites`, `/invites/{invite_id}/revoke`, `/users/{employee_id}/role`; `DELETE /documents/{doc_id}` |
| **System** (`main.py`) | `GET /health`, `/ready`, `/metrics` |

---

## Optional External Integrations

### Google Gemini (Fast Free Tier)
Keep local Docker Qdrant, `nomic-embed-text` embeddings, Postgres, and MCP running, get a key from https://aistudio.google.com/apikey, and update `.env`:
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

### monday.com Ticket Sync
Set these in `.env` and restart `backend`:
```env
MONDAY_API_TOKEN=<your_monday_api_token>
MONDAY_BOARD_ID=<your_board_id>
MONDAY_API_VERSION=2025-01
MONDAY_ACCOUNT_SLUG=<optional_subdomain>
MONDAY_COLUMN_MAP={"employee_id":"...","email":"...","department":"...","category":"...","description":"...","priority":"...","status":"...","source":"...","idempotency_key":"..."}
```
When left blank, tickets are saved in PostgreSQL with `status = "pending_sync"` — the app never fabricates fake monday.com item IDs.

### LangSmith Tracing & Studio
```env
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your_langsmith_key>
LANGSMITH_PROJECT=hr-it-helpdesk-agent
```
`langgraph.json` exposes the graph as `hr_it_helpdesk` (`./app/agent/studio.py:graph`) for LangGraph Studio compatibility.

---

## Testing & Evaluation

```bash
# Unit + LangGraph workflow tests (deterministic fake LLM)
docker compose exec backend pytest tests/unit

# Integration + PostgreSQL RLS + MCP replay-protection tests
docker compose exec backend pytest -m integration tests/integration

# 11-scenario LangSmith-compatible evaluation (logs to LangSmith when LANGSMITH_API_KEY is set)
docker compose exec backend python -m evaluation.langsmith_eval

# Host-side end-to-end evaluation script (defaults to http://localhost:8001)
python evaluation/run_eval.py
```

---

## Project Layout

```text
app/
├── main.py                  # FastAPI app factory, lifespan, maintenance worker, /health /ready /metrics
├── config.py                # Pydantic settings (env-driven)
├── ports.py                 # Protocols (LLM, Embedding, VectorStore, EmployeeData, Ticket, Speech, Identity)
├── api/                     # Thin HTTP & SSE routers (auth, chat, voice, employee, tickets, documents, admin, sse, deps)
├── agent/                   # LangGraph state, 16 nodes, routing, policy, studio entrypoint, versioned prompts
├── guardrails/              # Pure security functions (domain, injection_rules, input_guard, output_gate, pii)
├── rag/                     # Page-preserving parse, heading-aware chunk, embed, ingest, retrieve, citations
├── tools/                   # Tool registry (no identity args) + MCP Streamable HTTP client
├── ticketing/               # Direct monday.com GraphQL adapter + idempotent TicketService
├── voice/                   # STT upload validation + validated-message-only TTS
├── adapters/                # Ollama/Gemini/OpenAI LLM, Qdrant, JWT identity, Local/OpenAI Speech
├── db/                      # Pooled psycopg + scoped RLS connection + shared repositories
└── observability/           # Structlog JSON (secret scrubbing), Prometheus metrics, LangSmith tracing
mcp_server/                  # Isolated container (FastMCP Streamable HTTP, helpdesk_mcp_ro ONLY)
web/                         # React + TypeScript + Vite + Tailwind + Three.js UI + Nginx SSE proxy
frontend/                    # Legacy Streamlit UI (docker/frontend.Dockerfile)
db/init/                     # 001_schema.sql, 002_roles_views_rls.sh, 003_seed_dev.sql
scripts/                     # seed.py, generate_sample_docs.py, ingest_docs.py
documents/                   # Sample HR & IT policy PDFs
evaluation/                  # golden_rag.jsonl, security_cases.jsonl, langsmith_eval.py, run_eval.py
tests/                       # unit/ (test_core.py, test_agent_workflow.py) & integration/ (test_security_rls.py)
docker/                      # backend.Dockerfile, mcp.Dockerfile, web.Dockerfile, frontend.Dockerfile
docker-compose.yml
langgraph.json
```

---

## Known Limitations

- **monday.com live sync** requires a real `MONDAY_API_TOKEN` and `MONDAY_BOARD_ID`; without them tickets remain in `pending_sync`.
- **Voice STT/TTS offline mode** uses `faster-whisper` (`tiny`, CPU) and `espeak-ng`, which is private and functional locally; OpenAI Whisper/TTS offers higher voice naturalness when an API key is configured.
- **Probabilistic injection & PII detection**: heuristics and Presidio reduce risk, but are not infallible; actual data isolation is enforced structurally via JWT identity, tool schemas with no `employee_id` args, MCP token verification with replay cache, and PostgreSQL views/RLS.
- **Single backend worker**: safe with Qdrant; `WhisperModel` is lazy-loaded in-process.
