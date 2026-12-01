"""Trusted execution settings shared by admission, model selection and settlement."""

import json

from jsonschema import Draft202012Validator, SchemaError

from app.core.config import MAX_AGENT_TURNS


class InvalidExecutionSpec(ValueError):
    pass


def validate_policy(policy: dict) -> None:
    if set(policy) - {"provider", "model"}:
        raise InvalidExecutionSpec("model_policy accepts provider and model")
    if "provider" in policy and policy["provider"] not in (
        "demo", "openai_compatible", "deepseek", "local",
    ):
        raise InvalidExecutionSpec("Unsupported role model provider")
    if "model" in policy and (
        not isinstance(policy["model"], str) or not 1 <= len(policy["model"].strip()) <= 200
    ):
        raise InvalidExecutionSpec("model_policy.model must contain 1–200 characters")


def resolve_model(role: dict, settings) -> tuple[str, str]:
    policy = role.get("model_policy") or {}
    validate_policy(policy)
    provider = policy.get("provider", settings.agent_model_provider)
    name = policy.get("model", settings.agent_model_name).strip()
    if provider not in (settings.agent_model_provider, "demo"):
        raise InvalidExecutionSpec("Role model provider does not match the configured endpoint")
    if policy.get("model") and provider in ("demo", "scripted"):
        raise InvalidExecutionSpec("This provider does not select a named model")
    return provider, name


def limits(budget: dict) -> dict:
    defaults = {"max_turns": (1, MAX_AGENT_TURNS, 6)}
    constraints = {
        **defaults, "max_input_bytes": (2000, 3_000_000, None),
        "max_output_tokens": (1, 100_000, None),
    }
    if set(budget) - set(constraints):
        raise InvalidExecutionSpec("Unsupported role budget field")
    result = {}
    for key, (minimum, maximum, default) in constraints.items():
        if key not in budget and default is None:
            continue
        value = budget.get(key, default)
        if type(value) is not int or not minimum <= value <= maximum:
            raise InvalidExecutionSpec(
                f"budget.{key} must be an integer from {minimum} to {maximum}"
            )
        result[key] = value
    return result


def effective_limits(requested: dict, settings) -> dict:
    ceilings = {
        "max_turns": settings.agent_max_turns,
        "max_model_calls": settings.agent_run_model_calls or settings.agent_max_turns,
        "max_input_bytes": settings.agent_run_input_bytes,
        "max_output_tokens": settings.agent_model_max_tokens * settings.agent_max_turns,
    }
    return {key: min(value, requested.get(key, value)) for key, value in ceilings.items()}


def schema_validator(schema: dict) -> Draft202012Validator:
    if len(json.dumps(schema, ensure_ascii=False).encode("utf-8")) > 4000:
        raise InvalidExecutionSpec("Role output schema exceeds 4000 bytes")
    pending = [(schema, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 20:
            raise InvalidExecutionSpec("Role output schema is nested too deeply")
        if isinstance(value, dict):
            if value.keys() & {"$ref", "$dynamicRef", "$recursiveRef", "$schema"}:
                raise InvalidExecutionSpec("Role output schema must be self-contained")
            pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise InvalidExecutionSpec("Invalid role output schema") from exc
    return Draft202012Validator(schema)


def valid_output(schema: dict, text: str) -> bool:
    if not schema:
        return True
    try:
        return schema_validator(schema).is_valid(json.loads(text))
    except (ValueError, RecursionError):
        return False
