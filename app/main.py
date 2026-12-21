"""FastAPI application factory wiring all ports, adapters, LangGraph, and background tasks."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langgraph.checkpoint.memory import InMemorySaver
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.adapters.jwt_identity import JWTIdentityAdapter
from app.adapters.llm_adapter import create_llm_adapter
from app.adapters.speech_adapter import GeminiSpeechAdapter, LocalSpeechAdapter, OpenAISpeechAdapter
from app.adapters.vector_adapter import QdrantVectorStoreAdapter
from app.agent.graph import build_helpdesk_graph
from app.agent.nodes import AgentDependencies
from app.api import (
    routes_admin,
    routes_auth,
    routes_chat,
    routes_documents,
    routes_employee,
    routes_tickets,
    routes_voice,
)
from app.api.deps import SlidingWindowRateLimiter
from app.config import Settings, get_settings
from app.db.repositories import AppRepository, ReadOnlyEmployeeRepository
from app.db.session import close_all_pools, get_pool
from app.guardrails.pii import PIIRedactor
from app.observability.langsmith_obs import configure_langsmith, get_langsmith_status
from app.observability.logging import configure_logging, get_logger
from app.rag.embed import OllamaEmbeddingAdapter, OpenAIEmbeddingAdapter
from app.rag.ingest import IngestionService
from app.rag.retrieve import PolicyRetriever
from app.ticketing.monday_adapter import MondayAdapter
from app.ticketing.service import TicketService
from app.tools.mcp_client import MCPClientAdapter
from app.voice.stt import STTService
from app.voice.tts import TTSService

logger = get_logger("main")


@dataclass
class AppContainer:
    settings: Settings
    repo: AppRepository
    ro_repo: ReadOnlyEmployeeRepository
    identity: JWTIdentityAdapter
    rate_limiter: SlidingWindowRateLimiter
    vector_store: QdrantVectorStoreAdapter
    ingestion_service: IngestionService
    ticket_service: TicketService
    stt: STTService
    tts: TTSService
    graph: Any


async def _warmup_ollama(cfg: Settings) -> None:
    """Pre-warm Ollama chat & embedding models with keep_alive=30m to prevent cold-load latency."""
    if cfg.llm_provider != "ollama" and cfg.embedding_provider != "ollama":
        return
    base = cfg.ollama_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            if cfg.embedding_provider == "ollama":
                await client.post(
                    f"{base}/api/embed",
                    json={"model": cfg.embedding_model, "input": ["warmup"], "keep_alive": "30m"},
                )
            if cfg.llm_provider == "ollama":
                await client.post(
                    f"{base}/api/chat",
                    json={
                        "model": cfg.llm_model,
                        "messages": [{"role": "user", "content": "ok"}],
                        "stream": False,
                        "keep_alive": "30m",
                        "options": {"num_ctx": 1024, "num_predict": 1},
                    },
                )
        logger.info("ollama_warmup_complete", llm=cfg.llm_model, embed=cfg.embedding_model)
    except Exception as exc:
        logger.warning("ollama_warmup_skipped", error=str(exc))


async def _background_maintenance(container: AppContainer) -> None:
    """Retry pending_sync monday.com tickets and enforce audit log retention."""
    while True:
        await asyncio.sleep(60)
        try:
            synced = await container.ticket_service.retry_pending_sync(limit=10)
            if synced:
                logger.info("pending_sync_retried", synced=synced)
        except Exception as exc:
            logger.warning("pending_sync_worker_error", error=str(exc))
        try:
            deleted = container.repo.prune_audit_logs(container.settings.retention_days)
            if deleted:
                logger.info("audit_logs_pruned", deleted=deleted)
        except Exception as exc:
            logger.warning("audit_prune_error", error=str(exc))


def _create_speech_adapter(settings: Settings):
    if settings.speech_provider == "openai" and settings.openai_api_key:
        return OpenAISpeechAdapter(
            api_key=settings.openai_api_key,
            stt_model=settings.stt_model,
            tts_model=settings.tts_model,
            tts_voice=settings.tts_voice,
            base_url=settings.openai_base_url or "https://api.openai.com/v1",
        )
    if settings.resolved_gemini_api_key:
        return GeminiSpeechAdapter(
            api_key=settings.resolved_gemini_api_key,
            model=settings.llm_model if "gemini" in settings.llm_model.lower() else "gemini-3.5-flash-lite",
            fallback_whisper_model=settings.local_whisper_model,
            tts_voice=settings.local_tts_voice,
        )
    return LocalSpeechAdapter(whisper_model=settings.local_whisper_model, tts_voice=settings.local_tts_voice)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_langsmith(cfg)
        pool = get_pool(cfg.app_db_url, min_size=1, max_size=10)
        repo = AppRepository(pool)
        ro_repo = ReadOnlyEmployeeRepository(pool)
        identity = JWTIdentityAdapter(
            jwt_secret=cfg.jwt_secret,
            mcp_secret=cfg.mcp_identity_secret,
            algorithm=cfg.jwt_algorithm,
            access_ttl_minutes=cfg.jwt_expire_minutes,
            mcp_ttl_seconds=cfg.mcp_token_ttl_seconds,
        )
        llm = create_llm_adapter(
            provider=cfg.llm_provider,
            model=cfg.llm_model,
            ollama_base_url=cfg.ollama_base_url,
            openai_api_key=cfg.openai_api_key,
            openai_base_url=cfg.openai_base_url,
            gemini_api_key=cfg.resolved_gemini_api_key,
            temperature=cfg.llm_temperature,
            max_tokens=cfg.llm_max_tokens,
            timeout_seconds=cfg.llm_timeout_seconds,
        )
        embedder = (
            OpenAIEmbeddingAdapter(
                api_key=cfg.openai_api_key,
                model=cfg.embedding_model,
                base_url=cfg.openai_base_url,
            )
            if cfg.embedding_provider == "openai" and cfg.openai_api_key
            else OllamaEmbeddingAdapter(base_url=cfg.ollama_base_url, model=cfg.embedding_model)
        )
        vector_store = QdrantVectorStoreAdapter(
            url=cfg.qdrant_url,
            collection_name=cfg.qdrant_collection,
            api_key=cfg.qdrant_api_key,
        )
        ingestion_service = IngestionService(
            repo,
            embedder,
            vector_store,
            max_bytes=cfg.max_upload_bytes,
            max_pages=cfg.max_upload_pages,
        )
        retriever = PolicyRetriever(
            embedder,
            vector_store,
            top_k=cfg.rag_top_k,
            score_threshold=cfg.rag_score_threshold,
        )
        mcp_client = MCPClientAdapter(
            server_url=cfg.mcp_server_url,
            identity=identity,
            token_ttl_seconds=cfg.mcp_token_ttl_seconds,
        )
        monday_adapter = MondayAdapter(
            api_token=cfg.monday_api_token,
            board_id=cfg.monday_board_id,
            api_version=cfg.monday_api_version,
            api_url=cfg.monday_api_url,
            account_slug=cfg.monday_account_slug,
            column_map=cfg.monday_columns,
        )
        ticket_service = TicketService(
            repo,
            monday_adapter,
            daily_limit=cfg.daily_ticket_limit,
        )
        redactor = PIIRedactor(enable_presidio=True)
        speech = _create_speech_adapter(cfg)
        stt = STTService(speech, max_bytes=cfg.max_audio_bytes, max_seconds=cfg.max_audio_seconds)
        tts = TTSService(speech)

        deps = AgentDependencies(
            llm=llm,
            retriever=retriever,
            mcp_client=mcp_client,
            ticket_service=ticket_service,
            redactor=redactor,
            repo=repo,
            max_input_chars=cfg.max_input_chars,
        )

        # Durable Postgres checkpointer for LangGraph interrupts
        checkpointer_ctx = None
        checkpointer: Any = None
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

            checkpointer_ctx = AsyncPostgresSaver.from_conn_string(cfg.checkpoint_db_url)
            checkpointer = await checkpointer_ctx.__aenter__()
            await checkpointer.setup()
            logger.info("langgraph_postgres_checkpointer_ready")
        except Exception as exc:
            logger.warning("langgraph_checkpointer_memory_fallback", error=str(exc))
            checkpointer_ctx = None
            checkpointer = InMemorySaver()

        graph = build_helpdesk_graph(deps, checkpointer=checkpointer)

        container = AppContainer(
            settings=cfg,
            repo=repo,
            ro_repo=ro_repo,
            identity=identity,
            rate_limiter=SlidingWindowRateLimiter(max_requests=cfg.rate_limit_per_minute),
            vector_store=vector_store,
            ingestion_service=ingestion_service,
            ticket_service=ticket_service,
            stt=stt,
            tts=tts,
            graph=graph,
        )
        app.state.container = container

        maintenance_task = asyncio.create_task(_background_maintenance(container))
        warmup_task = asyncio.create_task(_warmup_ollama(cfg))
        logger.info(
            "backend_started",
            llm_provider=cfg.llm_provider,
            llm_model=cfg.llm_model,
            vector_store=cfg.vector_store_provider,
            speech_provider=cfg.speech_provider,
            monday_configured=cfg.monday_configured,
        )
        try:
            yield
        finally:
            maintenance_task.cancel()
            warmup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await maintenance_task
            with contextlib.suppress(asyncio.CancelledError):
                await warmup_task
            if checkpointer_ctx is not None:
                await checkpointer_ctx.__aexit__(None, None, None)
            close_all_pools()
            logger.info("backend_stopped")

    app = FastAPI(
        title="HR & IT Helpdesk Agent API",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = rid
        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

    # Mount API v1 routers
    for router in (
        routes_auth.router,
        routes_admin.router,
        routes_chat.router,
        routes_voice.router,
        routes_employee.router,
        routes_tickets.router,
        routes_documents.router,
    ):
        app.include_router(router, prefix="/api/v1")

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "helpdesk-backend"}

    @app.get("/ready")
    async def ready(request: Request):
        c: AppContainer = request.app.state.container
        checks: dict[str, bool] = {}
        try:
            checks["postgres"] = c.repo.ping()
        except Exception:
            checks["postgres"] = False
        checks["qdrant"] = c.vector_store.health_check()
        try:
            mcp_health_url = c.settings.mcp_server_url.rsplit("/mcp", 1)[0] + "/health"
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(mcp_health_url)
                checks["mcp_server"] = r.status_code == 200
        except Exception:
            checks["mcp_server"] = False
        all_ok = all(checks.values())
        return JSONResponse(
            {
                "status": "ready" if all_ok else "degraded",
                "checks": checks,
                "monday_configured": c.settings.monday_configured,
                "llm_provider": c.settings.llm_provider,
                "llm_model": c.settings.llm_model,
                "speech_provider": c.settings.speech_provider,
                "langsmith": get_langsmith_status(c.settings),
            },
            status_code=200 if all_ok else 503,
        )

    @app.get("/metrics")
    def metrics():
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
