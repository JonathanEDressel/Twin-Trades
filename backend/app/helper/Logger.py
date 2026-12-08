"""Structured logging with secret redaction.

Every log line, whether from our code (structlog) or a library (stdlib
logging), goes through the same processors:

* request_id / user_id from contextvars (bound by RequestIdMiddleware), so
  every line for a request can be found together;
* ``redact``: any key that looks like a secret or personal data is replaced,
  and bearer tokens, JWTs and email addresses inside messages are masked.

Production logs are JSON; development logs are readable console lines.
"""
import logging
import re
import sys

import structlog

from app.helper.Config import settings

REDACTED = "[REDACTED]"

# Keys whose values are never logged, wherever they appear (nested too).
_SENSITIVE_KEY = re.compile(
    r"token|secret|password|passwd|otp|authorization|account|cookie|session|"
    r"phone|email|ssn|api[_-]?key|private[_-]?key|device[_-]?key|username|credential|dek|signature|"
    r"totp|login_blob",
    re.IGNORECASE,
)
# Values that look like secrets or personal data inside free text.
_TEXT_PATTERNS = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer " + REDACTED),
    (re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), REDACTED),
    (re.compile(r"v1:[A-Za-z0-9+/=]{16,}"), REDACTED),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
)
# Keys structlog itself uses, which must survive even if they match a pattern.
_KEEP_KEYS = {"event", "level", "timestamp", "logger", "request_id", "user_id", "exception"}


def redact_text(text: str) -> str:
    for pattern, replacement in _TEXT_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _redact_value(key: str | None, value):
    if key is not None and key not in _KEEP_KEYS and _SENSITIVE_KEY.search(key):
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: _redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return type(value)(_redact_value(None, v) for v in value) if not isinstance(value, set) else [
            _redact_value(None, v) for v in value
        ]
    return value


def redact(_logger, _method_name, event_dict: dict) -> dict:
    """structlog processor: scrub secrets and personal data from every field."""
    return {key: _redact_value(key, value) for key, value in event_dict.items()}


def _shared_processors() -> list:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        redact,
    ]


def configure_logging() -> None:
    renderer = (
        structlog.processors.JSONRenderer()
        if settings.ENV == "production"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            *_shared_processors(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Library logs (uvicorn, sqlalchemy, apscheduler...) get the same treatment.
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=_shared_processors(),
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lib = logging.getLogger(name)
        lib.handlers = []
        lib.propagate = True
    # SQL statements carry bound parameters (user data); only log them on request.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO if settings.DB_ECHO else logging.WARNING)


logger = structlog.get_logger()
