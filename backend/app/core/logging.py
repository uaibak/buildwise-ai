from __future__ import annotations

import contextvars
import logging
import re
from typing import Any

import structlog

correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default=""
)
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")

_SENSITIVE_KEY_RE = re.compile(
    r"(api[_-]?key|secret|token|password|passwd|authorization|x-api-key|"
    r"credential|private[_-]?key|access[_-]?key|refresh[_-]?token|session)",
    re.IGNORECASE,
)
_REDACTED = "[REDACTED]"

# Patterns for secrets that may appear inside free-form messages or exception text.
_SECRET_PATTERNS = (
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bsk-proj-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}\b", re.IGNORECASE),
    re.compile(
        r"(?i)\b(api[_-]?key|token|secret|password|passwd|authorization|key|credential)\b\s*[:=]\s*"
        r"['\"]?([A-Za-z0-9._~+/=-]{6,})['\"]?"
    ),
)


def redact_text(value: str) -> str:
    result = value
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            result = pattern.sub(lambda m: f"{m.group(1)}={_REDACTED}", result)
        else:
            result = pattern.sub(_REDACTED, result)
    return result


def redact_object(value: Any, depth: int = 0) -> Any:
    """Recursively redact secret-bearing keys and secret-like strings."""
    if depth > 12:
        return _REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        cleaned: dict[Any, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if _SENSITIVE_KEY_RE.search(key_str):
                cleaned[key] = _REDACTED
            else:
                cleaned[key] = redact_object(item, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [redact_object(item, depth + 1) for item in value]
    return value


def _redaction_processor(
    _logger: Any, _method: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    cleaned = redact_object(event_dict)
    cid = correlation_id_var.get()
    if cid:
        cleaned.setdefault("correlation_id", cid)
    rid = request_id_var.get()
    if rid:
        cleaned.setdefault("request_id", rid)
    return cleaned


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(message)s",
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redaction_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name)


# Ensure redacting JSON processors are active even when a module logs before startup.
configure_logging()
