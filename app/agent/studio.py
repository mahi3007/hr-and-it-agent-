"""Entrypoint for LangSmith Agent Engine / LangGraph Studio (`langgraph dev`).

Builds the compiled StateGraph using live environment configuration so engineers
can visually inspect nodes, run threads, debug interrupts, and trace runs in
LangSmith Studio without modifying production API code.
"""

from __future__ import annotations

from app.adapters.jwt_identity import JWTIdentityAdapter
from app.adapters.llm_adapter import create_llm_adapter
from app.adapters.vector_adapter import QdrantVectorStoreAdapter
from app.agent.graph import build_helpdesk_graph
from app.agent.nodes import AgentDependencies
from app.config import get_settings
from app.db.repositories import AppRepository
from app.db.session import get_pool
from app.guardrails.pii import PIIRedactor
from app.observability.langsmith_obs import configure_langsmith
from app.rag.embed import OllamaEmbeddingAdapter, OpenAIEmbeddingAdapter
from app.rag.retrieve import PolicyRetriever
from app.ticketing.monday_adapter import MondayAdapter
from app.ticketing.service import TicketService
from app.tools.mcp_client import MCPClientAdapter


def _build_studio_graph():
    cfg = get_settings()
    configure_langsmith(cfg)

    pool = get_pool(cfg.app_db_url, min_size=1, max_size=4)
    repo = AppRepository(pool)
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
    vs = QdrantVectorStoreAdapter(
        url=cfg.qdrant_url,
        collection_name=cfg.qdrant_collection,
        api_key=cfg.qdrant_api_key,
    )
    retriever = PolicyRetriever(
        embedder, vs, top_k=cfg.rag_top_k, score_threshold=cfg.rag_score_threshold
    )
    mcp_client = MCPClientAdapter(cfg.mcp_server_url, identity, cfg.mcp_token_ttl_seconds)
    monday = MondayAdapter(
        api_token=cfg.monday_api_token,
        board_id=cfg.monday_board_id,
        api_version=cfg.monday_api_version,
        api_url=cfg.monday_api_url,
        account_slug=cfg.monday_account_slug,
        column_map=cfg.monday_columns,
    )
    ticket_service = TicketService(repo, monday, daily_limit=cfg.daily_ticket_limit)
    redactor = PIIRedactor(enable_presidio=True)

    deps = AgentDependencies(
        llm=llm,
        retriever=retriever,
        mcp_client=mcp_client,
        ticket_service=ticket_service,
        redactor=redactor,
        repo=repo,
        max_input_chars=cfg.max_input_chars,
    )
    # Note: LangGraph Platform / Studio manages persistence automatically
    return build_helpdesk_graph(deps, checkpointer=None)


graph = _build_studio_graph()
