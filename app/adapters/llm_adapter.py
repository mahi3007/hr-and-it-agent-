"""LLM adapters (Ollama Docker local & OpenAI) implementing LLMPort.

Supports genuine provider token streaming (`astream`), structured output,
and allowlisted tool selection. Zero fake streaming or hardcoded answers.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any, TypeVar

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from app.observability.logging import get_logger
from app.ports import StreamToken

logger = get_logger("llm_adapter")
T = TypeVar("T", bound=BaseModel)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = _JSON_BLOCK_RE.search(cleaned)
    if match:
        parsed = json.loads(match.group(0))
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"Model did not return valid JSON object: {text[:200]}")


def _build_messages(
    system_prompt: str,
    user_prompt: str,
    messages: list[dict[str, str]] | None = None,
) -> list[BaseMessage]:
    out: list[BaseMessage] = [SystemMessage(content=system_prompt)]
    if messages:
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            if role == "assistant":
                out.append(AIMessage(content=content))
            elif role == "user":
                out.append(HumanMessage(content=content))
    out.append(HumanMessage(content=user_prompt))
    return out


class LangChainLLMAdapter:
    """Shared implementation wrapping ChatOllama or ChatOpenAI with LangChain LCEL."""

    def __init__(self, chat_model: Any, provider_name: str, model_name: str) -> None:
        self._model = chat_model
        self.provider_name = provider_name
        self.model_name = model_name

    @property
    def chat_model(self) -> Any:
        """Expose underlying LangChain BaseChatModel for LCEL chains in LangGraph nodes."""
        return self._model

    async def structured(
        self,
        schema: type[T],
        system_prompt: str,
        user_prompt: str,
    ) -> T:
        # Try native structured output first
        try:
            runnable = self._model.with_structured_output(schema)
            result = await runnable.ainvoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
            )
            if isinstance(result, schema):
                return result
            if isinstance(result, dict):
                return schema.model_validate(result)
        except Exception as exc:
            logger.debug("structured_native_fallback", provider=self.provider_name, error=str(exc))

        # Robust JSON-mode prompt fallback (important for smaller local Ollama models)
        json_schema_hint = json.dumps(schema.model_json_schema(), indent=2)
        fallback_sys = (
            f"{system_prompt}\n\n"
            f"Respond ONLY with a single valid JSON object matching this schema:\n{json_schema_hint}\n"
            "Do not include markdown commentary or extra text."
        )
        raw = await self._model.ainvoke(
            [SystemMessage(content=fallback_sys), HumanMessage(content=user_prompt)]
        )
        text = raw.content if isinstance(raw.content, str) else json.dumps(raw.content)
        data = _extract_json_object(text)
        return schema.model_validate(data)

    async def astream_text(
        self,
        system_prompt: str,
        user_prompt: str,
        messages: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[StreamToken]:
        lc_messages = _build_messages(system_prompt, user_prompt, messages=messages)
        start = time.perf_counter()
        first_token_ms: float | None = None
        usage: dict[str, int] = {}

        async for chunk in self._model.astream(lc_messages):
            text = ""
            content = getattr(chunk, "content", "")
            if isinstance(content, str):
                text = content
            elif isinstance(content, list):
                text = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in content
                )

            if text and first_token_ms is None:
                first_token_ms = (time.perf_counter() - start) * 1000.0

            um = getattr(chunk, "usage_metadata", None)
            if isinstance(um, dict):
                usage = {
                    "tokens_in": int(um.get("input_tokens", 0) or 0),
                    "tokens_out": int(um.get("output_tokens", 0) or 0),
                }
            # Fallback: Ollama response_metadata carries eval counts on final chunk
            rm = getattr(chunk, "response_metadata", None)
            if isinstance(rm, dict) and not usage:
                p_eval = rm.get("prompt_eval_count")
                eval_c = rm.get("eval_count")
                if p_eval is not None or eval_c is not None:
                    usage = {
                        "tokens_in": int(p_eval or 0),
                        "tokens_out": int(eval_c or 0),
                    }

            if text:
                yield StreamToken(text=text, is_final=False, llm_first_token_ms=first_token_ms)

        yield StreamToken(
            text="",
            is_final=True,
            usage=usage,
            llm_first_token_ms=first_token_ms,
        )

    async def invoke_with_tools(
        self,
        system_prompt: str,
        user_prompt: str,
        tool_schemas: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not tool_schemas:
            return []

        allowed_names = [t["function"]["name"] for t in tool_schemas if "function" in t]

        # Attempt native tool calling
        try:
            bound = self._model.bind_tools(tool_schemas)
            resp = await bound.ainvoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
            )
            calls = getattr(resp, "tool_calls", None) or []
            if calls:
                normalized: list[dict[str, Any]] = []
                for c in calls:
                    normalized.append(
                        {
                            "name": str(c.get("name", "")),
                            "args": dict(c.get("args") or {}),
                        }
                    )
                return normalized
        except Exception as exc:
            logger.debug("tool_call_native_fallback", provider=self.provider_name, error=str(exc))

        # JSON selection fallback for local models that intermittently skip tool_calls
        compact_tools = json.dumps(
            [
                {
                    "name": t["function"]["name"],
                    "description": t["function"]["description"],
                    "parameters": t["function"]["parameters"],
                }
                for t in tool_schemas
            ],
            indent=2,
        )
        fallback_sys = (
            f"{system_prompt}\n\n"
            f"Available tools (choose ONLY from this list: {allowed_names}):\n{compact_tools}\n\n"
            'Respond ONLY with JSON: {"tool_calls": [{"name": "<tool_name>", "args": {}}]}'
        )
        raw = await self._model.ainvoke(
            [SystemMessage(content=fallback_sys), HumanMessage(content=user_prompt)]
        )
        text = raw.content if isinstance(raw.content, str) else json.dumps(raw.content)
        try:
            data = _extract_json_object(text)
            raw_calls = data.get("tool_calls", [])
            if isinstance(raw_calls, list):
                return [
                    {"name": str(c.get("name", "")), "args": dict(c.get("args") or {})}
                    for c in raw_calls
                    if isinstance(c, dict) and c.get("name") in allowed_names
                ]
        except Exception:
            logger.warning("tool_selection_json_parse_failed", preview=text[:150])
        return []


def create_llm_adapter(
    *,
    provider: str,
    model: str,
    ollama_base_url: str = "http://host.docker.internal:11434",
    openai_api_key: str = "",
    openai_base_url: str = "",
    gemini_api_key: str = "",
    temperature: float = 0.1,
    max_tokens: int = 320,
    timeout_seconds: int = 60,
) -> LangChainLLMAdapter:
    if provider == "gemini":
        if not gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY (or GOOGLE_API_KEY) is required when LLM_PROVIDER=gemini.")
        from langchain_google_genai import ChatGoogleGenerativeAI

        chat = ChatGoogleGenerativeAI(
            model=model,
            google_api_key=gemini_api_key,
            temperature=temperature,
            max_output_tokens=max_tokens,
            timeout=timeout_seconds,
            streaming=True,
        )
        return LangChainLLMAdapter(chat, "gemini", model)

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        kwargs: dict[str, Any] = {
            "model": model,
            "api_key": openai_api_key,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": timeout_seconds,
            "streaming": True,
            "stream_usage": True,
        }
        if openai_base_url:
            kwargs["base_url"] = openai_base_url
        return LangChainLLMAdapter(ChatOpenAI(**kwargs), "openai", model)

    from langchain_ollama import ChatOllama

    chat = ChatOllama(
        model=model,
        base_url=ollama_base_url,
        temperature=temperature,
        num_predict=max_tokens,
        num_ctx=1024,
        keep_alive="30m",
        client_kwargs={"timeout": timeout_seconds},
    )
    return LangChainLLMAdapter(chat, "ollama", model)
