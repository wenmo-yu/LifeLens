"""Rank explicitly selected records without persisting provider vectors or scores."""

import asyncio
import math
from collections.abc import Awaitable, Callable

import httpx

from app.core.config import get_settings
from app.llm.provider import ModelUnavailable, receive_bounded_json
from app.schemas.personal_planning import DecisionModelTarget
from app.services.personal_decision_model import model_base_url

OPERATIONS = ("personal_embedding", "personal_rerank")
MAX_RESPONSE_BYTES = 512_000


def target(operation: str) -> DecisionModelTarget | None:
    settings = get_settings()
    base = model_base_url(settings.personal_retrieval_base_url)
    embedding = operation == "personal_embedding"
    model = settings.personal_embedding_model if embedding else settings.personal_rerank_model
    if not base or not model.strip() or len(model) > 200:
        return None
    return DecisionModelTarget(
        provider="OpenAI-compatible Embedding" if embedding else "Cohere-compatible Rerank",
        model=model, endpoint=base + ("/embeddings" if embedding else "/rerank"),
        policy_version="personal-ranked-records-1", max_input_bytes=12_000, max_output_tokens=0,
    )


def payload(operation: str, destination: DecisionModelTarget, inputs: dict) -> dict:
    documents = inputs["documents"]
    if operation == "personal_embedding":
        return {"model": destination.model, "input": [inputs["query"], *documents]}
    return {"model": destination.model, "query": inputs["query"], "documents": documents}


def _ordered_rows(rows: list, size: int) -> list[dict]:
    indices = [row["index"] for row in rows]
    if any(type(index) is not int for index in indices) or sorted(indices) != list(range(size)):
        raise ValueError("Ranking response indices do not match the selection")
    return sorted(rows, key=lambda row: row["index"])


def _score(value: float) -> float:
    if type(value) not in (int, float) or not -1e6 <= value <= 1e6:
        raise ValueError("Invalid ranking score")
    return float(value)


def _vector(values: list) -> list[float]:
    if not isinstance(values, list) or not 1 <= len(values) <= 4096:
        raise ValueError("Invalid embedding dimensions")
    numeric = [_score(value) for value in values]
    norm = math.hypot(*numeric)
    if not norm:
        raise ValueError("Empty embedding vector")
    return [value / norm for value in numeric]


def _ranking(operation: str, response: dict, count: int) -> list[int]:
    if operation == "personal_rerank":
        rows = _ordered_rows(response["results"], count)
        scores = [_score(row["relevance_score"]) for row in rows]
    else:
        rows = _ordered_rows(response["data"], count + 1)
        query, *documents = [_vector(row["embedding"]) for row in rows]
        scores = [
            sum(left * right for left, right in zip(query, doc, strict=True)) for doc in documents
        ]
    return sorted(range(count), key=lambda index: -scores[index])


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, trust_env=False)


async def run(
    operation: str, destination: DecisionModelTarget, inputs: dict,
    admit: Callable[[], Awaitable[None]],
) -> tuple[dict, dict]:
    settings = get_settings()
    timeout = min(settings.ai_timeout_seconds, 30)
    headers = {"Authorization": f"Bearer {settings.personal_retrieval_api_key}"} if (
        settings.personal_retrieval_api_key
    ) else {}
    request = payload(operation, destination, inputs)
    try:
        async with asyncio.timeout(timeout), _client(timeout) as client:
            await admit()
            response = await receive_bounded_json(
                client, destination.endpoint, headers, request, MAX_RESPONSE_BYTES,
            )
        ranking = _ranking(operation, response, len(inputs["documents"]))
    except (httpx.TimeoutException, TimeoutError) as exc:
        raise ModelUnavailable("timeout") from exc
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise ModelUnavailable("ranking_unavailable") from exc
    usage = response.get("usage")
    tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
    measured = {"input_tokens": tokens} if type(tokens) is int and tokens >= 0 else {}
    meta = response.get("meta")
    billed = meta.get("billed_units") if isinstance(meta, dict) else None
    units = billed.get("search_units") if isinstance(billed, dict) else None
    if type(units) is int and units >= 0:
        measured["search_units"] = units
    return {"indices": ranking}, measured
