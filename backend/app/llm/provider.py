import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any, Protocol

import httpx

from app.core.config import get_settings
from app.observability.metrics import ModelCallMetric, get_metrics_store, now_iso
from app.observability.tracing import trace_operation


class LLMProvider(Protocol):
    @property
    def diagnostics(self) -> dict[str, Any]: ...

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        operation: str = "generation",
    ) -> dict[str, Any]: ...


class ModelUnavailable(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(f"Model generation unavailable ({reason})")
        self.reason = reason


def model_fallback(provider: LLMProvider, error: Exception, stage: str) -> dict:
    if not isinstance(error, (RuntimeError, ValueError, KeyError, TypeError)):
        raise error
    reason = error.reason if isinstance(error, ModelUnavailable) else type(error).__name__
    if get_settings().ai_failure_policy == "strict":
        raise ModelUnavailable(reason) from None
    return {
        "provider": "demo",
        "model": "deterministic",
        "requested_provider": provider.diagnostics.get("provider", "unknown"),
        "requested_model": provider.diagnostics.get("model", "unknown"),
        "fallback": True,
        "fallback_reason": reason,
        "reason": reason,
        "stage": stage,
        "status": "degraded",
    }


class DemoProvider:
    @property
    def diagnostics(self) -> dict[str, Any]:
        return {"provider": "demo", "model": "deterministic", "fallback": False, "status": "demo"}

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        operation: str = "generation",
    ) -> dict[str, Any]:
        raise RuntimeError("No remote or local language model is configured")


def json_messages(system_prompt: str, user_prompt: str, schema: dict) -> list[dict]:
    schema_text = json.dumps(schema, ensure_ascii=False)
    return [
        {"role": "system", "content": (
            f"{system_prompt}\n只输出一个 JSON 对象，不要 Markdown。JSON Schema: {schema_text}"
        )},
        {"role": "user", "content": user_prompt},
    ]


async def receive_bounded_json(
    client: httpx.AsyncClient, url: str, headers: dict, payload: dict, limit: int,
) -> dict:
    received = bytearray()
    async with client.stream("POST", url, headers=headers, json=payload) as reply:
        reply.raise_for_status()
        async for chunk in reply.aiter_bytes():
            if len(received) + len(chunk) > limit:
                raise ValueError("Model response exceeded its byte budget")
            received.extend(chunk)
    body = json.loads(received)
    if not isinstance(body, dict):
        raise ValueError("Model response must be a JSON object")
    return body


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
        trust_env: bool = True,
    ) -> None:
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.transport = transport
        self.trust_env = trust_env

    @property
    def diagnostics(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "fallback": False}

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        operation: str = "generation",
    ) -> dict[str, Any]:
        value, _ = await self.generate_json_with_usage(
            messages=json_messages(system_prompt, user_prompt, schema), operation=operation,
        )
        return value

    async def generate_json_with_usage(
        self, *, messages: list[dict], operation: str, max_output_tokens: int | None = None,
        before_dispatch: Callable[[], Awaitable[None]] | None = None,
        max_response_bytes: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, int]]:
        started = time.perf_counter()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        settings = get_settings()
        if sum(len(item["content"]) for item in messages) > settings.ai_max_prompt_chars:
            raise ModelUnavailable("input_budget")
        payload = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_tokens": max_output_tokens or settings.ai_max_output_tokens,
        }
        with trace_operation(
            "llm.generate_json",
            {
                "gen_ai.operation.name": operation,
                "gen_ai.provider.name": self.provider,
                "gen_ai.request.model": self.model,
            },
        ) as span:
            try:
                async with (
                    asyncio.timeout(self.timeout),
                    httpx.AsyncClient(
                        timeout=self.timeout, transport=self.transport, trust_env=self.trust_env,
                    ) as client,
                ):
                    if before_dispatch is not None:
                        await before_dispatch()
                    url = f"{self.base_url}/chat/completions"
                    if max_response_bytes is None:
                        response = await client.post(url, headers=headers, json=payload)
                        response.raise_for_status()
                        body = response.json()
                    else:
                        body = await receive_bounded_json(
                            client, url, headers, payload, max_response_bytes,
                        )
                content = body["choices"][0]["message"]["content"].strip()
                content = re.sub(
                    r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE
                )
                value = json.loads(content)
                if not isinstance(value, dict):
                    raise ValueError("The model response must be a JSON object")
            except (
                httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, AttributeError,
                IndexError,
            ) as exc:
                reason = "response_invalid"
                if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
                    reason = "timeout"
                elif isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                    reason = (
                        "authentication" if status in {401, 403} else
                        "rate_limit" if status == 429 else "upstream_error"
                    )
                elif isinstance(exc, httpx.RequestError):
                    reason = "connection_error"
                self._record(operation, started, "error", {}, reason)
                span.set_attribute("careerlens.status", "error")
                span.set_attribute("error.type", reason)
                raise ModelUnavailable(reason) from None
            usage = body.get("usage")
            usage = usage if isinstance(usage, dict) else {}
            usage = {
                key: usage[key] for key in ("prompt_tokens", "completion_tokens")
                if type(usage.get(key)) is int and usage[key] >= 0
            }
            metric = self._record(operation, started, "success", usage, None)
            span.set_attribute("careerlens.status", "success")
            span.set_attribute("gen_ai.usage.input_tokens", metric.prompt_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", metric.completion_tokens)
            span.set_attribute("careerlens.estimated_cost_usd", metric.estimated_cost_usd)
            return value, {
                public: usage[key]
                for public, key in (("input_tokens", "prompt_tokens"),
                                    ("output_tokens", "completion_tokens"))
                if type(usage.get(key)) is int and usage[key] >= 0
            }

    def _record(
        self,
        operation: str,
        started: float,
        status: str,
        usage: dict[str, Any],
        error_type: str | None,
    ) -> ModelCallMetric:
        settings = get_settings()
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        cost = (
            prompt_tokens * settings.ai_input_price_per_million
            + completion_tokens * settings.ai_output_price_per_million
        ) / 1_000_000
        metric = ModelCallMetric(
            operation=operation,
            provider=self.provider,
            model=self.model,
            status=status,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            estimated_cost_usd=round(cost, 8),
            error_type=error_type,
            created_at=now_iso(),
            pricing_configured=(
                "prompt_tokens" in usage and "completion_tokens" in usage
                and settings.ai_input_price_per_million > 0
                and settings.ai_output_price_per_million > 0
            ),
        )
        get_metrics_store().record(metric)
        return metric


@lru_cache
def _get_llm_provider_for(role: str, model: str) -> LLMProvider:
    """Cache keyed on (role, model) so different roles can bind different models."""
    settings = get_settings()
    provider = settings.ai_provider.lower().strip()
    if provider == "demo":
        return DemoProvider()
    settings.validate_generation()
    return OpenAICompatibleProvider(
        provider=provider,
        base_url=settings.ai_base_url,
        api_key=settings.ai_api_key,
        model=model,
        timeout=settings.ai_timeout_seconds,
    )


def get_llm_provider(role: str = "answer") -> LLMProvider:
    """Return the provider bound to ``role`` (answer/wiki/analysis/profile).

    Roles with no explicit binding fall back to the default ai_model. The
    cache key includes the resolved model, so role bindings take effect without
    touching other roles. No-arg calls keep working and mean the "answer" role.
    """
    return _get_llm_provider_for(role, get_settings().model_for_role(role))
